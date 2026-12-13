import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { AiScreeningReportView } from "./AiScreeningReportView";
import type { AiScreeningReport } from "./types";

function sampleReport(overrides?: Partial<AiScreeningReport>): AiScreeningReport {
  return {
    as_of: "2026-12-10T10:30:00Z",
    filters: {
      from_date: "2026-11-11",
      to_date: "2026-12-10",
      department_id: null,
      department_name: null,
      job_id: 10,
      job_title: "Backend Engineer",
      criteria_set_id: null,
      criteria_version_no: null,
      group_by: "job",
    },
    summary: {
      total_applications: 100,
      processed_count: 100,
      scored_count: 98,
      needs_review_count: 1,
      failed_count: 1,
      pending_count: 0,
      unscored_rate: "2.00",
      scored_with_total_count: 98,
      avg_score: "76.50",
      median_score: "78.00",
      ai_hr_agreement_count: 1,
      ai_hr_agreement_sample_count: 1,
      ai_hr_agreement_rate: "100.00",
      invite_recommended_hr_invite_rate: "100.00",
      low_score_hr_override_rate: null,
      invite_recommended_interview_pass_rate: "100.00",
      avg_submit_to_scored_hours: "1.50",
      avg_submit_to_invite_hours: "12.00",
      is_small_sample: false,
      rate_samples: {
        unscored_rate: { sample_count: 100, is_small_sample: false },
        ai_hr_agreement_rate: { sample_count: 1, is_small_sample: true },
        invite_recommended_hr_invite_rate: { sample_count: 1, is_small_sample: true },
        low_score_hr_override_rate: { sample_count: 0, is_small_sample: false },
        invite_recommended_interview_pass_rate: { sample_count: 1, is_small_sample: true },
      },
    },
    score_distribution: [
      { label: "0-19", min_score: 0, max_score: 19, count: 2, percentage: "2.04", rate_samples: { percentage: { sample_count: 98, is_small_sample: false } } },
      { label: "20-39", min_score: 20, max_score: 39, count: 8, percentage: "8.16", rate_samples: { percentage: { sample_count: 98, is_small_sample: false } } },
      { label: "40-59", min_score: 40, max_score: 59, count: 18, percentage: "18.37", rate_samples: { percentage: { sample_count: 98, is_small_sample: false } } },
      { label: "60-79", min_score: 60, max_score: 79, count: 35, percentage: "35.71", rate_samples: { percentage: { sample_count: 98, is_small_sample: false } } },
      { label: "80-100", min_score: 80, max_score: 100, count: 35, percentage: "35.71", rate_samples: { percentage: { sample_count: 98, is_small_sample: false } } },
    ],
    recommendation_cohorts: [
      {
        recommendation: "INVITE_RECOMMENDED",
        total_count: 40,
        share_pct: "40.00",
        is_small_sample: false,
        hr_invited_count: 1,
        hr_rejected_count: 0,
        hr_pending_count: 39,
        hr_decided_count: 1,
        hr_invite_rate: "100.00",
        interview_attended_count: 1,
        interview_passed_count: 1,
        interview_failed_count: 0,
        interview_no_show_count: 0,
        interview_outcome_unknown_count: 2,
        interview_pass_rate: "100.00",
        rate_samples: {
          share_pct: { sample_count: 100, is_small_sample: false },
          hr_invite_rate: { sample_count: 1, is_small_sample: true },
          interview_pass_rate: { sample_count: 1, is_small_sample: true },
        },
      },
      {
        recommendation: "LOW_SCORE",
        total_count: 10,
        share_pct: "10.00",
        is_small_sample: false,
        hr_invited_count: 0,
        hr_rejected_count: 0,
        hr_pending_count: 10,
        hr_decided_count: 0,
        hr_invite_rate: null,
        interview_attended_count: 0,
        interview_passed_count: 0,
        interview_failed_count: 0,
        interview_no_show_count: 0,
        interview_outcome_unknown_count: 0,
        interview_pass_rate: null,
        rate_samples: {
          share_pct: { sample_count: 100, is_small_sample: false },
          hr_invite_rate: { sample_count: 0, is_small_sample: false },
          interview_pass_rate: { sample_count: 0, is_small_sample: false },
        },
      },
    ],
    breakdown: [
      {
        job_id: 10,
        job_title: "Backend Engineer",
        department_name: "Engineering",
        criteria_set_id: null,
        criteria_version_no: null,
        job_threshold: null,
        total_applications: 100,
        scored_count: 98,
        unscored_rate: "2.00",
        avg_score: "76.50",
        ai_hr_agreement_rate: "100.00",
        low_score_hr_override_rate: null,
        interview_pass_rate: "100.00",
        is_small_sample: false,
        rate_samples: {
          unscored_rate: { sample_count: 100, is_small_sample: false },
          ai_hr_agreement_rate: { sample_count: 1, is_small_sample: true },
          low_score_hr_override_rate: { sample_count: 0, is_small_sample: false },
          interview_pass_rate: { sample_count: 1, is_small_sample: true },
        },
      },
    ],
    ...overrides,
  };
}

describe("AiScreeningReportView", () => {
  it("renders KPIs, small rate_sample warning inside 100-app cohort, zero denominator as Chưa có dữ liệu, and unknown outcome separately", () => {
    const onGroupByChange = vi.fn();
    render(
      <AiScreeningReportView
        report={sampleReport()}
        isLoading={false}
        error={null}
        canGroupByCriteriaVersion
        groupBy="job"
        onGroupByChange={onGroupByChange}
        onRetry={vi.fn()}
      />,
    );

    // Observation time displayed in UTC+7
    expect(screen.getByText(/Dữ liệu tính đến/)).toHaveTextContent("10/12/2026 17:30 (UTC+7)");
    // Cohort itself has 100 applications -> no top small-sample cohort banner
    expect(screen.queryByTestId("ai-small-sample-banner")).not.toBeInTheDocument();

    // Pass rate KPI has n = 1 and small-sample warning even in a 100-app cohort
    const passKpi = screen.getByTestId("kpi-invite-pass-rate");
    expect(passKpi).toHaveTextContent("100.00%");
    expect(passKpi).toHaveTextContent("n = 1");
    expect(passKpi).toHaveTextContent(/Mẫu nhỏ/i);

    // Zero denominator KPI shows "Chưa có dữ liệu", never "0%" or "Mẫu nhỏ"
    const overrideKpi = screen.getByTestId("kpi-low-score-override");
    expect(overrideKpi).toHaveTextContent("Chưa có dữ liệu");
    expect(overrideKpi).toHaveTextContent("n = 0");
    expect(overrideKpi).not.toHaveTextContent("0%");
    expect(overrideKpi).not.toHaveTextContent(/Mẫu nhỏ/i);

    // Unknown interview outcome shown separately with dedicated label
    const cohortTable = screen.getByTestId("recommendation-cohorts-table");
    expect(cohortTable).toHaveTextContent("Quyết định HR hiện tại");
    expect(cohortTable).toHaveTextContent("Chưa xác định kết quả PV");
    const inviteRow = within(cohortTable).getByText("Đề xuất mời PV").closest("tr");
    expect(inviteRow).not.toBeNull();
    expect(inviteRow).toHaveTextContent("2");

    // Breakdown toggle works when a job is selected
    fireEvent.click(screen.getByRole("button", { name: "Theo phiên bản tiêu chí" }));
    expect(onGroupByChange).toHaveBeenCalledWith("criteria_version");
  });

  it("renders loading, error with retry, and empty states", () => {
    const onRetry = vi.fn();
    const { rerender } = render(
      <AiScreeningReportView
        report={undefined}
        isLoading
        error={null}
        canGroupByCriteriaVersion={false}
        groupBy="job"
        onGroupByChange={vi.fn()}
        onRetry={onRetry}
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent(/Đang tải/i);

    rerender(
      <AiScreeningReportView
        report={undefined}
        isLoading={false}
        error={new Error("Lỗi kết nối máy chủ")}
        canGroupByCriteriaVersion={false}
        groupBy="job"
        onGroupByChange={vi.fn()}
        onRetry={onRetry}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Lỗi kết nối máy chủ");
    fireEvent.click(screen.getByRole("button", { name: /Thử lại/i }));
    expect(onRetry).toHaveBeenCalledTimes(1);

    const empty = sampleReport({
      summary: { ...sampleReport().summary, total_applications: 0, processed_count: 0, scored_count: 0, is_small_sample: false },
      breakdown: [],
    });
    rerender(
      <AiScreeningReportView
        report={empty}
        isLoading={false}
        error={null}
        canGroupByCriteriaVersion={false}
        groupBy="job"
        onGroupByChange={vi.fn()}
        onRetry={onRetry}
      />,
    );
    expect(screen.getByTestId("ai-empty-state")).toHaveTextContent(/Chưa có hồ sơ/i);
  });
});
