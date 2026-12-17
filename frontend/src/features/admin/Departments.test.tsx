import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, Route, Routes } from "react-router";
import { describe, expect, it } from "vitest";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { Departments } from "./Departments";
import { CSRF_ROUTE, errorResponse, jsonResponse, stubFetch } from "@/test/apiStub";
import { adminAccountJson } from "@/test/fixtures";

function renderPage(ui: ReactNode) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter initialEntries={["/app/admin/departments"]}>
          <Routes>
            <Route path="/app/admin/departments" element={ui} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

const session = {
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

const items = [
  { id: 1, name: "Phòng Kỹ thuật", is_active: true },
  { id: 2, name: "Phòng Cũ", is_active: false },
];

describe("Departments", () => {
  it("lists every department, adds one and renames another", async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch({
      ...session,
      "GET /api/v1/admin/departments": () => jsonResponse({ items }),
      "POST /api/v1/admin/departments": () =>
        jsonResponse({ id: 3, name: "Phòng Dữ liệu", is_active: true }, 201),
      "PATCH /api/v1/admin/departments/1": () =>
        jsonResponse({ id: 1, name: "Phòng Kỹ thuật số", is_active: true }),
    });

    renderPage(<Departments />);
    expect(await screen.findByText("Phòng Kỹ thuật")).toBeInTheDocument();
    expect(screen.getByText("Ngừng hoạt động")).toBeInTheDocument();
    expect(calls.some((call) => call.path.includes("include_inactive=true"))).toBe(true);

    await user.type(screen.getByLabelText("Tên phòng ban mới"), "Phòng Dữ liệu");
    await user.click(screen.getByRole("button", { name: "Thêm" }));
    const created = () =>
      calls.find((call) => call.method === "POST" && call.path === "/api/v1/admin/departments");
    await waitFor(() => expect(created()?.body).toEqual({ name: "Phòng Dữ liệu" }));

    const row = screen.getByTestId("department-row-1");
    await user.click(within(row).getByRole("button", { name: "Đổi tên" }));
    const input = within(row).getByLabelText("Tên mới");
    await user.clear(input);
    await user.type(input, "Phòng Kỹ thuật số");
    await user.click(within(row).getByRole("button", { name: "Lưu" }));
    await waitFor(() =>
      expect(calls.find((call) => call.method === "PATCH")?.body).toEqual({
        name: "Phòng Kỹ thuật số",
      }),
    );
  });

  it("shows the duplicate-name message from the server", async () => {
    const user = userEvent.setup();
    stubFetch({
      ...session,
      "GET /api/v1/admin/departments": () => jsonResponse({ items }),
      "POST /api/v1/admin/departments": () =>
        errorResponse(409, "duplicate_department", "Đã có phòng ban cùng tên"),
    });

    renderPage(<Departments />);
    await screen.findByText("Phòng Kỹ thuật");
    await user.type(screen.getByLabelText("Tên phòng ban mới"), "phòng kỹ thuật");
    await user.click(screen.getByRole("button", { name: "Thêm" }));
    expect(await screen.findByText("Đã có phòng ban cùng tên")).toBeInTheDocument();
  });
});
