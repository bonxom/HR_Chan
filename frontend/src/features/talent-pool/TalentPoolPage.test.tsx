import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { ToastContainer } from "@/shared/components/ui/Toast";
import { CSRF_ROUTE, errorResponse, jsonResponse, stubFetch, type RecordedRequest } from "@/test/apiStub";
import { accountJson, jobSummaryJson } from "@/test/fixtures";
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

  describe("tìm ứng viên bằng AI", () => {
    const EMPTY_LIST = {
      items: [],
      total: 0,
      page: 1,
      page_size: 20,
      counts: { active: 0, expiring_soon: 0, expired: 0 },
    };

    function matchJson(overrides: Record<string, unknown> = {}) {
      return {
        candidate_id: 42,
        full_name: "Nguyễn Minh Anh",
        email: "anh@example.test",
        phone: "0912345678",
        last_job_title: "Backend Engineer",
        last_applied_at: "2026-06-01T10:00:00Z",
        expires_at: "2027-11-29T10:00:00Z",
        cv_original_name: "anh-cv.pdf",
        cv_mime_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        fit_level: "HIGH",
        matched_skills: ["Python", "PostgreSQL"],
        reasons: ["3 năm xây dựng API bằng FastAPI"],
        gaps: ["Chưa thấy Docker"],
        ...overrides,
      };
    }

    const CRITERIA = { roles: ["Backend Developer"], skills: ["Python"], experience_years: "2" };

    it("gửi yêu cầu tự nhiên, hiển thị mức phù hợp, kỹ năng khớp, lý do và xem CV", async () => {
      const user = userEvent.setup();
      const searches: RecordedRequest[] = [];
      stubFetch({
        ...authRoutes(),
        "GET /api/v1/talent-pool": () => jsonResponse(EMPTY_LIST),
        "POST /api/v1/talent-pool/search": (req) => {
          searches.push(req);
          return jsonResponse({
            indexed: true,
            criteria: CRITERIA,
            items: [matchJson(), matchJson({ candidate_id: 43, full_name: "Lê Trung", fit_level: "MEDIUM", reasons: ["Từng làm Python"], gaps: [] })],
          });
        },
        "GET /api/v1/talent-pool/42/cv/preview": () =>
          jsonResponse({
            filename: "anh-cv.docx",
            mime_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            text: "Nội dung CV của Minh Anh",
            is_truncated: false,
          }),
      });

      renderPage();
      const submit = await screen.findByRole("button", { name: /Tìm ứng viên phù hợp/i });
      expect(submit).toBeDisabled();
      await user.type(screen.getByLabelText("Yêu cầu tìm ứng viên"), "  Backend Python  ");
      await user.click(submit);

      const results = await screen.findByTestId("talent-search-results");
      expect(searches[0].body).toEqual({ query: "Backend Python" });
      expect(results).toHaveTextContent("AI hiểu yêu cầu: Backend Developer · Python · từ 2 năm kinh nghiệm");
      expect(screen.getAllByTestId("talent-match")).toHaveLength(2);
      expect(screen.getByText("Rất phù hợp")).toBeInTheDocument();
      expect(screen.getByText("Phù hợp")).toBeInTheDocument();
      expect(screen.getByLabelText("Kỹ năng khớp của Nguyễn Minh Anh")).toHaveTextContent("PythonPostgreSQL");
      expect(screen.getByText("3 năm xây dựng API bằng FastAPI")).toBeInTheDocument();
      expect(screen.getByText(/Chưa thấy Docker/)).toBeInTheDocument();
      expect(screen.getByRole("link", { name: "Liên hệ Nguyễn Minh Anh" })).toHaveAttribute(
        "href",
        "mailto:anh@example.test",
      );

      await user.click(screen.getByRole("button", { name: "Xem CV Nguyễn Minh Anh" }));
      expect(await screen.findByText(/Nội dung CV của Minh Anh/)).toBeInTheDocument();
    });

    it("tìm theo tin tuyển dụng đang mở và gửi job_id", async () => {
      const user = userEvent.setup();
      const searches: RecordedRequest[] = [];
      const jobRequests: RecordedRequest[] = [];
      stubFetch({
        ...authRoutes(),
        "GET /api/v1/talent-pool": () => jsonResponse(EMPTY_LIST),
        "GET /api/v1/jobs": (req) => {
          jobRequests.push(req);
          return jsonResponse({
            items: [jobSummaryJson({ id: 7, title: "Backend Developer", status: "OPEN" })],
            total: 1,
            page: 1,
            page_size: 100,
          });
        },
        "POST /api/v1/talent-pool/search": (req) => {
          searches.push(req);
          return jsonResponse({ indexed: true, criteria: CRITERIA, items: [] });
        },
      });

      renderPage();
      await screen.findByRole("button", { name: /Tìm ứng viên phù hợp/i });
      expect(jobRequests).toHaveLength(0);
      await user.click(screen.getByText("Theo tin tuyển dụng"));
      const select = await screen.findByLabelText("Tin tuyển dụng đang mở");
      await screen.findByRole("option", { name: /Backend Developer/ });
      expect(jobRequests[0].path).toContain("status=OPEN");
      await user.selectOptions(select, "7");
      await user.click(screen.getByRole("button", { name: /Tìm ứng viên phù hợp/i }));

      expect(await screen.findByText(/Chưa tìm thấy ứng viên phù hợp/)).toBeInTheDocument();
      expect(searches[0].body).toEqual({ job_id: 7 });
    });

    it("báo đang lập chỉ mục và hiển thị lỗi AI, xoá kết quả được", async () => {
      const user = userEvent.setup();
      let calls = 0;
      stubFetch({
        ...authRoutes(),
        "GET /api/v1/talent-pool": () => jsonResponse(EMPTY_LIST),
        "POST /api/v1/talent-pool/search": () => {
          calls += 1;
          if (calls === 1) return jsonResponse({ indexed: false, criteria: CRITERIA, items: [] });
          return errorResponse(503, "ai_unavailable", "Dịch vụ AI tạm thời không phản hồi. Vui lòng thử lại sau.");
        },
      });

      renderPage();
      await user.type(await screen.findByLabelText("Yêu cầu tìm ứng viên"), "Python");
      await user.click(screen.getByRole("button", { name: /Tìm ứng viên phù hợp/i }));
      expect(await screen.findByText(/đang lập chỉ mục CV/)).toBeInTheDocument();

      await user.click(screen.getByRole("button", { name: /Tìm ứng viên phù hợp/i }));
      expect(await screen.findByRole("alert")).toHaveTextContent("Dịch vụ AI tạm thời không phản hồi");
      await user.click(screen.getByRole("button", { name: /Xoá kết quả/i }));
      await waitFor(() => expect(screen.queryByRole("alert")).not.toBeInTheDocument());
    });
  });
});
