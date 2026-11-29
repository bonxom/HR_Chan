// Lịch phỏng vấn HR trên API giả: tab gửi đúng bộ lọc, hiển thị ghi chú đổi lịch, rỗng và lỗi.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { CSRF_ROUTE, errorResponse, jsonResponse, stubFetch, type RecordedRequest, type RouteHandler } from "@/test/apiStub";
import { accountJson } from "@/test/fixtures";
import { InterviewCalendar } from "./InterviewCalendar";
import { interviewJson } from "./testFixtures";

const ROUTE = "GET /api/v1/interviews";

function renderCalendar() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter initialEntries={["/app/hr/interviews"]}>
          <InterviewCalendar />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

function routes(handler: RouteHandler): Record<string, RouteHandler> {
  return {
    ...CSRF_ROUTE,
    "POST /api/v1/auth/refresh": () =>
      jsonResponse({ access_token: "hr-token", token_type: "bearer", expires_in: 300, account: accountJson() }),
    "GET /api/v1/auth/me": () => jsonResponse(accountJson()),
    [ROUTE]: handler,
  };
}

const page = (items: unknown[], total = items.length) => jsonResponse({ items, total, page: 1, page_size: 20 });
const params = (call: RecordedRequest) => new URL(call.path, "http://localhost").searchParams;
const scheduleCalls = (calls: RecordedRequest[]) =>
  calls.filter((call) => call.path.startsWith("/api/v1/interviews") && params(call).get("page_size") !== "1");

describe("InterviewCalendar", () => {
  it("mặc định hiện các buổi sắp tới từ API, không còn dữ liệu mock", async () => {
    const { calls } = stubFetch(routes(() => page([interviewJson({ status: "CONFIRMED" })])));
    renderCalendar();

    expect(await screen.findByText("Trần Thị B")).toBeInTheDocument();
    expect(screen.getByText("Kỹ sư Backend")).toBeInTheDocument();
    expect(screen.getByText(/Dev HR/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Vào phòng Meet/ })).toHaveAttribute(
      "href",
      "https://meet.google.com/abc-defg-hij",
    );
    expect(screen.queryByTestId("mock-data-banner")).not.toBeInTheDocument();

    const first = scheduleCalls(calls)[0];
    expect(params(first).getAll("status")).toEqual(["SCHEDULED", "CONFIRMED"]);
    expect(params(first).get("order")).toBe("asc");
    expect(params(first).get("start_from")).toMatch(/^\d{4}-\d{2}-\d{2}T/);
  });

  it("tab Cần xử lý đổi lịch lọc theo trạng thái và hiện ghi chú của ứng viên", async () => {
    const { calls } = stubFetch(
      routes((request) =>
        params(request).getAll("status").includes("RESCHEDULE_REQUESTED")
          ? page([
              interviewJson({
                id: 7,
                status: "RESCHEDULE_REQUESTED",
                reschedule_note: "Tôi bận buổi sáng",
                needs_manual_calendar_fix: true,
              }),
            ])
          : page([]),
      ),
    );
    renderCalendar();
    await screen.findByText("Không có buổi phỏng vấn nào sắp tới.");

    await userEvent.click(screen.getByRole("tab", { name: /Cần xử lý đổi lịch/ }));

    expect(await screen.findByText(/Tôi bận buổi sáng/)).toBeInTheDocument();
    expect(screen.getByText("Cần sửa lịch thủ công")).toBeInTheDocument();
    const last = scheduleCalls(calls).at(-1)!;
    expect(params(last).getAll("status")).toEqual(["RESCHEDULE_REQUESTED"]);
    expect(params(last).get("start_from")).toBeNull();
  });

  it("báo lỗi và cho thử lại", async () => {
    let fail = true;
    stubFetch(routes(() => (fail ? errorResponse(500, "internal", "boom") : page([interviewJson()]))));
    renderCalendar();

    expect(await screen.findByText("Không tải được lịch phỏng vấn. Vui lòng thử lại.")).toBeInTheDocument();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Thử lại" }));

    await waitFor(() => expect(screen.getByText("Trần Thị B")).toBeInTheDocument());
  });
});
