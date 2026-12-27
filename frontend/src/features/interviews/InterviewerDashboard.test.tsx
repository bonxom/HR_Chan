// Lịch của người phỏng vấn trên API giả: lỗi truy vấn quá hạn không được âm thầm hiển thị 0.
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { CSRF_ROUTE, errorResponse, jsonResponse, stubFetch, type RecordedRequest, type RouteHandler } from "@/test/apiStub";
import { accountJson, interviewSummaryJson } from "@/test/fixtures";
import { InterviewerDashboard } from "./InterviewerDashboard";

function renderDashboard() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter initialEntries={["/app/interviewer"]}>
          <InterviewerDashboard />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

const page = (items: unknown[], total = items.length, pageSize = 20) =>
  jsonResponse({ items, total, page: 1, page_size: pageSize });

const params = (call: RecordedRequest) => new URL(call.path, "http://x").searchParams;
const overdueCalls = (calls: RecordedRequest[]) =>
  calls.filter((call) => params(call).get("view") === "overdue");

function dashboardRoutes(extra: Record<string, RouteHandler> = {}): Record<string, RouteHandler> {
  return {
    ...CSRF_ROUTE,
    "POST /api/v1/auth/refresh": () =>
      jsonResponse({ access_token: "tok", token_type: "bearer", expires_in: 300, account: accountJson() }),
    "GET /api/v1/auth/me": () => jsonResponse(accountJson()),
    "GET /api/v1/interviews/mine": (request) =>
      params(request).get("view") === "overdue"
        ? page([], 2, 1)
        : page([interviewSummaryJson()]),
    ...extra,
  };
}

describe("InterviewerDashboard — lỗi truy vấn quá hạn", () => {
  it("truy vấn quá hạn lỗi thì hiện cảnh báo kèm nút Thử lại, không hiện số 0", async () => {
    let fail = true;
    const { calls } = stubFetch(
      dashboardRoutes({
        "GET /api/v1/interviews/mine": (request) => {
          if (params(request).get("view") !== "overdue") return page([interviewSummaryJson()]);
          return fail ? errorResponse(500, "internal", "boom") : page([], 2, 1);
        },
      }),
    );
    renderDashboard();

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Không tải được số buổi quá hạn nhập kết quả.");
    expect(screen.queryByText(/Bạn có 0 buổi quá hạn/)).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /buổi quá hạn nhập kết quả/ })).not.toBeInTheDocument();

    const before = overdueCalls(calls).length;
    fail = false;
    await userEvent.click(within(alert).getByRole("button", { name: "Thử lại" }));

    expect(
      await screen.findByRole("link", { name: /Bạn có 2 buổi quá hạn nhập kết quả/ }),
    ).toHaveAttribute("href", "/app/interviewer/evaluations");
    await waitFor(() => expect(overdueCalls(calls).length).toBeGreaterThan(before));
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
