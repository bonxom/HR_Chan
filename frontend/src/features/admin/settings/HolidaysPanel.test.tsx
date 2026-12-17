import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { errorResponse, jsonResponse, stubFetch } from "@/test/apiStub";
import { HolidaysPanel } from "./HolidaysPanel";
import { ADMIN_SESSION, renderAdmin } from "./testUtils";

const URL = "/api/v1/admin/holidays";
const thisYear = new Date().getFullYear();

describe("HolidaysPanel", () => {
  it("lists a year and adds a holiday, reporting affected interviews by time only", async () => {
    const user = userEvent.setup();
    const next = thisYear + 1;
    const { calls } = stubFetch({
      ...ADMIN_SESSION,
      [`GET ${URL}`]: ({ path }) =>
        jsonResponse({
          items: path.includes(`year=${next}`) ? [{ date: `${next}-01-01`, name: "Tết Dương lịch" }] : [],
        }),
      [`POST ${URL}`]: () =>
        jsonResponse(
          {
            date: `${next}-04-30`,
            name: "Giải phóng",
            affected_interviews: {
              count: 2,
              start_times: [`${next}-04-30T02:00:00Z`, `${next}-04-30T07:30:00Z`],
            },
          },
          201,
        ),
    });
    renderAdmin(<HolidaysPanel />);

    expect(await screen.findByText("Chưa có ngày nghỉ nào.")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Ngày nghỉ"), { target: { value: `${next}-04-30` } });
    await user.type(screen.getByLabelText("Tên ngày nghỉ"), "Giải phóng");
    await user.click(screen.getByRole("button", { name: "Thêm ngày nghỉ" }));

    await waitFor(() =>
      expect(calls.find((call) => call.method === "POST" && call.path === URL)?.body).toEqual({
        date: `${next}-04-30`,
        name: "Giải phóng",
      }),
    );
    const notice = await screen.findByRole("status");
    expect(notice).toHaveTextContent(/2 buổi phỏng vấn/);
    expect(notice).toHaveTextContent("09:00, 14:30");
    // Chuyển sang năm của ngày vừa thêm.
    expect(await screen.findByText("Tết Dương lịch")).toBeInTheDocument();
  });

  it("shows server errors and confirms before deleting", async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch({
      ...ADMIN_SESSION,
      [`GET ${URL}`]: () => jsonResponse({ items: [{ date: `${thisYear}-12-31`, name: "Nghỉ bù" }] }),
      [`POST ${URL}`]: () =>
        errorResponse(409, "duplicate_holiday", "Ngày này đã có trong danh sách ngày nghỉ."),
      [`DELETE ${URL}/${thisYear}-12-31`]: () => jsonResponse(null, 204),
    });
    renderAdmin(<HolidaysPanel />);
    const row = (await screen.findByText("Nghỉ bù")).closest("li")!;

    fireEvent.change(screen.getByLabelText("Ngày nghỉ"), { target: { value: `${thisYear}-12-31` } });
    await user.type(screen.getByLabelText("Tên ngày nghỉ"), "Trùng");
    await user.click(screen.getByRole("button", { name: "Thêm ngày nghỉ" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("đã có trong danh sách");

    await user.click(within(row).getByRole("button", { name: /xóa/i }));
    expect(calls.some((call) => call.method === "DELETE")).toBe(false);
    await user.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Xóa" }));
    await waitFor(() => expect(calls.some((call) => call.method === "DELETE")).toBe(true));
  });
});
