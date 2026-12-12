// Trang gợi ý việc làm (UC2.03): nhập nhu cầu + CV tuỳ chọn + CAPTCHA, gửi multipart thật,
// hiển thị mức phù hợp, lý do, phần cần bổ sung; fallback hiện tin đang mở; nút Ứng tuyển
// dẫn sang /jobs/:id?apply=1 (UC2.05). Không hiển thị điểm hay ngưỡng.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { jsonResponse } from "@/test/apiStub";
import { appError, cvFile, stubFlowFetch, validationResponse } from "@/test/publicFlowStub";
import { JobMatchPage } from "./JobMatchPage";

vi.mock("@/configs/env", () => ({
  env: { apiBaseUrl: "", turnstileSiteKey: "site-key-test" },
  isDevBuild: false,
}));

vi.mock("../candidates/TurnstileWidget", () => ({
  TurnstileWidget: ({ onToken }: { onToken: (token: string | null) => void }) => (
    <button type="button" onClick={() => onToken("captcha-ok")}>
      Xác minh CAPTCHA (giả lập)
    </button>
  ),
}));

const URL = "POST /api/v1/public/job-matches";

function item(overrides: Record<string, unknown> = {}) {
  return {
    job_id: 21,
    title: "Backend Python Developer",
    department_name: "Phòng Kỹ thuật",
    work_mode: "Toàn thời gian",
    location: "Hà Nội",
    deadline: "2027-01-31",
    fit_level: "HIGH",
    reasons: ["Bạn có 3 năm Python"],
    missing_requirements: ["Chứng chỉ AWS"],
    ...overrides,
  };
}

function Where() {
  const location = useLocation();
  return <div data-testid="where">{location.pathname + location.search}</div>;
}

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={["/goi-y-viec-lam"]}>
        <Routes>
          <Route path="/goi-y-viec-lam" element={<JobMatchPage />} />
          <Route path="/jobs/:id" element={<Where />} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

async function search(user: ReturnType<typeof userEvent.setup>, needs = "Backend Python, 3 năm") {
  if (needs) await user.type(screen.getByLabelText(/bạn đang tìm công việc/i), needs);
  await user.click(screen.getByRole("button", { name: /xác minh captcha/i }));
  await user.click(screen.getByRole("button", { name: /tìm việc phù hợp/i }));
}

describe("JobMatchPage", () => {
  it("gửi nhu cầu và CV dạng multipart, hiển thị mức phù hợp, lý do và phần cần bổ sung", async () => {
    const user = userEvent.setup();
    const { calls } = stubFlowFetch({
      [URL]: () => jsonResponse({ status: "ok", items: [item(), item({ job_id: 22, title: "Data Engineer", fit_level: "MEDIUM", reasons: [], missing_requirements: [] })] }),
    });
    renderPage();
    await user.upload(screen.getByLabelText(/^cv/i), cvFile());
    await search(user);

    expect(await screen.findByRole("heading", { name: "Backend Python Developer" })).toBeInTheDocument();
    expect(screen.getByText("Rất phù hợp")).toBeInTheDocument();
    expect(screen.getByText("Phù hợp")).toBeInTheDocument();
    expect(screen.getByText("Bạn có 3 năm Python")).toBeInTheDocument();
    expect(screen.getByText("Chứng chỉ AWS")).toBeInTheDocument();
    expect(screen.queryByText(/điểm|ngưỡng/i)).not.toBeInTheDocument();

    const form = calls[0].form!;
    expect(form.get("needs")).toBe("Backend Python, 3 năm");
    expect(form.get("captcha_token")).toBe("captcha-ok");
    expect((form.get("file") as File).name).toBe("cv.pdf");
    expect(screen.getByRole("link", { name: /xem chi tiết backend python developer/i })).toHaveAttribute("href", "/jobs/21");
  });

  it("Ứng tuyển dẫn sang luồng ứng tuyển của đúng tin", async () => {
    const user = userEvent.setup();
    stubFlowFetch({ [URL]: () => jsonResponse({ status: "ok", items: [item()] }) });
    renderPage();
    await search(user);

    await user.click(await screen.findByRole("link", { name: /ứng tuyển backend python developer/i }));

    expect(screen.getByTestId("where")).toHaveTextContent("/jobs/21?apply=1");
  });

  it("fallback: báo nhẹ và hiện các vị trí đang tuyển không có mức phù hợp", async () => {
    const user = userEvent.setup();
    stubFlowFetch({
      [URL]: () => jsonResponse({ status: "fallback", items: [item({ fit_level: null, reasons: [], missing_requirements: [] })] }),
    });
    renderPage();
    await search(user);

    expect(await screen.findByText(/hiện chưa gợi ý được theo hồ sơ của bạn/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Backend Python Developer" })).toBeInTheDocument();
    expect(screen.queryByText("Rất phù hợp")).not.toBeInTheDocument();
  });

  it("chưa nhập nhu cầu, chưa có CV hoặc CAPTCHA: báo lỗi và không gọi API", async () => {
    const user = userEvent.setup();
    const { calls } = stubFlowFetch({});
    renderPage();

    await user.click(screen.getByRole("button", { name: /tìm việc phù hợp/i }));

    expect(screen.getByText(/vui lòng mô tả công việc/i)).toBeInTheDocument();
    expect(screen.getByText(/vui lòng hoàn thành captcha/i)).toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });

  it("lỗi từ máy chủ hiện đúng ô hoặc thông báo chung", async () => {
    const user = userEvent.setup();
    let attempt = 0;
    stubFlowFetch({
      [URL]: () =>
        attempt++ === 0
          ? validationResponse("file", "Tệp CV không an toàn (phát hiện mã độc) nên không được nhận.")
          : appError(429, "rate_limited", "Bạn đã tìm việc quá nhiều lần trong một giờ."),
    });
    renderPage();
    await user.upload(screen.getByLabelText(/^cv/i), cvFile());
    await search(user);
    expect(await screen.findByText(/phát hiện mã độc/i)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /xác minh captcha/i }));
    await user.click(screen.getByRole("button", { name: /tìm việc phù hợp/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/quá nhiều lần/i);
  });
});
