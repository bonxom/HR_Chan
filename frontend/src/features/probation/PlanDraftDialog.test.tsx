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

const PLAN = new File(["kế hoạch"], "ke-hoach.docx");
const GUIDE = new File(["api"], "huong-dan-api.pdf");
const STYLE = new File(["style"], "quy-uoc.docx");

function draftJson(overrides: Partial<PlanDraftJson> = {}): PlanDraftJson {
  const task = (title: string, startsOn: string, due: string, refs: number[]) => ({
    title,
    description: `Mô tả ${title}`,
    acceptance_criteria: ["Có sản phẩm bàn giao", "Trình bày với quản lý"],
    starts_on: startsOn,
    due_at: due,
    reference_indexes: refs,
  });
  return {
    probation_id: 7,
    first_day: "2026-12-22",
    deadline: "2027-01-15",
    tasks: [
      task("Đọc tài liệu API", "2026-12-22", "2026-12-23T10:00:00Z", [0]),
      task("Cài môi trường", "2026-12-22", "2026-12-24T10:00:00Z", []),
      task("Viết API đầu tiên", "2026-12-28", "2027-01-04T10:00:00Z", [0, 1]),
    ],
    files: [
      { name: "ke-hoach.docx", kind: "plan", characters: 8, truncated: false },
      { name: "huong-dan-api.pdf", kind: "reference", characters: 3, truncated: false },
      { name: "quy-uoc.docx", kind: "reference", characters: 5, truncated: false },
    ],
    truncated: false,
    model: "fake",
    generated_at: "2026-12-22T03:00:00Z",
    ...overrides,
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

async function openDialog(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Đề xuất kế hoạch (AI)" }));
  return screen.getByRole("dialog", { name: "Đề xuất kế hoạch thử việc" });
}

async function openDraft(user: ReturnType<typeof userEvent.setup>) {
  const dialog = await openDialog(user);
  await user.upload(within(dialog).getByLabelText(/File kế hoạch/), PLAN);
  await user.upload(within(dialog).getByLabelText(/Tài liệu tham khảo/), [GUIDE, STYLE]);
  await user.click(within(dialog).getByRole("button", { name: "Tạo bản nháp" }));
  await within(dialog).findByRole("region", { name: "Bản nháp kế hoạch" });
  return dialog;
}

describe("Agent đề xuất kế hoạch thử việc", () => {
  it("sends the files and deadline, then assigns the edited tasks with their reference files", async () => {
    const user = userEvent.setup();
    const { calls } = renderPage({
      [DRAFT]: () => jsonResponse(draftJson()),
      [BATCH]: () => jsonResponse({ items: [taskJson({ id: 41 }), taskJson({ id: 42 })] }, 201),
    });
    const dialog = await openDraft(user);

    const draftForm = calls.find((call) => call.path.endsWith("/plan-draft"))!.form!;
    expect(draftForm.get("deadline")).toBe("2027-01-29");
    expect((draftForm.get("plan_file") as File).name).toBe("ke-hoach.docx");
    expect(draftForm.getAll("reference_files").map((file) => (file as File).name)).toEqual([
      "huong-dan-api.pdf",
      "quy-uoc.docx",
    ]);
    expect(within(dialog).getByText("3 task, từ 22/12/2026 đến 15/01/2027")).toBeInTheDocument();

    const first = within(dialog).getByRole("group", { name: "Đọc tài liệu API" });
    const title = within(first).getByLabelText("Tiêu đề task *");
    await user.clear(title);
    await user.type(title, "Đọc tài liệu API nội bộ");
    await user.click(within(first).getByRole("checkbox", { name: "quy-uoc.docx" }));
    await user.click(within(dialog).getByRole("checkbox", { name: "Giao task Cài môi trường" }));
    const third = within(dialog).getByRole("group", { name: "Viết API đầu tiên" });
    await user.click(within(third).getByRole("checkbox", { name: "huong-dan-api.pdf" }));

    await user.click(within(dialog).getByRole("button", { name: "Giao 2 task" }));
    await waitFor(() => expect(calls.some((call) => call.path.endsWith("/tasks/batch"))).toBe(true));
    const form = calls.find((call) => call.path.endsWith("/tasks/batch"))!.form!;
    expect(JSON.parse(form.get("payload") as string)).toEqual({
      tasks: [
        {
          title: "Đọc tài liệu API nội bộ",
          description: "Mô tả Đọc tài liệu API",
          acceptance_criteria: ["Có sản phẩm bàn giao", "Trình bày với quản lý"],
          starts_on: "2026-12-22",
          due_at: "2026-12-23T17:00:00+07:00",
          reference_indexes: [0, 1],
        },
        {
          title: "Viết API đầu tiên",
          description: "Mô tả Viết API đầu tiên",
          acceptance_criteria: ["Có sản phẩm bàn giao", "Trình bày với quản lý"],
          starts_on: "2026-12-28",
          due_at: "2027-01-04T17:00:00+07:00",
          reference_indexes: [1],
        },
      ],
    });
    expect(form.getAll("reference_files").map((file) => (file as File).name)).toEqual([
      "huong-dan-api.pdf",
      "quy-uoc.docx",
    ]);
    expect(await screen.findByText(/Đã giao 2 task/)).toBeInTheDocument();
  });

  it("requires a plan file and shows which documents were cut", async () => {
    const user = userEvent.setup();
    const { calls } = renderPage({
      [DRAFT]: () =>
        jsonResponse(
          draftJson({
            truncated: true,
            files: [{ name: "ke-hoach.docx", kind: "plan", characters: 30000, truncated: true }],
          }),
        ),
    });
    const dialog = await openDialog(user);
    await user.click(within(dialog).getByRole("button", { name: "Tạo bản nháp" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent("Vui lòng chọn file kế hoạch.");
    expect(calls.some((call) => call.path.endsWith("/plan-draft"))).toBe(false);

    await user.upload(within(dialog).getByLabelText(/File kế hoạch/), PLAN);
    await user.click(within(dialog).getByRole("button", { name: "Tạo bản nháp" }));
    expect(await within(dialog).findByText(/AI chỉ đọc phần đầu: ke-hoach.docx/)).toBeInTheDocument();
  });

  it("asks before replacing an edited draft and locks it while regenerating", async () => {
    const user = userEvent.setup();
    let finish: (response: Response) => void = () => {};
    let count = 0;
    renderPage({
      [DRAFT]: () => {
        count += 1;
        if (count === 1) return jsonResponse(draftJson());
        return new Promise<Response>((resolve) => (finish = resolve));
      },
    });
    const dialog = await openDraft(user);

    await user.type(within(dialog).getAllByLabelText("Tiêu đề task *")[0], " (sửa)");
    await user.click(within(dialog).getByRole("button", { name: "Tạo lại" }));
    const confirm = screen.getByRole("alertdialog", { name: "Tạo lại bản nháp?" });
    await user.click(within(confirm).getByRole("button", { name: "Hủy" }));
    expect(count).toBe(1);

    await user.click(within(dialog).getByRole("button", { name: "Tạo lại" }));
    await user.click(
      within(screen.getByRole("alertdialog", { name: "Tạo lại bản nháp?" })).getByRole("button", { name: "Tạo lại" }),
    );
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Giao 3 task" })).toBeDisabled());
    expect(within(dialog).getAllByLabelText("Tiêu đề task *")[0]).toBeDisabled();
    finish(jsonResponse(draftJson()));
    await waitFor(() => expect(within(dialog).getByRole("button", { name: "Giao 3 task" })).toBeEnabled());
    expect(count).toBe(2);
  });

  it("checks each task before sending and shows server errors", async () => {
    const user = userEvent.setup();
    const { calls } = renderPage({
      [DRAFT]: () => jsonResponse(draftJson()),
      [BATCH]: () => appError(422, "file_infected", "quy-uoc.docx: Tệp không an toàn (phát hiện mã độc)"),
    });
    const dialog = await openDraft(user);
    const first = within(dialog).getByRole("group", { name: "Đọc tài liệu API" });
    await user.type(within(first).getByLabelText(/Tiêu chí nghiệm thu/), "\n3\n4\n5\n6");
    await user.click(within(dialog).getByRole("button", { name: "Giao 3 task" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent('Task "Đọc tài liệu API": tối đa 5 tiêu chí');
    expect(calls.some((call) => call.path.endsWith("/tasks/batch"))).toBe(false);

    await user.clear(within(first).getByLabelText(/Tiêu chí nghiệm thu/));
    await user.type(within(first).getByLabelText(/Tiêu chí nghiệm thu/), "Có báo cáo");
    await user.click(within(dialog).getByRole("button", { name: "Giao 3 task" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent("quy-uoc.docx: Tệp không an toàn");
  });
});
