import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { errorResponse, jsonResponse, stubFetch } from "@/test/apiStub";
import { validationResponse } from "@/test/publicFlowStub";
import { SettingsPage } from "./SettingsPage";
import { ADMIN_SESSION, renderAdmin, settingsJson } from "./testUtils";

const SETTINGS = "/api/v1/admin/settings";
const STAMP = "2026-12-15T01:00:00.123456Z";

function routes(overrides: Parameters<typeof stubFetch>[0] = {}) {
  return {
    ...ADMIN_SESSION,
    [`GET ${SETTINGS}`]: () => jsonResponse({ items: settingsJson() }),
    "GET /api/v1/admin/holidays": () => jsonResponse({ items: [] }),
    "GET /api/v1/admin/email-templates": () => jsonResponse({ items: [] }),
    ...overrides,
  };
}

const openTab = async (user: ReturnType<typeof userEvent.setup>, name: string) =>
  user.click(await screen.findByRole("tab", { name }));
const panel = () => screen.getByRole("tabpanel");
const saveButton = () => within(panel()).getByRole("button", { name: "Lưu thay đổi" });

describe("SettingsPage", () => {
  it("has four tabs and shows value, default, range and last editor", async () => {
    const user = userEvent.setup();
    stubFetch(routes());
    renderAdmin(<SettingsPage />);

    expect(await screen.findByLabelText("Thời lượng phỏng vấn")).toHaveValue("60");
    expect(screen.getAllByRole("tab").map((tab) => tab.textContent)).toEqual([
      "Lịch làm việc",
      "Thời hạn",
      "Ngưỡng AI",
      "Mẫu email",
    ]);
    expect(screen.getByLabelText("Giờ bắt đầu")).toHaveValue("08:00");

    await openTab(user, "Thời hạn");
    expect(within(panel()).getByLabelText("Hiệu lực mã OTP")).toHaveValue("10");
    const otp = screen.getByTestId("setting-otp_ttl_minutes");
    expect(otp).toHaveTextContent("Cho phép 1–15 phút");
    expect(otp).toHaveTextContent("Mặc định 5 phút");
    expect(otp).toHaveTextContent(/Quản trị Một.*08:00.*15\/12\/2026/);
    expect(screen.queryByText("MOCK")).not.toBeInTheDocument();
  });

  it("sends only changed values with the timestamp that was read", async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch(
      routes({
        [`PATCH ${SETTINGS}`]: () =>
          jsonResponse({
            items: settingsJson().map((item) =>
              item.key === "hr_review_days" ? { ...item, value: 3, updated_at: "2026-12-15T02:00:00Z" } : item,
            ),
          }),
      }),
    );
    renderAdmin(<SettingsPage />);
    await openTab(user, "Thời hạn");
    expect(saveButton()).toBeDisabled();

    const review = within(panel()).getByLabelText("Hạn HR xét duyệt");
    await user.clear(review);
    await user.type(review, "3");
    await user.click(saveButton());

    const patch = () => calls.find((call) => call.method === "PATCH");
    await waitFor(() =>
      expect(patch()?.body).toEqual({
        changes: [{ key: "hr_review_days", value: 3, expected_updated_at: STAMP }],
      }),
    );
    await waitFor(() => expect(saveButton()).toBeDisabled());
    expect(within(panel()).getByLabelText("Hạn HR xét duyệt")).toHaveValue("3");
  });

  it("checks the range from the API before sending and restores the default", async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch(routes());
    renderAdmin(<SettingsPage />);
    await openTab(user, "Thời hạn");

    const otp = within(panel()).getByLabelText("Hiệu lực mã OTP");
    for (const [typed, message] of [
      ["16", /từ 1 đến 15/],
      ["2.5", /số nguyên/],
    ] as const) {
      await user.clear(otp);
      await user.type(otp, typed);
      await user.click(saveButton());
      expect(otp).toHaveAccessibleDescription(message);
    }
    expect(calls.some((call) => call.method === "PATCH")).toBe(false);

    const row = screen.getByTestId("setting-otp_ttl_minutes");
    await user.click(within(row).getByRole("button", { name: /mặc định/i }));
    expect(otp).toHaveValue("5");
    expect(otp).not.toHaveAttribute("aria-invalid", "true");
  });

  it("accepts two decimals only for the score threshold", async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch(
      routes({ [`PATCH ${SETTINGS}`]: () => jsonResponse({ items: settingsJson() }) }),
    );
    renderAdmin(<SettingsPage />);
    await openTab(user, "Ngưỡng AI");
    const threshold = within(panel()).getByLabelText("Ngưỡng mời phỏng vấn mặc định");
    await user.clear(threshold);
    await user.type(threshold, "72,25");
    await user.click(saveButton());
    await waitFor(() =>
      expect(calls.find((call) => call.method === "PATCH")?.body).toEqual({
        changes: [{ key: "auto_invite_threshold", value: 72.25, expected_updated_at: STAMP }],
      }),
    );
  });

  it("puts a server error under the field it names", async () => {
    const user = userEvent.setup();
    stubFetch(
      routes({
        [`PATCH ${SETTINGS}`]: () =>
          validationResponse("working_hours", "Giờ làm việc phải đủ cho một buổi phỏng vấn 60 phút."),
      }),
    );
    renderAdmin(<SettingsPage />);
    const end = await screen.findByLabelText("Giờ kết thúc");
    await user.clear(end);
    await user.type(end, "08:30");
    await user.click(saveButton());
    expect(await screen.findByText(/đủ cho một buổi phỏng vấn/)).toBeInTheDocument();
    expect(end).toHaveAttribute("aria-invalid", "true");
  });

  it("reports a conflict and reloads the current values", async () => {
    const user = userEvent.setup();
    let reads = 0;
    stubFetch(
      routes({
        [`GET ${SETTINGS}`]: () => {
          reads += 1;
          const items = settingsJson();
          if (reads > 1) Object.assign(items[5], { value: 7, updated_at: "2026-12-15T03:00:00Z" });
          return jsonResponse({ items });
        },
        [`PATCH ${SETTINGS}`]: () =>
          errorResponse(409, "stale_settings", "Cấu hình vừa được người khác thay đổi."),
      }),
    );
    renderAdmin(<SettingsPage />);
    await openTab(user, "Thời hạn");
    const review = within(panel()).getByLabelText("Hạn HR xét duyệt");
    await user.clear(review);
    await user.type(review, "3");
    await user.click(saveButton());

    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("người khác thay đổi");
    await user.click(within(alert).getByRole("button", { name: "Tải lại" }));
    await waitFor(() =>
      expect(within(panel()).getByLabelText("Hạn HR xét duyệt")).toHaveValue("7"),
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});
