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
import { ManagerProbationDashboard } from "./ManagerProbationDashboard";
import { probationJson, taskJson } from "./probationTestData";
import type { PlanDraftJson } from "./types";

const LIST = "GET /api/v1/manager/probations";
const DETAIL = "GET /api/v1/manager/probations/7";
const DRAFT = "POST /api/v1/manager/probations/7/plan-draft";
const BATCH = "POST /api/v1/manager/probations/7/tasks/batch";

function draftJson(): PlanDraftJson {
  const task = (title: string, due: string, focus: string | null = null) => ({
    title,
    description: `Mô tả ${title}`,
    acceptance_criteria: ["Có sản phẩm bàn giao", "Trình bày với quản lý"],
    focus_area: focus,
    due_at: due,
  });
  return {
    probation_id: 7,
    phases: [
      {
        key: "week_1_2",
        label: "Tuần 1–2",
        starts_on: "2026-12-10",
        ends_on: "2026-12-23",
        tasks: [task("Làm quen hệ thống", "2026-12-23T10:00:00Z"), task("Cài môi trường", "2026-12-23T10:00:00Z")],
      },
      {
        key: "month_1",
        label: "Tháng 1",
        starts_on: "2026-12-24",
        ends_on: "2027-01-08",
        tasks: [task("Viết API đầu tiên", "2027-01-08T10:00:00Z", "Docker")],
      },
    ],
    focus_areas: [
      { name: "Docker", source: "screening", detail: "Chưa có minh chứng" },
      { name: "SQL", source: "interview", detail: "Điểm phỏng vấn 2/5" },
    ],
    focus_available: true,
    model: "fake",
    generated_at: "2026-12-18T03:00:00Z",
  };
}

function renderPage(extra: Record<string, FlowHandler>) {
  const manager = accountJson({ roles: ["DEPT_MANAGER"], full_name: "Trần Quản Lý" });
  const detail = probationJson();
  const { tasks: _tasks, ...item } = detail;
  const result = stubFlowFetch({
    ...CSRF_ROUTE,
    "POST /api/v1/auth/refresh": () =>
      jsonResponse({ access_token: "manager-token", token_type: "bearer", expires_in: 300, account: manager }),
    "GET /api/v1/auth/me": () => jsonResponse(manager),
    [LIST]: () => jsonResponse({ items: [item] }),
    [DETAIL]: () => jsonResponse(detail),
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

async function openDraft(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Đề xuất kế hoạch (AI)" }));
  const dialog = screen.getByRole("dialog", { name: "Đề xuất kế hoạch thử việc" });
  await user.click(within(dialog).getByRole("button", { name: "Tạo bản nháp" }));
  await within(dialog).findByRole("region", { name: "Tuần 1–2" });
  return dialog;
}

describe("Agent đề xuất kế hoạch thử việc", () => {
  it("shows the draft by phase, lets the manager edit and drop tasks, then assigns the rest", async () => {
    const user = userEvent.setup();
    const { calls } = renderPage({
      [DRAFT]: () => jsonResponse(draftJson()),
      [BATCH]: () => jsonResponse({ items: [taskJson({ id: 41 }), taskJson({ id: 42 })] }, 201),
    });
    const dialog = await openDraft(user);

    const focus = within(dialog).getByRole("region", { name: "Điểm cần bồi dưỡng" });
    expect(within(focus).getByText("Docker")).toBeInTheDocument();
    expect(within(focus).getByText("SQL")).toBeInTheDocument();
    expect(within(dialog).getByRole("region", { name: "Tháng 1" })).toBeInTheDocument();
    expect(within(dialog).getByText("Bồi dưỡng: Docker")).toBeInTheDocument();

    const [firstTitle] = within(dialog).getAllByLabelText("Tiêu đề task *");
    await user.clear(firstTitle);
    await user.type(firstTitle, "Làm quen quy trình");
    await user.click(within(dialog).getByRole("checkbox", { name: "Giao task Cài môi trường" }));
    const [firstCriteria] = within(dialog).getAllByLabelText(/Tiêu chí nghiệm thu/);
    await user.type(firstCriteria, "\n- Ghi chú lại câu hỏi");

    await user.click(within(dialog).getByRole("button", { name: "Giao 2 task" }));
    await waitFor(() =>
      expect(calls.find((call) => call.method === "POST" && call.path.endsWith("/tasks/batch"))?.json).toEqual({
        tasks: [
          {
            title: "Làm quen quy trình",
            description: "Mô tả Làm quen hệ thống",
            acceptance_criteria: ["Có sản phẩm bàn giao", "Trình bày với quản lý", "Ghi chú lại câu hỏi"],
            due_at: "2026-12-23T17:00:00+07:00",
          },
          {
            title: "Viết API đầu tiên",
            description: "Mô tả Viết API đầu tiên",
            acceptance_criteria: ["Có sản phẩm bàn giao", "Trình bày với quản lý"],
            due_at: "2027-01-08T17:00:00+07:00",
          },
        ],
      }),
    );
    expect(await screen.findByText(/Đã giao 2 task/)).toBeInTheDocument();
  });

  it("asks before replacing an edited draft", async () => {
    const user = userEvent.setup();
    const { calls } = renderPage({ [DRAFT]: () => jsonResponse(draftJson()) });
    const dialog = await openDraft(user);
    const drafts = () => calls.filter((call) => call.path.endsWith("/plan-draft")).length;

    await user.type(within(dialog).getAllByLabelText("Tiêu đề task *")[0], " (sửa)");
    await user.click(within(dialog).getByRole("button", { name: "Tạo lại" }));
    const confirm = screen.getByRole("alertdialog", { name: "Tạo lại bản nháp?" });
    await user.click(within(confirm).getByRole("button", { name: "Hủy" }));
    expect(drafts()).toBe(1);

    await user.click(within(dialog).getByRole("button", { name: "Tạo lại" }));
    await user.click(within(screen.getByRole("alertdialog", { name: "Tạo lại bản nháp?" })).getByRole("button", { name: "Tạo lại" }));
    await waitFor(() => expect(drafts()).toBe(2));
  });

  it("locks the draft while a new one is being generated", async () => {
    const user = userEvent.setup();
    let finish: (response: Response) => void = () => {};
    let drafted = false;
    renderPage({
      [DRAFT]: () => {
        if (drafted) return new Promise<Response>((resolve) => (finish = resolve));
        drafted = true;
        return jsonResponse(draftJson());
      },
    });
    const dialog = await openDraft(user);
    await user.click(within(dialog).getByRole("button", { name: "Tạo lại" }));

    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Giao 3 task" })).toBeDisabled());
    expect(within(dialog).getAllByLabelText("Tiêu đề task *")[0]).toBeDisabled();
    finish(jsonResponse(draftJson()));
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Giao 3 task" })).toBeEnabled());
  });

  it("names the task that has too many acceptance criteria and sends nothing", async () => {
    const user = userEvent.setup();
    const { calls } = renderPage({ [DRAFT]: () => jsonResponse(draftJson()) });
    const dialog = await openDraft(user);
    await user.type(within(dialog).getAllByLabelText(/Tiêu chí nghiệm thu/)[0], "\n3\n4\n5\n6");
    await user.click(within(dialog).getByRole("button", { name: "Giao 3 task" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Làm quen hệ thống");
    expect(calls.some((call) => call.path.endsWith("/tasks/batch"))).toBe(false);
  });

  it("shows server errors from drafting and from assignment", async () => {
    const user = userEvent.setup();
    let drafted = false;
    renderPage({
      [DRAFT]: () => {
        if (drafted) return jsonResponse(draftJson());
        drafted = true;
        return appError(503, "ai_not_configured", "Chức năng AI chưa được cấu hình. Vui lòng liên hệ quản trị viên.");
      },
      [BATCH]: () => appError(422, "invalid_task", "Task 2: Hạn nộp không được ở quá khứ"),
    });
    await user.click(await screen.findByRole("button", { name: "Đề xuất kế hoạch (AI)" }));
    const dialog = screen.getByRole("dialog", { name: "Đề xuất kế hoạch thử việc" });
    await user.click(within(dialog).getByRole("button", { name: "Tạo bản nháp" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Chức năng AI chưa được cấu hình");

    await user.click(within(dialog).getByRole("button", { name: "Tạo bản nháp" }));
    await within(dialog).findByRole("region", { name: "Tuần 1–2" });
    await user.click(within(dialog).getByRole("button", { name: "Giao 3 task" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("Task 2: Hạn nộp không được ở quá khứ");
  });
});
