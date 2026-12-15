import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { ToastContainer } from "@/shared/components/ui/Toast";
import { CSRF_ROUTE, errorResponse, jsonResponse, stubFetch, type RouteHandler } from "@/test/apiStub";
import { adminAccountJson } from "@/test/fixtures";
import { ProbationAccounts } from "./ProbationAccounts";

const ID = "7d3f0c55-0b7a-4c1e-9a55-2f1a1f0f0a01";
const ITEM = {
  account_id: ID,
  full_name: "Lê Thử Việc",
  email: "le.thuviec@sis.hust.edu.vn",
  job_title: "Lập trình viên Backend",
  department_name: "Phòng Kỹ thuật",
  end_date: "2027-01-14",
  concluded_at: "2027-01-12T03:00:00Z",
};
const LIST = "GET /api/v1/admin/probation-accounts";
const ROLES = `POST /api/v1/admin/probation-accounts/${ID}/roles`;
const LOCK = `POST /api/v1/admin/probation-accounts/${ID}/lock`;

function renderPage(extra: Record<string, RouteHandler>) {
  const result = stubFetch({
    ...CSRF_ROUTE,
    "POST /api/v1/auth/refresh": () =>
      jsonResponse({ access_token: "admin-token", token_type: "bearer", expires_in: 300, account: adminAccountJson() }),
    "GET /api/v1/auth/me": () => jsonResponse(adminAccountJson()),
    ...extra,
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter>
          <ProbationAccounts />
          <ToastContainer />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
  return result;
}

describe("Tài khoản thử việc chờ xử lý", () => {
  it("lists pending trainees and assigns new roles", async () => {
    const user = userEvent.setup();
    let done = false;
    const { calls } = renderPage({
      [LIST]: () => jsonResponse({ items: done ? [] : [ITEM] }),
      [ROLES]: () => {
        done = true;
        return jsonResponse({ account_id: ID, roles: ["INTERVIEWER", "DEPT_MANAGER"], status: "ACTIVE" });
      },
    });
    expect(await screen.findByText("Lê Thử Việc")).toBeInTheDocument();
    expect(screen.getByText("14/01/2027")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Gán vai trò" }));
    await user.click(screen.getByRole("button", { name: "Lưu vai trò" }));
    expect(await screen.findByText("Chọn ít nhất một vai trò.")).toBeInTheDocument();
    await user.click(screen.getByLabelText("Người phỏng vấn"));
    await user.click(screen.getByLabelText("Quản lý bộ phận"));
    await user.click(screen.getByRole("button", { name: "Lưu vai trò" }));
    await waitFor(() =>
      expect(calls.find((call) => call.method === "POST" && call.path.endsWith("/roles"))?.body).toEqual({
        roles: ["INTERVIEWER", "DEPT_MANAGER"],
      }),
    );
    expect(await screen.findByText(/Đã gán vai trò mới cho Lê Thử Việc/)).toBeInTheDocument();
    expect(await screen.findByText("Không có tài khoản thử việc nào chờ xử lý.")).toBeInTheDocument();
  });

  it("locks with the completion reason and shows backend errors", async () => {
    const user = userEvent.setup();
    let attempt = 0;
    const { calls } = renderPage({
      [LIST]: () => jsonResponse({ items: [ITEM] }),
      [LOCK]: () => {
        attempt += 1;
        return attempt === 1
          ? errorResponse(409, "invalid_status_transition", "Tài khoản đã bị khóa")
          : jsonResponse({ account_id: ID, roles: ["PROBATION"], status: "LOCKED" });
      },
    });
    await user.click(await screen.findByRole("button", { name: "Khóa" }));
    expect(screen.getByText(/Khóa tài khoản của Lê Thử Việc/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Xác nhận khóa" }));
    expect(await screen.findByText("Tài khoản đã bị khóa")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Xác nhận khóa" }));
    expect(await screen.findByText(/Đã khóa tài khoản Lê Thử Việc/)).toBeInTheDocument();
    expect(calls.filter((call) => call.method === "POST" && call.path.endsWith("/lock"))).toHaveLength(2);
  });
});
