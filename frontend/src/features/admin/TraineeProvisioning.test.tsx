import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router";
import { describe, expect, it } from "vitest";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { ToastContainer } from "@/shared/components/ui/Toast";
import { CSRF_ROUTE, errorResponse, jsonResponse, stubFetch, type RouteHandler } from "@/test/apiStub";
import { adminAccountJson } from "@/test/fixtures";
import { TraineeProvisioning } from "./TraineeProvisioning";

const ITEM = {
  application_id: 11,
  version: 3,
  candidate_name: "Nguyễn Văn Ứng Viên",
  job_title: "Lập trình viên Backend",
  department: "Phòng Kỹ thuật",
  start_date: "2026-12-14",
  duration_days: 60,
  manager_name: "Trần Quản Lý",
};
const LIST = "GET /api/v1/admin/trainee-provisioning";
const PROVISION = "POST /api/v1/admin/trainee-provisioning/11";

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
          <TraineeProvisioning />
          <ToastContainer />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
  return result;
}

async function openForm(user: ReturnType<typeof userEvent.setup>, email: string) {
  await user.click(await screen.findByRole("button", { name: "Cấp tài khoản" }));
  await user.type(screen.getByLabelText("Email công ty"), email);
  await user.click(screen.getByRole("button", { name: "Tạo tài khoản" }));
}

describe("Cấp tài khoản thử việc", () => {
  it("lists pending trainees and provisions with the company email and version", async () => {
    const user = userEvent.setup();
    let provisioned = false;
    const { calls } = renderPage({
      [LIST]: () => jsonResponse({ items: provisioned ? [] : [ITEM] }),
      [PROVISION]: () => {
        provisioned = true;
        return jsonResponse({ application_status: "ON_PROBATION" }, 201);
      },
    });
    expect(await screen.findByText("Nguyễn Văn Ứng Viên")).toBeInTheDocument();
    expect(screen.getByText("14/12/2026")).toBeInTheDocument();
    expect(screen.getByText("Trần Quản Lý")).toBeInTheDocument();
    await openForm(user, "trainee.new@sis.hust.edu.vn");
    await waitFor(() =>
      expect(calls.find((call) => call.method === "POST" && call.path.endsWith("/11"))?.body).toEqual({
        company_email: "trainee.new@sis.hust.edu.vn",
        version: 3,
      }),
    );
    expect(await screen.findByText(/Đã cấp tài khoản thử việc/)).toBeInTheDocument();
    expect(await screen.findByText("Không có hồ sơ nào đang chờ cấp tài khoản.")).toBeInTheDocument();
  });

  it("shows the backend message for a wrong domain and a duplicate email", async () => {
    const user = userEvent.setup();
    let attempt = 0;
    renderPage({
      [LIST]: () => jsonResponse({ items: [ITEM] }),
      [PROVISION]: () => {
        attempt += 1;
        return attempt === 1
          ? errorResponse(422, "invalid_company_email", "Email phải thuộc tên miền công ty")
          : errorResponse(409, "duplicate_email", "Email công ty đã được dùng cho tài khoản khác");
      },
    });
    await openForm(user, "trainee@gmail.com");
    expect(await screen.findByText("Email phải thuộc tên miền công ty")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Tạo tài khoản" }));
    expect(await screen.findByText("Email công ty đã được dùng cho tài khoản khác")).toBeInTheDocument();
    expect(screen.getByLabelText("Email công ty")).toBeInTheDocument();
  });
});
