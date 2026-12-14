import { render, screen, within } from "@testing-library/react";
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { AccountPage } from "@/features/auth/AccountPage";
import { ReportsPage } from "@/features/reports/ReportsPage";
import { HrDashboardOverview } from "@/features/hr/HrDashboardOverview";
import { JobBoard } from "@/features/jobs/JobBoard";
import { ManagerProbationDashboard } from "@/features/probation/ManagerProbationDashboard";
import { DashboardLayout } from "@/shared/layouts/DashboardLayout";
import { CSRF_ROUTE, jsonResponse, stubFetch } from "@/test/apiStub";
import { accountJson } from "@/test/fixtures";
import { MockDataBadge, MockDataBanner } from "./MockDataIndicator";

function renderWithAuth(ui: ReactNode, initialEntry: string) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter initialEntries={[initialEntry]}>
          <Routes>
            <Route path="/app" element={<DashboardLayout />}>
              <Route path="hr" element={<HrDashboardOverview />} />
              <Route path="hr/reports" element={<ReportsPage />} />
              <Route path="manager" element={<ManagerProbationDashboard />} />
              <Route path="account" element={<AccountPage />} />
            </Route>
            <Route path="/" element={ui} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

function stubEmployeeSession(roles: ("HR" | "DEPT_MANAGER")[] = ["HR", "DEPT_MANAGER"]) {
  const account = accountJson({ roles });
  stubFetch({
    ...CSRF_ROUTE,
    "POST /api/v1/auth/refresh": () =>
      jsonResponse({
        access_token: "token",
        token_type: "bearer",
        expires_in: 300,
        account,
      }),
    "GET /api/v1/auth/me": () => jsonResponse(account),
    "GET /api/v1/manager/probations": () => jsonResponse({ items: [] }),
    "GET /api/v1/reports/filters": () =>
      jsonResponse({
        default_from_date: "2026-11-11",
        default_to_date: "2026-12-10",
        departments: [],
        jobs: [],
      }),
    "GET /api/v1/reports/ai-screening": () =>
      jsonResponse({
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
          total_applications: 0,
          processed_count: 0,
          scored_count: 0,
          needs_review_count: 0,
          failed_count: 0,
          pending_count: 0,
          unscored_rate: null,
          scored_with_total_count: 0,
          avg_score: null,
          median_score: null,
          ai_hr_agreement_count: 0,
          ai_hr_agreement_sample_count: 0,
          ai_hr_agreement_rate: null,
          invite_recommended_hr_invite_rate: null,
          low_score_hr_override_rate: null,
          invite_recommended_interview_pass_rate: null,
          avg_submit_to_scored_hours: null,
          avg_submit_to_invite_hours: null,
          is_small_sample: false,
          rate_samples: {},
        },
        score_distribution: [],
        recommendation_cohorts: [],
        breakdown: [],
      }),
  });
}

describe("MockDataIndicator", () => {
  it("renders MockDataBadge variants and MockDataBanner with custom description", () => {
    render(
      <div>
        <MockDataBadge variant="sidebar" />
        <MockDataBanner description="Đang dùng dữ liệu giả lập từ mockStore." />
      </div>,
    );

    expect(screen.getByText("MOCK")).toBeInTheDocument();
    expect(screen.getByTestId("mock-data-banner")).toHaveTextContent("DỮ LIỆU MOCK");
    expect(screen.getByTestId("mock-data-banner")).toHaveTextContent(
      "Đang dùng dữ liệu giả lập từ mockStore.",
    );
  });

  it("does not mark real API navigation items as MOCK and omits the banner on real API pages", async () => {
    stubEmployeeSession(["HR", "DEPT_MANAGER"]);
    renderWithAuth(null, "/app/account");

    const accountHeading = await screen.findByRole("heading", { name: "Tài khoản của tôi" });
    expect(accountHeading).toBeInTheDocument();
    expect(screen.queryByTestId("mock-data-banner")).not.toBeInTheDocument();

    const nav = screen.getByRole("navigation");
    const reportsLink = within(nav).getByRole("link", { name: /Báo cáo & Phễu tuyển dụng/ });
    const managerLink = within(nav).getByRole("link", { name: /Quản lý Đợt thử việc/ });
    const calendarLink = within(nav).getByRole("link", { name: /Lịch phỏng vấn/ });
    const overviewLink = within(nav).getByRole("link", { name: /Tổng quan Tuyển dụng/ });
    const accountLink = within(nav).getByRole("link", { name: /Tài khoản của tôi/ });

    expect(within(managerLink).queryByText("MOCK")).not.toBeInTheDocument();
    expect(within(reportsLink).queryByText("MOCK")).not.toBeInTheDocument();
    expect(within(calendarLink).queryByText("MOCK")).not.toBeInTheDocument();
    expect(within(overviewLink).queryByText("MOCK")).not.toBeInTheDocument();
    expect(within(accountLink).queryByText("MOCK")).not.toBeInTheDocument();
  });

  it("omits the mock data banner on the API-backed manager probation page", async () => {
    stubEmployeeSession(["DEPT_MANAGER"]);
    renderWithAuth(null, "/app/manager");
    expect(await screen.findByText("Bạn chưa phụ trách đợt thử việc nào.")).toBeInTheDocument();
    expect(screen.queryByTestId("mock-data-banner")).not.toBeInTheDocument();
  });

  it("omits the mock data banner on the real HR reports AI tab", async () => {
    stubEmployeeSession(["HR"]);
    renderWithAuth(null, "/app/hr/reports");
    await screen.findByTestId("ai-empty-state");
    expect(screen.queryByTestId("mock-data-banner")).not.toBeInTheDocument();
  });

  it("omits the mock data banner on the API-backed candidate job board", async () => {
    // Giữ yêu cầu ở trạng thái chờ: trang đã dùng API công khai thật, không phải mockStore.
    vi.spyOn(globalThis, "fetch").mockImplementation(() => new Promise<Response>(() => {}));
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter>
          <JobBoard />
        </MemoryRouter>
      </QueryClientProvider>,
    );

    expect(await screen.findByRole("status")).toHaveTextContent(/đang tải/i);
    expect(screen.queryByTestId("mock-data-banner")).not.toBeInTheDocument();
  });
});
