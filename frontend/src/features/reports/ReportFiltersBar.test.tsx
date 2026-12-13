import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { ReportFiltersBar } from "./ReportFiltersBar";
import type { ReportFilterParams, ReportFiltersResponse } from "./types";

const OPTIONS: ReportFiltersResponse = {
  default_from_date: "2026-11-11",
  default_to_date: "2026-12-10",
  departments: [
    { id: 1, name: "Engineering" },
    { id: 2, name: "Operations" },
  ],
  jobs: [
    {
      id: 10,
      title: "Backend Engineer",
      department_id: 1,
      department_name: "Engineering",
      status: "OPEN",
      criteria_versions: [
        { id: 102, version_no: 2, job_threshold: "80.00" },
        { id: 101, version_no: 1, job_threshold: "70.00" },
      ],
    },
    {
      id: 20,
      title: "Ops Specialist",
      department_id: 2,
      department_name: "Operations",
      status: "OPEN",
      criteria_versions: [{ id: 201, version_no: 1, job_threshold: "65.00" }],
    },
  ],
};

function Harness({ showCriteriaVersion = true }: { showCriteriaVersion?: boolean }) {
  const [value, setValue] = useState<ReportFilterParams>({
    fromDate: "2026-11-11",
    toDate: "2026-12-10",
    departmentId: null,
    jobId: null,
    criteriaSetId: null,
    groupBy: "job",
  });
  return (
    <div>
      <ReportFiltersBar
        value={value}
        options={OPTIONS}
        showCriteriaVersion={showCriteriaVersion}
        onChange={setValue}
        onReset={() =>
          setValue({
            fromDate: OPTIONS.default_from_date,
            toDate: OPTIONS.default_to_date,
            departmentId: null,
            jobId: null,
            criteriaSetId: null,
            groupBy: "job",
          })
        }
      />
      <output data-testid="state">{JSON.stringify(value)}</output>
    </div>
  );
}

describe("ReportFiltersBar", () => {
  it("applies quick range presets and validates reversed or too-long dates", () => {
    render(<Harness />);

    fireEvent.click(screen.getByRole("button", { name: "7 ngày" }));
    let state = JSON.parse(screen.getByTestId("state").textContent ?? "{}") as ReportFilterParams;
    expect(state.fromDate).toBe("2026-12-04");
    expect(state.toDate).toBe("2026-12-10");

    // Reversed date range shows client validation error
    fireEvent.change(screen.getByLabelText("Từ ngày"), { target: { value: "2026-12-15" } });
    expect(screen.getByRole("alert")).toHaveTextContent("không được lớn hơn");

    // > 366 days shows client validation error
    fireEvent.change(screen.getByLabelText("Từ ngày"), { target: { value: "2025-12-01" } });
    expect(screen.getByRole("alert")).toHaveTextContent("366");

    // Reset restores defaults and clears errors
    fireEvent.click(screen.getByRole("button", { name: /Đặt lại/ }));
    state = JSON.parse(screen.getByTestId("state").textContent ?? "{}") as ReportFilterParams;
    expect(state.fromDate).toBe("2026-11-11");
    expect(state.toDate).toBe("2026-12-10");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("cascades department -> job -> criteria version and clears incompatible selections", () => {
    render(<Harness showCriteriaVersion />);

    // Select Engineering department -> Ops job disappears from job options
    fireEvent.change(screen.getByLabelText("Phòng ban"), { target: { value: "1" } });
    const jobSelect = screen.getByLabelText("Tin tuyển dụng") as HTMLSelectElement;
    expect(Array.from(jobSelect.options).map((o) => o.textContent)).toContain("Backend Engineer");
    expect(Array.from(jobSelect.options).map((o) => o.textContent)).not.toContain("Ops Specialist");

    // Select Backend Engineer -> criteria version select becomes enabled and lists v2, v1
    fireEvent.change(jobSelect, { target: { value: "10" } });
    const criteriaSelect = screen.getByLabelText("Phiên bản tiêu chí") as HTMLSelectElement;
    expect(criteriaSelect.disabled).toBe(false);
    fireEvent.change(criteriaSelect, { target: { value: "102" } });

    let state = JSON.parse(screen.getByTestId("state").textContent ?? "{}") as ReportFilterParams;
    expect(state.jobId).toBe(10);
    expect(state.criteriaSetId).toBe(102);

    // Switching department to Operations clears jobId and criteriaSetId
    fireEvent.change(screen.getByLabelText("Phòng ban"), { target: { value: "2" } });
    state = JSON.parse(screen.getByTestId("state").textContent ?? "{}") as ReportFilterParams;
    expect(state.departmentId).toBe(2);
    expect(state.jobId).toBeNull();
    expect(state.criteriaSetId).toBeNull();
    expect(state.groupBy).toBe("job");
  });

  it("hides criteria version select when showCriteriaVersion is false", () => {
    render(<Harness showCriteriaVersion={false} />);
    expect(screen.queryByLabelText("Phiên bản tiêu chí")).not.toBeInTheDocument();
  });
});
