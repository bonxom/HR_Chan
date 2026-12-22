import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { mapTask } from "./api";
import { ProbationCalendar, hasDot, tasksOn } from "./ProbationCalendar";
import { submissionJson, taskJson } from "./probationTestData";

// Thứ Hai 21/12/2026 … thứ Hai 04/01/2027. Hạn 10:00Z là 17:00 giờ Việt Nam.
const TASKS = [
  mapTask(
    taskJson({
      id: 1,
      title: "Đọc tài liệu",
      starts_on: "2026-12-17",
      due_at: "2026-12-18T10:00:00Z",
      submission: submissionJson({ result: "PASS", review_comment: "Tóm tắt tốt" }),
    }),
  ),
  mapTask(
    taskJson({
      id: 2,
      title: "Viết API",
      starts_on: "2026-12-21",
      due_at: "2026-12-29T10:00:00Z",
      submission: null,
    }),
  ),
  mapTask(
    taskJson({
      id: 3,
      title: "Sửa lỗi",
      starts_on: "2026-12-22",
      due_at: "2026-12-23T10:00:00Z",
      submission: submissionJson({ result: "FAIL", review_comment: "Thiếu test" }),
    }),
  ),
];

function renderCalendar(today = "2026-12-22") {
  render(
    <ProbationCalendar
      tasks={TASKS}
      startDate="2026-12-14"
      endDate="2027-02-12"
      today={today}
      renderTask={(task) => (
        <article aria-label={task.title} data-result={task.submission?.result ?? "none"}>
          {task.submission?.reviewComment}
        </article>
      )}
    />,
  );
}

describe("Lịch task thử việc", () => {
  it("marks working days inside a task and every due day", () => {
    expect(hasDot(TASKS, "2026-12-21")).toBe(true);
    expect(hasDot(TASKS, "2026-12-26")).toBe(false); // thứ Bảy giữa task "Viết API"
    expect(hasDot(TASKS, "2026-12-29")).toBe(true); // ngày đến hạn
    expect(hasDot(TASKS, "2026-12-30")).toBe(false);
    expect(tasksOn(TASKS, "2026-12-23").map((task) => task.title)).toEqual(["Sửa lỗi", "Viết API"]);
  });

  it("opens on today and lists the tasks of the chosen day with their deadlines", async () => {
    const user = userEvent.setup();
    renderCalendar();
    const calendar = screen.getByRole("region", { name: "Lịch task" });
    expect(within(calendar).getByText("Tháng 12/2026")).toBeInTheDocument();
    expect(within(calendar).getByRole("button", { name: "22/12/2026, có task, hôm nay" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(screen.getByTestId("dot-2026-12-17")).toBeInTheDocument();
    expect(screen.queryByTestId("dot-2026-12-20")).not.toBeInTheDocument();

    const today = screen.getByRole("region", { name: "Task ngày 22/12/2026" });
    expect(within(today).getAllByRole("article").map((item) => item.getAttribute("aria-label"))).toEqual([
      "Sửa lỗi",
      "Viết API",
    ]);
    expect(within(today).getByRole("article", { name: "Sửa lỗi" })).toHaveAttribute("data-result", "FAIL");

    await user.click(within(calendar).getByRole("button", { name: "18/12/2026, có task" }));
    const past = screen.getByRole("region", { name: "Task ngày 18/12/2026" });
    const done = within(past).getByRole("article", { name: "Đọc tài liệu" });
    expect(done).toHaveAttribute("data-result", "PASS");
    expect(done).toHaveTextContent("Tóm tắt tốt");

    await user.click(within(calendar).getByRole("button", { name: "20/12/2026" }));
    expect(screen.getByText("Không có task nào trong ngày này.")).toBeInTheDocument();
  });

  it("moves between the months of the probation only", async () => {
    const user = userEvent.setup();
    renderCalendar();
    const calendar = screen.getByRole("region", { name: "Lịch task" });
    expect(within(calendar).getByRole("button", { name: "Tháng trước" })).toBeDisabled();
    await user.click(within(calendar).getByRole("button", { name: "Tháng sau" }));
    await user.click(within(calendar).getByRole("button", { name: "Tháng sau" }));
    expect(within(calendar).getByText("Tháng 2/2027")).toBeInTheDocument();
    expect(within(calendar).getByRole("button", { name: "Tháng sau" })).toBeDisabled();
  });
});
