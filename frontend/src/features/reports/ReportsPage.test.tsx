import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { CSRF_ROUTE, errorResponse, jsonResponse, stubFetch, type RouteHandler } from "@/test/apiStub";
import { accountJson } from "@/test/fixtures";
import { ReportsPage } from "./ReportsPage";
import type { AiScreeningReport, FunnelReport, ReportFiltersResponse } from "./types";

const FILTERS_DTO: ReportFiltersResponse = {
  default_from_date: "2026-11-11",
  default_to_date: "2026-12-10",
  departments: [{ id: 1, name: "Engineering" }],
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
  ],
};

const AI_DTO: AiScreeningReport = {
  as_of: "2026-12-10T10:30:00Z",
  filters: {
    from_date: "2026-11-11",
    to_date: "2026-12-10",
    department_id: null,
    department_name: null,
    job_id: null,
    job_title: null,
    criteria_set_id: null,
    criteria_version_no: null,
    group_by: "job",
  },
  summary: {
    total_applications: 12,
    processed_count: 11,
    scored_count: 9,
    needs_review_count: 1,
    failed_count: 1,
    pending_count: 1,
    unscored_rate: "18.18",
    scored_with_total_count: 9,
    avg_score: "74.00",
    median_score: "75.00",
    ai_hr_agreement_count: 4,
    ai_hr_agreement_sample_count: 5,
    ai_hr_agreement_rate: "80.00",
    invite_recommended_hr_invite_rate: "100.00",
    low_score_hr_override_rate: "50.00",
    invite_recommended_interview_pass_rate: "100.00",
    avg_submit_to_scored_hours: "2.00",
    avg_submit_to_invite_hours: "16.00",
    is_small_sample: false,
    rate_samples: {
      unscored_rate: { sample_count: 11, is_small_sample: false },
      ai_hr_agreement_rate: { sample_count: 5, is_small_sample: true },
      invite_recommended_hr_invite_rate: { sample_count: 3, is_small_sample: true },
      low_score_hr_override_rate: { sample_count: 2, is_small_sample: true },
      invite_recommended_interview_pass_rate: { sample_count: 1, is_small_sample: true },
    },
  },
  score_distribution: [
    { label: "0-19", min_score: 0, max_score: 19, count: 0, percentage: "0.00", rate_samples: { percentage: { sample_count: 9, is_small_sample: true } } },
    { label: "20-39", min_score: 20, max_score: 39, count: 2, percentage: "22.22", rate_samples: { percentage: { sample_count: 9, is_small_sample: true } } },
    { label: "40-59", min_score: 40, max_score: 59, count: 1, percentage: "11.11", rate_samples: { percentage: { sample_count: 9, is_small_sample: true } } },
    { label: "60-79", min_score: 60, max_score: 79, count: 4, percentage: "44.44", rate_samples: { percentage: { sample_count: 9, is_small_sample: true } } },
    { label: "80-100", min_score: 80, max_score: 100, count: 2, percentage: "22.22", rate_samples: { percentage: { sample_count: 9, is_small_sample: true } } },
  ],
  recommendation_cohorts: [
    {
      recommendation: "INVITE_RECOMMENDED",
      total_count: 3,
      share_pct: "27.27",
      is_small_sample: true,
      hr_invited_count: 3,
      hr_rejected_count: 0,
      hr_pending_count: 0,
      hr_decided_count: 3,
      hr_invite_rate: "100.00",
      interview_attended_count: 1,
      interview_passed_count: 1,
      interview_failed_count: 0,
      interview_no_show_count: 0,
      interview_outcome_unknown_count: 1,
      interview_pass_rate: "100.00",
      rate_samples: {
        share_pct: { sample_count: 11, is_small_sample: false },
        hr_invite_rate: { sample_count: 3, is_small_sample: true },
        interview_pass_rate: { sample_count: 1, is_small_sample: true },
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
      total_applications: 12,
      scored_count: 9,
      unscored_rate: "18.18",
      avg_score: "74.00",
      ai_hr_agreement_rate: "80.00",
      low_score_hr_override_rate: "50.00",
      interview_pass_rate: "50.00",
      is_small_sample: false,
      rate_samples: {
        unscored_rate: { sample_count: 11, is_small_sample: false },
        ai_hr_agreement_rate: { sample_count: 5, is_small_sample: true },
        low_score_hr_override_rate: { sample_count: 2, is_small_sample: true },
        interview_pass_rate: { sample_count: 2, is_small_sample: true },
      },
    },
  ],
};

const FUNNEL_DTO: FunnelReport = {
  as_of: "2026-12-10T10:35:00Z",
  filters: {
    from_date: "2026-11-11",
    to_date: "2026-12-10",
    department_id: null,
    department_name: null,
    job_id: null,
    job_title: null,
  },
  summary: {
    total_applications: 12,
    invited_count: 9,
    attended_count: 2,
    passed_count: 1,
    avg_submit_to_invite_hours: "16.00",
    is_small_sample: false,
    probation_stage_available: false,
  },
  stages: [
    {
      key: "SUBMITTED",
      count: 12,
      conversion_from_previous_pct: "100.00",
      conversion_from_submitted_pct: "100.00",
      rate_samples: {
        conversion_from_previous_pct: { sample_count: 12, is_small_sample: false },
        conversion_from_submitted_pct: { sample_count: 12, is_small_sample: false },
      },
    },
    {
      key: "INVITED",
      count: 9,
      conversion_from_previous_pct: "75.00",
      conversion_from_submitted_pct: "75.00",
      rate_samples: {
        conversion_from_previous_pct: { sample_count: 12, is_small_sample: false },
        conversion_from_submitted_pct: { sample_count: 12, is_small_sample: false },
      },
    },
    {
      key: "ATTENDED",
      count: 2,
      conversion_from_previous_pct: "22.22",
      conversion_from_submitted_pct: "16.67",
      rate_samples: {
        conversion_from_previous_pct: { sample_count: 9, is_small_sample: true },
        conversion_from_submitted_pct: { sample_count: 12, is_small_sample: false },
      },
    },
    {
      key: "PASSED",
      count: 1,
      conversion_from_previous_pct: "50.00",
      conversion_from_submitted_pct: "8.33",
      rate_samples: {
        conversion_from_previous_pct: { sample_count: 2, is_small_sample: true },
        conversion_from_submitted_pct: { sample_count: 12, is_small_sample: false },
      },
    },
  ],
  dropoffs: {
    pending_review_count: 2,
    rejected_at_screening_count: 1,
    returned_to_review_count: 1,
    rejected_after_invitation_count: 1,
    awaiting_interview_or_result_count: 1,
    candidate_declined_count: 1,
    candidate_no_response_count: 1,
    interview_no_show_count: 1,
    interview_failed_count: 1,
    interview_outcome_unknown_count: 1,
  },
  by_job: [
    {
      job_id: 10,
      job_title: "Backend Engineer",
      department_name: "Engineering",
      submitted_count: 12,
      invited_count: 9,
      attended_count: 2,
      passed_count: 1,
      invite_rate: "75.00",
      interview_pass_rate: "50.00",
      overall_pass_rate: "8.33",
      rate_samples: {
        invite_rate: { sample_count: 12, is_small_sample: false },
        interview_pass_rate: { sample_count: 2, is_small_sample: true },
        overall_pass_rate: { sample_count: 12, is_small_sample: false },
      },
    },
  ],
};

const PROBATION_DTO = {
  as_of: "2026-12-10T10:30:00Z",
  filters: {
    from_date: "2026-11-11",
    to_date: "2026-12-10",
    department_id: null,
    department_name: null,
    job_id: null,
    job_title: null,
  },
  summary: {
    total_probations: 4,
    ongoing_count: 2,
    passed_count: 1,
    failed_count: 1,
    overdue_unconcluded_count: 1,
    pass_rate: "50.00",
    pass_rate_sample: { sample_count: 2, is_small_sample: true },
    avg_duration_days: "53.50",
  },
  tasks: {
    total_tasks: 4,
    avg_tasks_per_probation: "1.00",
    submitted_count: 3,
    on_time_count: 2,
    late_count: 1,
    not_submitted_count: 1,
    passed_count: 2,
    failed_count: 1,
    on_time_rate: "66.67",
    on_time_sample: { sample_count: 3, is_small_sample: true },
    task_pass_rate: "66.67",
    task_pass_sample: { sample_count: 3, is_small_sample: true },
  },
  by_department: [
    {
      department_id: 1,
      department_name: "Phòng Kỹ thuật",
      total_probations: 2,
      passed_count: 1,
      failed_count: 1,
      pass_rate: "50.00",
      pass_rate_sample: { sample_count: 2, is_small_sample: true },
      task_pass_rate: "66.67",
      task_pass_sample: { sample_count: 3, is_small_sample: true },
    },
  ],
};

function setup(extraRoutes: Record<string, RouteHandler> = {}) {
  const account = accountJson({ roles: ["HR"] });
  const stub = stubFetch({
    ...CSRF_ROUTE,
    "POST /api/v1/auth/refresh": () =>
      jsonResponse({ access_token: "hr-tok", token_type: "bearer", expires_in: 300, account }),
    "GET /api/v1/auth/me": () => jsonResponse(account),
    "GET /api/v1/reports/filters": () => jsonResponse(FILTERS_DTO),
    "GET /api/v1/reports/ai-screening": () => jsonResponse(AI_DTO),
    "GET /api/v1/reports/funnel": () => jsonResponse(FUNNEL_DTO),
    "GET /api/v1/reports/probation": () => jsonResponse(PROBATION_DTO),
    ...extraRoutes,
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter>
          <ReportsPage />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
  return stub;
}

afterEach(() => {
  vi.restoreAllMocks();
});

describe("ReportsPage", () => {
  it("loads AI Screening tab by default with real data, switches to Funnel and Probation tabs", async () => {
    const { calls } = setup();

    // Default tab: AI Screening (real API, no mock banner, shows Dữ liệu tính đến)
    expect(await screen.findByText(/Dữ liệu tính đến/)).toHaveTextContent("10/12/2026 17:30 (UTC+7)");
    expect(screen.queryByTestId("mock-data-banner")).not.toBeInTheDocument();

    // Filter change triggers new AI report request with job_id
    fireEvent.change(screen.getByLabelText("Tin tuyển dụng"), { target: { value: "10" } });
    await waitFor(() => {
      expect(
        calls.some((c) => c.path.includes("/api/v1/reports/ai-screening") && c.path.includes("job_id=10")),
      ).toBe(true);
    });

    // Switch to Funnel tab
    fireEvent.click(screen.getByRole("tab", { name: /Phễu tuyển dụng/ }));
    expect(await screen.findByTestId("funnel-stages-card")).toBeInTheDocument();
    expect(screen.getByText(/đã từng có lời mời PV/i)).toBeInTheDocument();
    expect(screen.getByText("Quay lại HR duyệt sau khi đã từng mời PV")).toBeInTheDocument();
    expect(screen.getByText("Bị từ chối sau khi đã từng mời PV")).toBeInTheDocument();
    expect(screen.getByText("Chưa xác định kết quả PV")).toBeInTheDocument();
    expect(screen.getByText(/Giai đoạn Thử việc chưa triển khai/i)).toBeInTheDocument();
    expect(screen.queryByTestId("mock-data-banner")).not.toBeInTheDocument();

    // Switch to Probation tab -> real data with the same filters, export enabled
    fireEvent.click(screen.getByRole("tab", { name: /Hiệu quả thử việc/ }));
    expect(await screen.findByText("Phòng Kỹ thuật")).toBeInTheDocument();
    expect(screen.getByText("53.50 ngày")).toBeInTheDocument();
    expect(screen.getAllByText("50.00%").length).toBeGreaterThan(0);
    expect(screen.queryByTestId("mock-data-banner")).not.toBeInTheDocument();
    expect(
      calls.some((c) => c.path.includes("/api/v1/reports/probation") && c.path.includes("job_id=10")),
    ).toBe(true);
    await waitFor(() => expect(screen.getByRole("button", { name: /Xuất Excel/ })).toBeEnabled());
    expect(screen.getByRole("button", { name: /Xuất PDF/ })).toBeEnabled();
  });

  it("shows the probation empty state and disables export when no probation ended", async () => {
    setup({
      "GET /api/v1/reports/probation": () =>
        jsonResponse({
          ...PROBATION_DTO,
          summary: { ...PROBATION_DTO.summary, total_probations: 0 },
          by_department: [],
        }),
    });
    fireEvent.click(await screen.findByRole("tab", { name: /Hiệu quả thử việc/ }));
    expect(await screen.findByTestId("probation-empty-state")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Xuất Excel/ })).toBeDisabled();
  });

  it("downloads Excel with server filename, disables export on empty data, and shows retry on export error", async () => {
    const serverName = "bao-cao-ai-screening-2026-11-11-den-2026-12-10.xlsx";
    let shouldFail = true;
    const origCreateObjectURL = URL.createObjectURL;
    const origRevokeObjectURL = URL.revokeObjectURL;
    const createObjectURL = vi.fn(() => "blob:report-test");
    const revokeObjectURL = vi.fn();
    URL.createObjectURL = createObjectURL;
    URL.revokeObjectURL = revokeObjectURL;
    const clickedDownloads: string[] = [];
    const origCreateElement = document.createElement.bind(document);
    vi.spyOn(document, "createElement").mockImplementation(((tagName: string) => {
      const el = origCreateElement(tagName);
      if (tagName.toLowerCase() === "a") {
        vi.spyOn(el as HTMLAnchorElement, "click").mockImplementation(() => {
          clickedDownloads.push((el as HTMLAnchorElement).download);
        });
      }
      return el;
    }) as typeof document.createElement);

    try {
      setup({
        "GET /api/v1/reports/ai-screening/export": () => {
          if (shouldFail) {
            shouldFail = false;
            return errorResponse(500, "internal_error", "Không thể tạo tệp báo cáo");
          }
          return new Response(new Uint8Array([80, 75, 3, 4]), {
            status: 200,
            headers: {
              "Content-Type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
              "Content-Disposition": `attachment; filename="${serverName}"; filename*=UTF-8''${serverName}`,
            },
          });
        },
      });

      await screen.findByText(/Dữ liệu tính đến/);
      await waitFor(() => {
        expect(screen.getByRole("button", { name: /Xuất Excel/ })).toBeEnabled();
      });

      // First export attempt fails -> shows error banner with retry
      fireEvent.click(screen.getByRole("button", { name: /Xuất Excel/ }));
      const errAlert = await screen.findByRole("alert");
      expect(errAlert).toHaveTextContent("Không thể tạo tệp báo cáo");

      // Clicking retry succeeds and downloads with server filename
      fireEvent.click(screen.getByRole("button", { name: /Thử xuất lại/ }));
      await waitFor(() => {
        expect(clickedDownloads).toEqual([serverName]);
      });
      expect(createObjectURL).toHaveBeenCalled();
      expect(revokeObjectURL).toHaveBeenCalled();
    } finally {
      URL.createObjectURL = origCreateObjectURL;
      URL.revokeObjectURL = origRevokeObjectURL;
    }
  });

  it("disables export buttons when cohort is empty", async () => {
    setup({
      "GET /api/v1/reports/ai-screening": () =>
        jsonResponse({
          ...AI_DTO,
          summary: { ...AI_DTO.summary, total_applications: 0, processed_count: 0, scored_count: 0 },
          breakdown: [],
        }),
    });

    await screen.findByTestId("ai-empty-state");
    expect(screen.getByRole("button", { name: /Xuất Excel/ })).toBeDisabled();
    expect(screen.getByRole("button", { name: /Xuất PDF/ })).toBeDisabled();
  });
});
