import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import {
  CriteriaEditor,
  criteriaDraftFrom,
  criteriaInputFrom,
  emptyCriteriaDraft,
  type CriteriaDraft,
} from "./CriteriaEditor";
import { rowErrorKey, type FieldErrors } from "./validation";

const MISSING = "Chưa có ngưỡng đạt, hồ sơ sẽ cần HR đánh giá.";

function Editor({ initial = emptyCriteriaDraft(), errors = {} }: { initial?: CriteriaDraft; errors?: FieldErrors }) {
  const [draft, setDraft] = useState(initial);
  return <>
    <CriteriaEditor value={draft} onChange={setDraft} interviewers={[]} idPrefix="test" errors={errors} />
    <output data-testid="payload">{JSON.stringify(criteriaInputFrom(draft))}</output>
  </>;
}

describe("CriteriaEditor criterion thresholds", () => {
  it("starts blank, accepts two decimals and zero, and maps clearing to null", async () => {
    const user = userEvent.setup();
    render(<Editor />);
    const input = screen.getByRole("spinbutton", { name: "Ngưỡng đạt tiêu chí 1" });
    const threshold = () => JSON.parse(screen.getByTestId("payload").textContent!).criteria[0].threshold;
    expect(input).toHaveValue(null);
    expect(input).toHaveAttribute("min", "0");
    expect(input).toHaveAttribute("max", "100");
    expect(input).toHaveAttribute("step", "0.01");
    expect(threshold()).toBeNull();
    await user.type(input, "85.50");
    expect(input).toHaveValue(85.5);
    expect(threshold()).toBe(85.5);
    await user.clear(input);
    expect(threshold()).toBeNull();
    await user.type(input, "0");
    expect(input).toHaveValue(0);
    expect(threshold()).toBe(0);
  });

  it("explains an unset mandatory threshold without treating it as invalid", async () => {
    const user = userEvent.setup();
    render(<Editor />);
    expect(screen.queryByText(MISSING)).not.toBeInTheDocument();
    await user.click(screen.getByRole("checkbox", { name: "Tiêu chí bắt buộc 1" }));
    expect(screen.getByText(MISSING)).toBeInTheDocument();
    const input = screen.getByRole("spinbutton", { name: "Ngưỡng đạt tiêu chí 1" });
    expect(input).toHaveAccessibleDescription(MISSING);
    expect(input).not.toHaveAttribute("aria-invalid", "true");
    fireEvent.change(input, { target: { value: "0" } });
    expect(screen.queryByText(MISSING)).not.toBeInTheDocument();
    await user.clear(input);
    expect(screen.getByText(MISSING)).toBeInTheDocument();
  });

  it("loads saved thresholds for editing and gives new rows null thresholds", async () => {
    const user = userEvent.setup();
    const initial = criteriaDraftFrom({
      id: 1, versionNo: 2, autoInviteThreshold: 70, createdBy: "hr", createdAt: "2026-11-25",
      criteria: [
        { name: "Python", description: "API", weight: 60, isMandatory: true, threshold: 85.5 },
        { name: "SQL", description: "Queries", weight: 40, isMandatory: true, threshold: 0 },
      ],
    }, []);
    render(<Editor initial={initial} />);
    expect(screen.getByRole("spinbutton", { name: "Ngưỡng đạt tiêu chí 1" })).toHaveValue(85.5);
    expect(screen.getByRole("spinbutton", { name: "Ngưỡng đạt tiêu chí 2" })).toHaveValue(0);
    expect(screen.queryByText(MISSING)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Thêm tiêu chí" }));
    expect(screen.getByRole("spinbutton", { name: "Ngưỡng đạt tiêu chí 3" })).toHaveValue(null);
    expect(JSON.parse(screen.getByTestId("payload").textContent!).criteria.map((item: { threshold: number | null }) => item.threshold)).toEqual([85.5, 0, null]);
  });

  it("associates the threshold validation message with its field", () => {
    const initial = emptyCriteriaDraft();
    initial.criteria[0].threshold = 100.01;
    render(<Editor initial={initial} errors={{ [rowErrorKey(initial.criteria[0].key, "threshold")]: { reason: "le", limit: 100 } }} />);
    const input = screen.getByRole("spinbutton", { name: "Ngưỡng đạt tiêu chí 1" });
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription("Ngưỡng đạt tiêu chí 1 không được lớn hơn 100");
  });
});
