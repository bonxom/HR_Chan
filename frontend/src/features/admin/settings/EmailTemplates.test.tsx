import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { errorResponse, jsonResponse, stubFetch } from "@/test/apiStub";
import { validationResponse } from "@/test/publicFlowStub";
import { EmailTemplates } from "./EmailTemplates";
import { ADMIN_SESSION, renderAdmin } from "./testUtils";

const URL = "/api/v1/admin/email-templates";
const STAMP = "2026-12-15T01:00:00Z";

const otp = (overrides: Record<string, unknown> = {}) => ({
  code: "OTP_APPLY",
  subject: "Mã xác thực",
  body: "Mã: {otp_code}",
  variables: ["full_name", "otp_code"],
  secret_variables: ["otp_code"],
  is_default: false,
  updated_at: STAMP,
  updated_by: "Quản trị Một",
  ...overrides,
});
const reject = otp({
  code: "REJECT_THANK_YOU",
  subject: "Cảm ơn bạn",
  body: "Chào {full_name}",
  variables: ["full_name"],
  secret_variables: [],
  is_default: true,
  updated_by: null,
});

const routes = (overrides: Parameters<typeof stubFetch>[0] = {}) => ({
  ...ADMIN_SESSION,
  [`GET ${URL}`]: () => jsonResponse({ items: [otp(), reject] }),
  ...overrides,
});

async function open(name = "Mã xác thực nộp hồ sơ") {
  fireEvent.click(await screen.findByRole("button", { name: new RegExp(name) }));
  return screen.getByLabelText("Nội dung") as HTMLTextAreaElement;
}

describe("EmailTemplates", () => {
  it("shows usable variables and saves the edited content", async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch(
      routes({
        [`PATCH ${URL}/OTP_APPLY`]: ({ body }) =>
          jsonResponse(otp({ ...(body as object), updated_at: "2026-12-15T02:00:00Z" })),
      }),
    );
    renderAdmin(<EmailTemplates />);
    const body = await open();
    expect(screen.getByText("{otp_code}")).toBeInTheDocument();
    expect(screen.getByText(/không đặt ở tiêu đề/i)).toBeInTheDocument();
    const save = screen.getByRole("button", { name: "Lưu mẫu" });
    expect(save).toBeDisabled();

    fireEvent.change(body, { target: { value: "Mã mới: {otp_code}" } });
    await user.click(save);
    await waitFor(() =>
      expect(calls.find((call) => call.method === "PATCH")?.body).toEqual({
        subject: "Mã xác thực",
        body: "Mã mới: {otp_code}",
        expected_updated_at: STAMP,
      }),
    );
    await waitFor(() => expect(screen.getByRole("button", { name: "Lưu mẫu" })).toBeDisabled());
    expect(screen.getByLabelText("Nội dung")).toHaveValue("Mã mới: {otp_code}");
  });

  it("shows the server message under the invalid field and keeps the draft", async () => {
    const user = userEvent.setup();
    stubFetch(
      routes({
        [`PATCH ${URL}/OTP_APPLY`]: () =>
          validationResponse("body", "Thiếu biến bắt buộc: {otp_code}."),
      }),
    );
    renderAdmin(<EmailTemplates />);
    const body = await open();
    fireEvent.change(body, { target: { value: "Không có mã" } });
    await user.click(screen.getByRole("button", { name: "Lưu mẫu" }));
    await waitFor(() => expect(body).toHaveAccessibleDescription(/Thiếu biến bắt buộc/));
    expect(body).toHaveValue("Không có mã");
  });

  it("previews the draft in a sandboxed frame without saving", async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch(
      routes({
        [`POST ${URL}/OTP_APPLY/preview`]: () =>
          jsonResponse({
            subject: "Mã xác thực (mẫu)",
            text_body: "Mã: 123456",
            html_body: "<html><body>Mã: 123456</body></html>",
          }),
      }),
    );
    renderAdmin(<EmailTemplates />);
    fireEvent.change(await open(), { target: { value: "Nháp {otp_code}" } });
    await user.click(screen.getByRole("button", { name: "Xem trước" }));

    const frame = await screen.findByTitle("Xem trước nội dung email");
    expect(frame).toHaveAttribute("sandbox", "");
    expect(frame).toHaveAttribute("srcdoc", expect.stringContaining("123456"));
    expect(screen.getByText("Mã xác thực (mẫu)")).toBeInTheDocument();
    expect(calls.find((call) => call.path.endsWith("/preview"))?.body).toEqual({
      subject: "Mã xác thực",
      body: "Nháp {otp_code}",
    });
    expect(calls.some((call) => call.method === "PATCH")).toBe(false);
  });

  it("reports a failed test mail and still allows saving", async () => {
    const user = userEvent.setup();
    stubFetch(
      routes({
        [`POST ${URL}/OTP_APPLY/test`]: () =>
          errorResponse(503, "email_unavailable", "Không gửi được thư thử lúc này."),
      }),
    );
    renderAdmin(<EmailTemplates />);
    fireEvent.change(await open(), { target: { value: "Nháp {otp_code}" } });
    await user.click(screen.getByRole("button", { name: "Gửi thử cho tôi" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Không gửi được thư thử");
    expect(screen.getByRole("button", { name: "Lưu mẫu" })).toBeEnabled();
  });

  it("restores the default only after confirmation; default templates offer no reset", async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch(
      routes({
        [`POST ${URL}/OTP_APPLY/reset`]: () =>
          jsonResponse(otp({ body: "Gốc {otp_code}", is_default: true, updated_at: "2026-12-15T02:00:00Z" })),
      }),
    );
    renderAdmin(<EmailTemplates />);
    await open();
    await user.click(screen.getByRole("button", { name: "Khôi phục mặc định" }));
    expect(calls.some((call) => call.path.endsWith("/reset"))).toBe(false);
    await user.click(
      within(screen.getByRole("alertdialog")).getByRole("button", { name: "Khôi phục" }),
    );
    await waitFor(() => expect(screen.getByLabelText("Nội dung")).toHaveValue("Gốc {otp_code}"));
    expect(calls.find((call) => call.path.endsWith("/reset"))?.body).toEqual({
      expected_updated_at: STAMP,
    });
    expect(screen.getByRole("button", { name: "Khôi phục mặc định" })).toBeDisabled();
  });

  it("asks before dropping an unsaved draft and offers a reload on conflict", async () => {
    const user = userEvent.setup();
    let reads = 0;
    stubFetch(
      routes({
        [`GET ${URL}`]: () => {
          reads += 1;
          return jsonResponse({
            items: [
              reads > 1 ? otp({ body: "Người khác {otp_code}", updated_at: "2026-12-15T03:00:00Z" }) : otp(),
              reject,
            ],
          });
        },
        [`PATCH ${URL}/OTP_APPLY`]: () =>
          errorResponse(409, "stale_template", "Mẫu email vừa được người khác thay đổi."),
      }),
    );
    renderAdmin(<EmailTemplates />);
    fireEvent.change(await open(), { target: { value: "Nháp {otp_code}" } });
    await user.click(screen.getByRole("button", { name: /Cảm ơn và từ chối/ }));
    await user.click(
      within(screen.getByRole("alertdialog")).getByRole("button", { name: "Ở lại" }),
    );
    expect(screen.getByLabelText("Nội dung")).toHaveValue("Nháp {otp_code}");

    await user.click(screen.getByRole("button", { name: "Lưu mẫu" }));
    const alert = await screen.findByRole("alert");
    await user.click(within(alert).getByRole("button", { name: "Tải lại" }));
    await waitFor(() =>
      expect(screen.getByLabelText("Nội dung")).toHaveValue("Người khác {otp_code}"),
    );
  });
});
