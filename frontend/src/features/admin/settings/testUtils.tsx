import { render } from "@testing-library/react";
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { CSRF_ROUTE, jsonResponse } from "@/test/apiStub";
import { adminAccountJson } from "@/test/fixtures";

export const ADMIN_SESSION = {
  ...CSRF_ROUTE,
  "POST /api/v1/auth/refresh": () =>
    jsonResponse({
      access_token: "admin-token",
      token_type: "bearer",
      expires_in: 300,
      account: adminAccountJson(),
    }),
  "GET /api/v1/auth/me": () => jsonResponse(adminAccountJson()),
};

export function renderAdmin(ui: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, gcTime: 0 }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter>{ui}</MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

const STAMP = "2026-12-15T01:00:00.123456Z";

export function settingJson(
  key: string,
  value: unknown,
  min: number | null,
  max: number | null,
  unit: string | null,
  overrides: Record<string, unknown> = {},
) {
  return {
    key,
    value,
    default: value,
    min,
    max,
    decimals: 0,
    unit,
    updated_at: STAMP,
    updated_by: null,
    ...overrides,
  };
}

/** Same shape and order as GET /api/v1/admin/settings. */
export function settingsJson() {
  return [
    settingJson("working_hours", { start: "08:00", end: "17:30" }, null, null, null),
    settingJson("interview_duration_minutes", 60, 15, 180, "phút"),
    settingJson("interview_gap_days", 1, 1, 5, "ngày làm việc"),
    settingJson("max_reschedule_requests", 2, 0, 5, "lần"),
    settingJson("response_deadline_days", 2, 1, 5, "ngày làm việc"),
    settingJson("hr_review_days", 5, 1, 10, "ngày làm việc"),
    settingJson("otp_ttl_minutes", 10, 1, 15, "phút", {
      default: 5,
      updated_by: "Quản trị Một",
    }),
    settingJson("submission_ttl_hours", 24, 1, 72, "giờ"),
    settingJson("talent_pool_months", 12, 1, 24, "tháng"),
    settingJson("session_idle_minutes", 30, 5, 120, "phút"),
    settingJson("auto_invite_threshold", 70, 0, 100, "điểm", { decimals: 2 }),
    settingJson("job_suggestion_limit", 5, 1, 10, "việc làm"),
  ];
}
