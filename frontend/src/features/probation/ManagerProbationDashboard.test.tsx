import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { ToastContainer } from "@/shared/components/ui/Toast";
import { CSRF_ROUTE, jsonResponse } from "@/test/apiStub";
import { accountJson } from "@/test/fixtures";
import { appError, stubFlowFetch, type FlowHandler } from "@/test/publicFlowStub";
import { ManagerProbationDashboard } from "./ManagerProbationDashboard";
import { probationJson, submissionJson, taskJson } from "./probationTestData";

const LIST = "GET /api/v1/manager/probations";
const DETAIL = "GET /api/v1/manager/probations/7";

function renderPage(extra: Record<string, FlowHandler>) {
  const manager = accountJson({ roles: ["DEPT_MANAGER"], full_name: "Trần Quản Lý" });
  const result = stubFlowFetch({
    ...CSRF_ROUTE,
    "POST /api/v1/auth/refresh": () =>
      jsonResponse({ access_token: "manager-token", token_type: "bearer", expires_in: 300, account: manager }),
    "GET /api/v1/auth/me": () => jsonResponse(manager),
    ...extra,
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter>
          <ManagerProbationDashboard />
          <ToastContainer />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
  return result;
}

function listOf(detail: ReturnType<typeof probationJson>) {
  const { tasks: _tasks, ...item } = detail;
  return { items: [item] };
}

describe("Quản lý đợt thử việc", () => {
  it("lists probations and shows the selected detail with the conclusion blocked reason", async () => {
    const detail = probationJson();
    renderPage({ [LIST]: () => jsonResponse(listOf(detail)), [DETAIL]: () => jsonResponse(detail) });

    expect(await screen.findByRole("heading", { name: "Lê Thử Việc" })).toBeInTheDocument();
    expect(screen.getByText("Đọc tài liệu kiến trúc")).toBeInTheDocument();
    const conclude = screen.getByRole("button", { name: "Kết luận thử việc" });
    expect(conclude).toBeDisabled();
    expect(conclude).toHaveAttribute("title", "Chỉ kết luận được từ ngày 23/01/2027.");
    expect(screen.getAllByText("Chỉ kết luận được từ ngày 23/01/2027.").length).toBeGreaterThan(0);
  });

  it("shows an empty state when the manager has no probation", async () => {
    renderPage({ [LIST]: () => jsonResponse({ items: [] }) });
    expect(await screen.findByText("Bạn chưa phụ trách đợt thử việc nào.")).toBeInTheDocument();
  });

  it("validates a new task, then sends it with a Vietnam-time due date", async () => {
    const user = userEvent.setup();
    const detail = probationJson();
    const { calls } = renderPage({
      [LIST]: () => jsonResponse(listOf(detail)),
      [DETAIL]: () => jsonResponse(detail),
      "POST /api/v1/manager/probations/7/tasks": () => jsonResponse(taskJson({ id: 32 }), 201),
    });

    await user.click(await screen.findByRole("button", { name: "Giao task" }));
    const dialog = screen.getByRole("dialog", { name: "Giao task mới" });
    await user.click(within(dialog).getByRole("button", { name: "Giao task" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Vui lòng nhập tiêu đề task.");

    await user.type(within(dialog).getByLabelText("Tiêu đề task *"), "Viết API báo cáo");
    await user.click(within(dialog).getByRole("button", { name: "Giao task" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Vui lòng chọn hạn nộp.");

    fireEvent.change(within(dialog).getByLabelText("Ngày bắt đầu *"), { target: { value: "2026-12-18" } });
    await user.type(within(dialog).getByLabelText(/Hạn nộp \*/), "2026-12-20T17:00");
    await user.click(within(dialog).getByRole("button", { name: "Giao task" }));
    await waitFor(() =>
      expect(calls.find((call) => call.method === "POST" && call.path.endsWith("/tasks"))?.json).toEqual({
        title: "Viết API báo cáo",
        description: null,
        due_at: "2026-12-20T17:00:00+07:00",
        starts_on: "2026-12-18",
      }),
    );
    expect(await screen.findByText(/Đã giao task/)).toBeInTheDocument();
  });

  it("attaches a file from the upload box and shows server errors in the dialog", async () => {
    const user = userEvent.setup();
    const detail = probationJson();
    let attempts = 0;
    const { calls } = renderPage({
      [LIST]: () => jsonResponse(listOf(detail)),
      [DETAIL]: () => jsonResponse(detail),
      "POST /api/v1/manager/probation-tasks/31/attachments": () => {
        attempts += 1;
        if (attempts === 1) return appError(422, "file_infected", "Tệp không an toàn (phát hiện mã độc) nên không được nhận.");
        return jsonResponse(taskJson({ attachments: [{ index: 0, file_name: "de-bai.pdf", size_bytes: 1, mime_type: "application/pdf" }] }), 201);
      },
    });
    await user.click(await screen.findByRole("button", { name: "Đính kèm tệp cho Đọc tài liệu kiến trúc" }));
    const dialog = screen.getByRole("dialog", { name: "Đính kèm tệp" });
    await user.click(within(dialog).getByRole("button", { name: "Tải lên" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Vui lòng chọn tệp cần đính kèm.");

    await user.upload(within(dialog).getByLabelText("Tệp đính kèm *"), new File(["x"], "de-bai.pdf"));
    expect(within(dialog).getByText("de-bai.pdf")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Tải lên" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Tệp không an toàn");

    await user.click(within(dialog).getByRole("button", { name: "Tải lên" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Đính kèm tệp" })).not.toBeInTheDocument());
    const form = calls.filter((call) => call.path.endsWith("/attachments")).at(-1)!.form!;
    expect((form.get("file") as File).name).toBe("de-bai.pdf");
    expect(await screen.findByText("Đã đính kèm tệp cho task.")).toBeInTheDocument();
  });

  it("requires a comment for a FAIL review and shows the conflict message from the server", async () => {
    const user = userEvent.setup();
    const detail = probationJson({
      summary: { total: 1, passed: 0, failed: 0, pending_review: 1, not_submitted: 0, overdue: 0, late: 0 },
      tasks: [taskJson({ submission: submissionJson({ revision: 2 }) })],
    });
    const { calls } = renderPage({
      [LIST]: () => jsonResponse(listOf(detail)),
      [DETAIL]: () => jsonResponse(detail),
      "POST /api/v1/manager/probation-tasks/31/review": () =>
        appError(409, "submission_changed", "Bài nộp vừa được cập nhật. Vui lòng xem lại trước khi đánh giá."),
    });

    await user.click(await screen.findByRole("button", { name: "Đánh giá" }));
    const dialog = screen.getByRole("dialog", { name: "Đánh giá bài nộp" });
    await user.click(within(dialog).getByLabelText("Không đạt"));
    await user.click(within(dialog).getByRole("button", { name: "Lưu đánh giá" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Đánh giá Không đạt bắt buộc có nhận xét.");

    await user.type(within(dialog).getByLabelText("Nhận xét *"), "Thiếu kiểm thử.");
    await user.click(within(dialog).getByRole("button", { name: "Lưu đánh giá" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Bài nộp vừa được cập nhật. Vui lòng xem lại trước khi đánh giá.",
    );
    expect(calls.find((call) => call.path.endsWith("/review"))?.json).toEqual({
      result: "FAIL",
      comment: "Thiếu kiểm thử.",
      revision: 2,
    });
  });

  it("concludes with the result, note and application version", async () => {
    const user = userEvent.setup();
    let concluded = false;
    const open = probationJson({
      tasks: [taskJson({ submission: submissionJson({ result: "PASS", reviewed_at: "2026-12-16T03:00:00Z" }) })],
      conclusion: { opens_on: "2026-12-08", can_conclude: true, blocked_reason: null },
    });
    const done = { ...open, status: "PASSED" as const, conclusion_note: "Hoàn thành tốt.", version: 5 };
    const { calls } = renderPage({
      [LIST]: () => jsonResponse(listOf(concluded ? done : open)),
      [DETAIL]: () => jsonResponse(concluded ? done : open),
      "POST /api/v1/manager/probations/7/conclusion": () => {
        concluded = true;
        return jsonResponse(done);
      },
    });

    await user.click(await screen.findByRole("button", { name: "Kết luận thử việc" }));
    const dialog = screen.getByRole("dialog", { name: "Kết luận thử việc" });
    await user.type(within(dialog).getByLabelText("Nhận xét kết luận *"), "Hoàn thành tốt.");
    await user.click(within(dialog).getByRole("button", { name: "Xác nhận kết luận" }));
    await waitFor(() =>
      expect(calls.find((call) => call.path.endsWith("/conclusion"))?.json).toEqual({
        result: "PASSED",
        note: "Hoàn thành tốt.",
        version: 4,
      }),
    );
    expect(await screen.findByText("Đã kết luận: Đạt")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Giao task" })).not.toBeInTheDocument();
  });
});
