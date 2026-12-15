import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { ToastContainer } from "@/shared/components/ui/Toast";
import { CSRF_ROUTE, jsonResponse } from "@/test/apiStub";
import { accountJson } from "@/test/fixtures";
import { appError, stubFlowFetch, type FlowHandler } from "@/test/publicFlowStub";
import { TraineeDashboard } from "./TraineeDashboard";
import { probationJson, submissionJson, taskJson } from "./probationTestData";

const GET = "GET /api/v1/trainee/probation";
const SUBMIT = "PUT /api/v1/trainee/probation-tasks/31/submission";

function renderPage(extra: Record<string, FlowHandler>) {
  const trainee = accountJson({ roles: ["PROBATION"], full_name: "Lê Thử Việc" });
  const result = stubFlowFetch({
    ...CSRF_ROUTE,
    "POST /api/v1/auth/refresh": () =>
      jsonResponse({ access_token: "trainee-token", token_type: "bearer", expires_in: 300, account: trainee }),
    "GET /api/v1/auth/me": () => jsonResponse(trainee),
    ...extra,
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter>
          <TraineeDashboard />
          <ToastContainer />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
  return result;
}

describe("Nhiệm vụ thử việc của nhân viên", () => {
  it("requires a link or file, then submits both as multipart", async () => {
    const user = userEvent.setup();
    let submitted = false;
    const submittedTask = taskJson({ submission: submissionJson({ file_name: "bao-cao.pdf", size_bytes: 4 }) });
    const { calls } = renderPage({
      [GET]: () => jsonResponse(probationJson(submitted ? { tasks: [submittedTask] } : {})),
      [SUBMIT]: () => {
        submitted = true;
        return jsonResponse(submittedTask);
      },
    });

    await user.click(await screen.findByRole("button", { name: "Nộp bài" }));
    const dialog = screen.getByRole("dialog", { name: "Nộp bài làm" });
    await user.click(within(dialog).getByRole("button", { name: "Xác nhận nộp bài" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Vui lòng nhập link hoặc chọn tệp bài làm.");

    await user.type(within(dialog).getByLabelText("Link bài làm (http/https)"), "https://git.example.com/pr/1");
    const file = new File(["%PDF"], "bao-cao.pdf", { type: "application/pdf" });
    await user.upload(within(dialog).getByLabelText(/Tệp bài làm/), file);
    await user.click(within(dialog).getByRole("button", { name: "Xác nhận nộp bài" }));

    await waitFor(() => expect(calls.some((call) => call.method === "PUT")).toBe(true));
    const form = calls.find((call) => call.method === "PUT")!.form!;
    expect(form.get("link")).toBe("https://git.example.com/pr/1");
    expect((form.get("file") as File).name).toBe("bao-cao.pdf");
    expect(form.get("revision")).toBeNull();
    expect(await screen.findByText(/Đã nộp bài/)).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: "Cập nhật bài nộp" })).toBeInTheDocument();
  });

  it("sends the seen revision on update and shows the conflict message", async () => {
    const user = userEvent.setup();
    const { calls } = renderPage({
      [GET]: () => jsonResponse(probationJson({ tasks: [taskJson({ submission: submissionJson({ revision: 3 }) })] })),
      [SUBMIT]: () => appError(409, "submission_changed", "Bài nộp đã thay đổi. Vui lòng tải lại và thử lại."),
    });

    await user.click(await screen.findByRole("button", { name: "Cập nhật bài nộp" }));
    const dialog = screen.getByRole("dialog", { name: "Nộp bài làm" });
    expect(within(dialog).getByLabelText("Link bài làm (http/https)")).toHaveValue("https://git.example.com/pr/1");
    await user.click(within(dialog).getByRole("button", { name: "Xác nhận nộp bài" }));

    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "Bài nộp đã thay đổi. Vui lòng tải lại và thử lại.",
    );
    expect(calls.find((call) => call.method === "PUT")!.form!.get("revision")).toBe("3");
  });

  it("is read-only after the probation is concluded", async () => {
    renderPage({
      [GET]: () =>
        jsonResponse(
          probationJson({
            status: "FAILED",
            conclusion_note: "Chưa đạt yêu cầu.",
            tasks: [taskJson(), taskJson({ id: 32, title: "Task đã nộp", submission: submissionJson() })],
          }),
        ),
    });

    expect(await screen.findByText("Kết luận thử việc: Không đạt")).toBeInTheDocument();
    expect(screen.getByText("Chưa đạt yêu cầu.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Nộp bài" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Cập nhật bài nộp" })).not.toBeInTheDocument();
  });

  it("explains when the account has no probation", async () => {
    renderPage({ [GET]: () => appError(404, "not_found", "Không tìm thấy.") });
    expect(await screen.findByText("Bạn chưa có đợt thử việc nào.")).toBeInTheDocument();
  });
});
