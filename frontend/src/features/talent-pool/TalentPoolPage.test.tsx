import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { ToastContainer } from "@/shared/components/ui/Toast";
import { CSRF_ROUTE, jsonResponse, stubFetch, type RecordedRequest } from "@/test/apiStub";
import { accountJson } from "@/test/fixtures";
import { TalentPoolPage } from "./TalentPoolPage";

const HR_ACCOUNT = accountJson({ roles: ["HR"] });

function authRoutes() {
  return {
    ...CSRF_ROUTE,
    "POST /api/v1/auth/refresh": () =>
      jsonResponse({ access_token: "hr-token", token_type: "bearer", expires_in: 300, account: HR_ACCOUNT }),
    "GET /api/v1/auth/me": () => jsonResponse(HR_ACCOUNT),
  };
}

function itemJson(overrides: Record<string, unknown> = {}) {
  return {
    consent_id: 1,
    candidate_id: 42,
    full_name: "Nguyễn Minh Anh",
    email: "anh@example.test",
    phone: "0912345678",
    application_id: 100,
    job_id: 7,
    job_title: "Backend Engineer",
    application_status: "REJECTED",
    ai_total_score: "78.50",
    source: "SUBMISSION_FORM",
    policy_ver: "talent-pool-v1",
    consented_at: "2026-11-29T10:00:00Z",
    expires_at: "2027-11-29T10:00:00Z",
    is_expired: false,
    cv_original_name: "anh-cv.pdf",
    cv_mime_type: "application/pdf",
    ...overrides,
  };
}

function renderPage() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter initialEntries={["/app/hr/talent-pool"]}>
          <TalentPoolPage />
          <ToastContainer />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

describe("TalentPoolPage", () => {
  it("hiển thị thẻ đếm, danh sách ứng viên, lọc trạng thái và vô hiệu thao tác CV khi hết hạn", async () => {
    const user = userEvent.setup();
    const listRequests: RecordedRequest[] = [];
    stubFetch({
      ...authRoutes(),
      "GET /api/v1/talent-pool": (req) => {
        listRequests.push(req);
        const status = new URL(req.path, "http://localhost").searchParams.get("status");
        if (status === "expired") {
          return jsonResponse({
            items: [
              itemJson({
                consent_id: 2,
                candidate_id: 99,
                full_name: "Lê Hết Hạn",
                email: "expired@example.test",
                is_expired: true,
                expires_at: "2026-10-01T10:00:00Z",
              }),
            ],
            total: 1,
            page: 1,
            page_size: 20,
            counts: { active: 2, expiring_soon: 1, expired: 1 },
          });
        }
        return jsonResponse({
          items: [itemJson()],
          total: 1,
          page: 1,
          page_size: 20,
          counts: { active: 2, expiring_soon: 1, expired: 1 },
        });
      },
    });

    renderPage();

    expect(await screen.findByText("Nguyễn Minh Anh")).toBeInTheDocument();
    expect(screen.getByTestId("talent-count-active")).toHaveTextContent("2");
    expect(screen.getByTestId("talent-count-expiring")).toHaveTextContent("1");
    expect(screen.getByTestId("talent-count-expired")).toHaveTextContent("1");
    expect(screen.getByText("Backend Engineer")).toBeInTheDocument();
    expect(screen.getByText("Khi nộp hồ sơ")).toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText("Lọc hạn lưu trữ"), "expired");
    expect(await screen.findByText("Lê Hết Hạn")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Xem CV Lê Hết Hạn/i })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Tải CV Lê Hết Hạn/i })).toBeDisabled();
    expect(listRequests.some((r) => r.path.includes("status=expired"))).toBe(true);
  });

  it("xem trước PDF trong modal và thu hồi Blob URL khi đóng", async () => {
    const user = userEvent.setup();
    const originalCreate = URL.createObjectURL;
    const originalRevoke = URL.revokeObjectURL;
    const createUrl = vi.fn().mockReturnValue("blob:talent-pdf");
    const revokeUrl = vi.fn();
    URL.createObjectURL = createUrl;
    URL.revokeObjectURL = revokeUrl;

    try {
      stubFetch({
        ...authRoutes(),
        "GET /api/v1/talent-pool": () =>
          jsonResponse({
            items: [itemJson()],
            total: 1,
            page: 1,
            page_size: 20,
            counts: { active: 1, expiring_soon: 0, expired: 0 },
          }),
        "GET /api/v1/talent-pool/42/cv": () =>
          new Response(new Blob(["%PDF-1.4"], { type: "application/pdf" }), {
            status: 200,
            headers: { "Content-Type": "application/pdf" },
          }),
      });

      renderPage();
      await screen.findByText("Nguyễn Minh Anh");

      await user.click(screen.getByRole("button", { name: /Xem CV Nguyễn Minh Anh/i }));

      const frame = await screen.findByTitle("Xem trước CV");
      expect(frame).toHaveAttribute("src", "blob:talent-pdf");
      expect(createUrl).toHaveBeenCalledTimes(1);

      await user.click(screen.getByRole("button", { name: /Đóng cửa sổ/i }));
      await waitFor(() => expect(screen.queryByTitle("Xem trước CV")).not.toBeInTheDocument());
      expect(revokeUrl).toHaveBeenCalledWith("blob:talent-pdf");
    } finally {
      URL.createObjectURL = originalCreate;
      URL.revokeObjectURL = originalRevoke;
    }
  });

  it("xem trước DOCX trích xuất văn bản kèm cảnh báo cắt ngắn", async () => {
    const user = userEvent.setup();
    stubFetch({
      ...authRoutes(),
      "GET /api/v1/talent-pool": () =>
        jsonResponse({
          items: [
            itemJson({
              candidate_id: 55,
              full_name: "Trần Văn DOCX",
              cv_original_name: "tran.docx",
              cv_mime_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            }),
          ],
          total: 1,
          page: 1,
          page_size: 20,
          counts: { active: 1, expiring_soon: 0, expired: 0 },
        }),
      "GET /api/v1/talent-pool/55/cv/preview": () =>
        jsonResponse({
          filename: "tran.docx",
          mime_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          text: "Kinh nghiệm 5 năm React và TypeScript",
          is_truncated: true,
        }),
    });

    renderPage();
    await screen.findByText("Trần Văn DOCX");

    await user.click(screen.getByRole("button", { name: /Xem CV Trần Văn DOCX/i }));
    expect(await screen.findByText(/Kinh nghiệm 5 năm React và TypeScript/)).toBeInTheDocument();
    expect(screen.getByText(/cắt ngắn/i)).toBeInTheDocument();
  });
});
