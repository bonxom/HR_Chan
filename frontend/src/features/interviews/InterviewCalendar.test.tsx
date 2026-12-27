// Ba màn phỏng vấn trên API giả: lịch của interviewer (chuẩn bị, tham dự), trang chấm điểm
// (phiếu chấm không CV/Meet) và trang HR (lọc nhóm, hai thao tác tách biệt).
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, describe, expect, it, vi } from "vitest";
import { AuthProvider } from "@/features/auth/AuthProvider";
import { CSRF_ROUTE, errorResponse, jsonResponse, stubFetch, type RecordedRequest, type RouteHandler } from "@/test/apiStub";
import { accountJson, interviewDetailJson, interviewSummaryJson } from "@/test/fixtures";
import { ToastContainer } from "@/shared/components/ui/Toast";
import { InterviewCalendar } from "./InterviewCalendar";
import { InterviewerDashboard } from "./InterviewerDashboard";
import { InterviewerEvaluations } from "./InterviewerEvaluations";

function LocationProbe() {
  const location = useLocation();
  return <output data-testid="location">{location.pathname + location.search}</output>;
}

function renderScreen(ui: React.ReactNode, path = "/") {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  return render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <MemoryRouter initialEntries={[path]}>
          {ui}
          <LocationProbe />
          <ToastContainer />
        </MemoryRouter>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

const page = (items: unknown[]) => jsonResponse({ items, total: items.length, page: 1, page_size: 20 });
const NAME = "Trần Thị Ứng Viên";
const graded = (outcome: "PASS" | "NO_SHOW") =>
  interviewDetailJson({
    status: "COMPLETED",
    can_enter_result: false,
    application_status: outcome === "PASS" ? "INTERVIEW_PASSED" : "INTERVIEW_FAILED",
    result: {
      outcome,
      comment: "Tốt",
      evaluation: outcome === "PASS" ? { "11": 4, "12": 5 } : null,
      entered_by: "x",
      entered_at: "2026-12-02T03:00:00Z",
    },
  });

function routes(extra: Record<string, RouteHandler> = {}): Record<string, RouteHandler> {
  return {
    ...CSRF_ROUTE,
    "POST /api/v1/auth/refresh": () =>
      jsonResponse({ access_token: "tok", token_type: "bearer", expires_in: 300, account: accountJson() }),
    "GET /api/v1/auth/me": () => jsonResponse(accountJson()),
    "GET /api/v1/interviews": () => page([interviewSummaryJson()]),
    "GET /api/v1/interviews/mine": () => page([interviewSummaryJson()]),
    "GET /api/v1/interviews/7": () => jsonResponse(interviewDetailJson()),
    ...extra,
  };
}

const params = (call: RecordedRequest) => new URL(call.path, "http://x").searchParams;
const pathOf = (call: RecordedRequest) => call.path.split("?")[0];
const listCalls = (calls: RecordedRequest[], path: string) => calls.filter((call) => pathOf(call) === path);
const resultPosts = (calls: RecordedRequest[]) =>
  calls.filter((call) => call.method === "POST" && pathOf(call) === "/api/v1/interviews/7/result");

async function openGrading() {
  await userEvent.click(await screen.findByRole("button", { name: `Chấm điểm ${NAME}` }));
  return screen.findByRole("dialog");
}

/** Month and day schedule of the interviewer for the calendar picker (December 2026). */
function scheduleRoutes(): Record<string, RouteHandler> {
  const days = Array.from({ length: 31 }, (_, index) => {
    const day = index + 1;
    const weekday = new Date(Date.UTC(2026, 11, day)).getUTCDay();
    const working = weekday !== 0 && weekday !== 6;
    return {
      date: `2026-12-${String(day).padStart(2, "0")}`,
      working,
      selectable: working && day >= 3,
      events: day === 4 ? 1 : 0,
    };
  });
  return {
    "GET /api/v1/interviews/schedule/month": () => jsonResponse({ month: "2026-12", earliest_date: "2026-12-03", days }),
    "GET /api/v1/interviews/schedule/day": (request) => {
      const date = params(request).get("date")!;
      const meta = days.find((day) => day.date === date)!;
      return jsonResponse({
        date,
        working: meta.working,
        selectable: meta.selectable,
        events:
          date === "2026-12-04"
            ? [
                {
                  start_at: "2026-12-04T09:00:00+07:00",
                  end_at: "2026-12-04T10:00:00+07:00",
                  kind: "interview",
                  title: "Phỏng vấn Lê Văn B – Backend",
                  status: "CONFIRMED",
                },
              ]
            : [],
        slots: meta.selectable
          ? [
              { start_at: `${date}T08:00:00+07:00`, end_at: `${date}T09:00:00+07:00` },
              { start_at: `${date}T08:30:00+07:00`, end_at: `${date}T09:30:00+07:00` },
            ]
          : [],
      });
    },
  };
}

afterEach(() => vi.restoreAllMocks());

describe("Lịch phỏng vấn của tôi (interviewer)", () => {
  it("chỉ lấy buổi sắp tới của mình, nhóm theo ngày, có Meet và Xem hồ sơ chỉ đọc", async () => {
    const { calls } = stubFetch(routes());
    renderScreen(<InterviewerDashboard />);

    expect(await screen.findByText(NAME)).toBeInTheDocument();
    const [list] = listCalls(calls, "/api/v1/interviews/mine");
    expect(params(list).get("view")).toBe("upcoming");
    expect(listCalls(calls, "/api/v1/interviews")).toHaveLength(0);
    // 01:00 UTC là 08:00 ngày 02/12 giờ công ty.
    expect(screen.getByRole("heading", { name: /02\/12\/2026/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Vào phòng Meet/ })).toHaveAttribute("href", "https://meet.example/abc");

    await userEvent.click(screen.getByRole("button", { name: `Xem hồ sơ ${NAME}` }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("ung.vien@example.com")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Tải CV" })).toBeInTheDocument();
    expect(within(dialog).getByText("AI: 50/100")).toBeInTheDocument();
    expect(within(dialog).queryByRole("radio")).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Lưu kết quả" })).not.toBeInTheDocument();
  });

  it("buổi đã tới giờ có link Chấm điểm sang đúng buổi; buổi chưa tới giờ thì không", async () => {
    stubFetch(
      routes({
        "GET /api/v1/interviews/mine": () =>
          page([interviewSummaryJson(), interviewSummaryJson({ id: 8, candidate_name: "Khác", can_enter_result: false })]),
      }),
    );
    renderScreen(<InterviewerDashboard />);

    expect(await screen.findByRole("link", { name: `Chấm điểm ${NAME}` })).toHaveAttribute(
      "href",
      "/app/interviewer/evaluations?interview=7",
    );
    expect(screen.queryByRole("link", { name: "Chấm điểm Khác" })).not.toBeInTheDocument();
  });
});

describe("Chấm điểm phỏng vấn (interviewer)", () => {
  it("tab Chờ chấm và Đã chấm lọc phía server", async () => {
    const { calls } = stubFetch(routes());
    renderScreen(<InterviewerEvaluations />);

    await screen.findByText(NAME);
    expect(params(listCalls(calls, "/api/v1/interviews/mine").at(-1)!).get("view")).toBe("to_grade");
    await userEvent.click(screen.getByRole("tab", { name: "Đã chấm" }));
    await waitFor(() =>
      expect(params(listCalls(calls, "/api/v1/interviews/mine").at(-1)!).get("view")).toBe("graded"),
    );
  });

  it("phiếu chấm không có CV và Meet; có mô tả và điểm AI tham khảo; bắt buộc chấm đủ; lưu đúng body rồi khóa", async () => {
    const confirm = vi.spyOn(window, "confirm");
    let saved = false;
    const { calls } = stubFetch(
      routes({
        "GET /api/v1/interviews/7": () => jsonResponse(saved ? graded("PASS") : interviewDetailJson()),
        "POST /api/v1/interviews/7/result": () => {
          saved = true;
          return jsonResponse({ interview_id: 7, application_status: "INTERVIEW_PASSED", application_version: 3, result: null });
        },
      }),
    );
    renderScreen(<InterviewerEvaluations />);
    const dialog = await openGrading();

    expect(await within(dialog).findByText("Kinh nghiệm Python")).toBeInTheDocument();
    expect(within(dialog).getByText("AI tham khảo: 50/100")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Tải CV" })).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("link", { name: /Meet/ })).not.toBeInTheDocument();
    expect(within(dialog).queryByText("ung.vien@example.com")).not.toBeInTheDocument();
    // Không tự điền điểm từ AI.
    expect(within(dialog).getByRole("combobox", { name: "Điểm Python" })).toHaveValue("");

    await userEvent.click(within(dialog).getByRole("radio", { name: "Đạt" }));
    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: "Điểm Python" }), "4");
    await userEvent.click(within(dialog).getByRole("button", { name: "Lưu kết quả" }));
    expect(await within(dialog).findByText("Vui lòng chấm đủ các tiêu chí.")).toBeInTheDocument();
    expect(resultPosts(calls)).toHaveLength(0);

    await userEvent.selectOptions(within(dialog).getByRole("combobox", { name: "Điểm SQL" }), "5");
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Nhận xét" }), "Tốt");
    await userEvent.click(within(dialog).getByRole("button", { name: "Lưu kết quả" }));
    const confirmBox = await screen.findByRole("alertdialog", { name: "Lưu kết quả phỏng vấn?" });
    expect(within(confirmBox).getByText("Kết quả đã lưu không sửa được.")).toBeInTheDocument();
    await userEvent.click(within(confirmBox).getByRole("button", { name: "Lưu kết quả" }));

    expect(await screen.findByText("Đã lưu kết quả phỏng vấn.")).toBeInTheDocument();
    expect(confirm).not.toHaveBeenCalled();
    expect(resultPosts(calls)[0].body).toEqual({ outcome: "PASS", comment: "Tốt", evaluation: { "11": 4, "12": 5 } });
    expect(await within(dialog).findByText("Kết quả: Đạt")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Lưu kết quả" })).not.toBeInTheDocument();
  });

  it("?interview= mở thẳng phiếu chấm của buổi đó", async () => {
    stubFetch(routes());
    renderScreen(<InterviewerEvaluations />, "/app/interviewer/evaluations?interview=7");

    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByRole("button", { name: "Lưu kết quả" })).toBeInTheDocument();
  });

  it("đóng phiếu chấm thì bỏ ?interview= khỏi địa chỉ", async () => {
    stubFetch(routes());
    renderScreen(<InterviewerEvaluations />, "/app/interviewer/evaluations?interview=7");
    const dialog = await screen.findByRole("dialog");

    await userEvent.click(within(dialog).getByRole("button", { name: "Đóng" }));

    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect(screen.getByTestId("location")).toHaveTextContent(/^\/app\/interviewer\/evaluations$/);
  });

  it("đổi tab về trang 1; lưu xong tải lại danh sách; trang hiện tại hết buổi thì lùi về trang cuối còn dữ liệu", async () => {
    let saved = false;
    const other = interviewSummaryJson({ id: 5, candidate_name: "Người trang 1" });
    const { calls } = stubFetch(
      routes({
        "GET /api/v1/interviews/mine": (request) => {
          const pageNo = Number(params(request).get("page"));
          const total = saved ? 20 : 21;
          const items = pageNo === 1 ? [other] : saved ? [] : [interviewSummaryJson()];
          return jsonResponse({ items, total, page: pageNo, page_size: 20 });
        },
        "POST /api/v1/interviews/7/result": () => {
          saved = true;
          return jsonResponse({ interview_id: 7, application_status: "INTERVIEW_FAILED", application_version: 3, result: null });
        },
      }),
    );
    renderScreen(<InterviewerEvaluations />);
    await screen.findByText("Người trang 1");

    await userEvent.click(screen.getByRole("button", { name: "Trang sau" }));
    await userEvent.click(screen.getByRole("tab", { name: "Đã chấm" }));
    await waitFor(() => expect(params(listCalls(calls, "/api/v1/interviews/mine").at(-1)!).get("page")).toBe("1"));
    await userEvent.click(screen.getByRole("tab", { name: "Chờ chấm" }));
    await screen.findByText("Người trang 1");
    await userEvent.click(screen.getByRole("button", { name: "Trang sau" }));

    const dialog = await openGrading();
    const listsBefore = listCalls(calls, "/api/v1/interviews/mine").length;
    await userEvent.click(await within(dialog).findByRole("radio", { name: "Vắng mặt" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Lưu kết quả" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Lưu kết quả" }));
    await screen.findByText("Đã lưu kết quả phỏng vấn.");
    await waitFor(() => expect(listCalls(calls, "/api/v1/interviews/mine").length).toBeGreaterThan(listsBefore));
    await userEvent.click(within(dialog).getByRole("button", { name: "Đóng" }));

    expect(await screen.findByText("Người trang 1")).toBeInTheDocument();
    expect(screen.getByText("Trang 1 / 1")).toBeInTheDocument();
  });

  it("xem lại kết quả hiện điểm từng tiêu chí; vắng mặt ghi Không áp dụng", async () => {
    let detail = graded("PASS");
    stubFetch(routes({ "GET /api/v1/interviews/7": () => jsonResponse(detail) }));
    const view = renderScreen(<InterviewerEvaluations />, "/app/interviewer/evaluations?interview=7");

    let dialog = await screen.findByRole("dialog");
    const python = (await within(dialog).findByText("Python")).closest("li") as HTMLElement;
    expect(within(python).getByText("4/5")).toBeInTheDocument();
    expect(within(dialog).queryByRole("radio")).not.toBeInTheDocument();
    view.unmount();

    detail = graded("NO_SHOW");
    renderScreen(<InterviewerEvaluations />, "/app/interviewer/evaluations?interview=7");
    dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("Kết quả: Vắng mặt")).toBeInTheDocument();
    expect(within(dialog).getAllByText("Không áp dụng").length).toBe(2);
  });

  it("vắng mặt ẩn phần chấm điểm; Hủy hộp xác nhận thì không gửi", async () => {
    const confirm = vi.spyOn(window, "confirm");
    const { calls } = stubFetch(routes());
    renderScreen(<InterviewerEvaluations />);
    const dialog = await openGrading();

    await userEvent.click(await within(dialog).findByRole("radio", { name: "Vắng mặt" }));
    expect(within(dialog).queryByRole("combobox", { name: "Điểm Python" })).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Lưu kết quả" }));
    const box = await screen.findByRole("alertdialog", { name: "Lưu kết quả phỏng vấn?" });
    await userEvent.click(within(box).getByRole("button", { name: "Hủy" }));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(resultPosts(calls)).toHaveLength(0);
    expect(confirm).not.toHaveBeenCalled();
  });

  it("lưu xong mà chi tiết tải lại chậm thì form vẫn bị khóa, không gửi lần hai", async () => {
    let saved = false;
    const { calls } = stubFetch(
      routes({
        "GET /api/v1/interviews/7": () => (saved ? new Promise<Response>(() => {}) : jsonResponse(interviewDetailJson())),
        "POST /api/v1/interviews/7/result": () => {
          saved = true;
          return jsonResponse({ interview_id: 7, application_status: "INTERVIEW_FAILED", application_version: 3, result: null });
        },
      }),
    );
    renderScreen(<InterviewerEvaluations />);
    const dialog = await openGrading();
    await userEvent.click(await within(dialog).findByRole("radio", { name: "Vắng mặt" }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Lưu kết quả" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Lưu kết quả" }));
    expect(await screen.findByText("Đã lưu kết quả phỏng vấn.")).toBeInTheDocument();

    const button = within(dialog).getByRole("button", { name: /Lưu kết quả|Đã lưu/ });
    expect(button).toBeDisabled();
    expect(within(dialog).getByRole("radio", { name: "Đạt" })).toBeDisabled();
    expect(within(dialog).getByRole("textbox", { name: "Nhận xét" })).toBeDisabled();
    await userEvent.click(button);
    expect(resultPosts(calls)).toHaveLength(1);
  });

  it("409 hiện thông điệp backend và tải lại chi tiết", async () => {
    const { calls } = stubFetch(
      routes({
        "POST /api/v1/interviews/7/result": () => errorResponse(409, "result_exists", "Kết quả đã lưu, không sửa được"),
      }),
    );
    renderScreen(<InterviewerEvaluations />);
    const dialog = await openGrading();
    await userEvent.click(await within(dialog).findByRole("radio", { name: "Vắng mặt" }));
    const before = listCalls(calls, "/api/v1/interviews/7").length;

    await userEvent.click(within(dialog).getByRole("button", { name: "Lưu kết quả" }));
    await userEvent.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Lưu kết quả" }));

    expect(await within(dialog).findByText("Kết quả đã lưu, không sửa được")).toBeInTheDocument();
    await waitFor(() => expect(listCalls(calls, "/api/v1/interviews/7").length).toBeGreaterThan(before));
    expect(resultPosts(calls)).toHaveLength(1);
  });
});

describe("Lịch phỏng vấn (HR)", () => {
  it("gọi /interviews, lọc ngày, trạng thái và nhóm; hai thao tác tách biệt theo trạng thái buổi", async () => {
    const { calls } = stubFetch(
      routes({
        "GET /api/v1/interviews": () =>
          page([
            interviewSummaryJson({ can_enter_result: false }),
            interviewSummaryJson({
              id: 8,
              candidate_name: "Người đã chấm",
              status: "COMPLETED",
              can_enter_result: false,
              result: { outcome: "NO_SHOW", comment: null, evaluation: null, entered_by: "x", entered_at: "2026-12-02T03:00:00Z" },
            }),
            interviewSummaryJson({
              id: 9,
              candidate_name: "Chưa tới giờ",
              start_at: "2099-12-02T01:00:00Z",
              can_enter_result: false,
            }),
          ]),
      }),
    );
    renderScreen(<InterviewCalendar />);

    const row = (await screen.findByText(NAME)).closest("tr") as HTMLElement;
    expect(within(row).getByText("08:00 02/12/2026")).toBeInTheDocument();
    expect(within(row).getByText("Dev Interviewer")).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: `Xem hồ sơ ${NAME}` })).toBeInTheDocument();
    // HR chỉ theo dõi buổi chờ chấm, không chấm thay người phỏng vấn.
    expect(within(row).getByText("Chờ chấm")).toBeInTheDocument();
    expect(within(row).queryByRole("button", { name: /Chấm điểm/ })).not.toBeInTheDocument();
    const done = screen.getByText("Người đã chấm").closest("tr") as HTMLElement;
    expect(within(done).getByText("Vắng mặt")).toBeInTheDocument();
    expect(within(done).getByRole("button", { name: "Xem kết quả Người đã chấm" })).toBeInTheDocument();
    const early = screen.getByText("Chưa tới giờ").closest("tr") as HTMLElement;
    expect(within(early).queryByText("Chờ chấm")).not.toBeInTheDocument();
    expect(within(early).queryByRole("button", { name: /Chấm điểm|Xem kết quả/ })).not.toBeInTheDocument();
    expect(screen.queryByTestId("mock-data-banner")).not.toBeInTheDocument();

    await userEvent.type(screen.getByLabelText("Từ ngày"), "2026-12-01");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Trạng thái buổi" }), "COMPLETED");
    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Nhóm" }), "to_grade");
    await waitFor(() => {
      const last = params(listCalls(calls, "/api/v1/interviews").at(-1)!);
      expect(last.get("date_from")).toBe("2026-12-01");
      expect(last.get("status")).toBe("COMPLETED");
      expect(last.get("view")).toBe("to_grade");
    });
    expect(listCalls(calls, "/api/v1/interviews/mine")).toHaveLength(0);
  });

  it("Xem hồ sơ có Meet và CV; tải CV qua /interviews/{id}/cv", async () => {
    vi.stubGlobal("URL", Object.assign(URL, { createObjectURL: vi.fn(() => "blob:x"), revokeObjectURL: vi.fn() }));
    const downloads: string[] = [];
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      downloads.push(this.download);
    });
    stubFetch(
      routes({
        "GET /api/v1/interviews/7/cv": () => new Response("pdf", { status: 200, headers: { "Content-Type": "application/pdf" } }),
      }),
    );
    renderScreen(<InterviewCalendar />);
    await userEvent.click(await screen.findByRole("button", { name: `Xem hồ sơ ${NAME}` }));
    const dialog = await screen.findByRole("dialog");

    await within(dialog).findByText("ung.vien@example.com");
    expect(within(dialog).getByRole("link", { name: /Vào phòng Meet/ })).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Lưu kết quả" })).not.toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Tải CV" }));
    await waitFor(() => expect(downloads).toEqual(["CV-hoso-2.pdf"]));
  });
});

describe("Xếp lại và hủy lịch (HR)", () => {
  const manageable = (overrides = {}) =>
    interviewSummaryJson({
      status: "RESCHEDULE_REQUESTED",
      application_status: "INTERVIEW_INVITED",
      can_enter_result: false,
      can_manage: true,
      reschedule_note: "Xin chuyển sang buổi chiều",
      application_version: 3,
      ...overrides,
    });
  const posts = (calls: RecordedRequest[], action: string) =>
    calls.filter((call) => call.method === "POST" && pathOf(call) === `/api/v1/interviews/7/${action}`);

  it("chỉ buổi quản lý được mới có hai nút; hiện ghi chú xin đổi lịch", async () => {
    stubFetch(
      routes({
        "GET /api/v1/interviews": () =>
          page([manageable(), interviewSummaryJson({ id: 8, candidate_name: "Không quản lý" })]),
      }),
    );
    renderScreen(<InterviewCalendar />);

    const row = (await screen.findByText(NAME)).closest("tr") as HTMLElement;
    expect(within(row).getByText(/Xin chuyển sang buổi chiều/)).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: `Xếp lại lịch ${NAME}` })).toBeInTheDocument();
    expect(within(row).getByRole("button", { name: `Hủy lịch ${NAME}` })).toBeInTheDocument();
    const other = screen.getByText("Không quản lý").closest("tr") as HTMLElement;
    expect(within(other).queryByRole("button", { name: /Xếp lại lịch|Hủy lịch/ })).not.toBeInTheDocument();
  });

  it("xếp lại: chọn ngày trên lịch tháng, chọn giờ trống, gửi đúng body rồi tải lại danh sách", async () => {
    const { calls } = stubFetch(
      routes({
        "GET /api/v1/interviews": () => page([manageable()]),
        ...scheduleRoutes(),
        "POST /api/v1/interviews/7/reschedule": () =>
          jsonResponse({ interview_id: 7, interview_status: "SCHEDULED", application_status: "INTERVIEW_INVITED", application_version: 4 }),
      }),
    );
    renderScreen(<InterviewCalendar />);
    await userEvent.click(await screen.findByRole("button", { name: `Xếp lại lịch ${NAME}` }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Xin chuyển sang buổi chiều/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Xác nhận xếp lại" })).toBeDisabled();

    await userEvent.click(await within(dialog).findByRole("button", { name: "03/12/2026" }));
    const dayCall = await waitFor(() => listCalls(calls, "/api/v1/interviews/schedule/day").at(-1)!);
    expect(params(dayCall).get("interviewer_id")).toBe("iv-1");
    expect(params(dayCall).get("date")).toBe("2026-12-03");
    await userEvent.click(await within(dialog).findByRole("radio", { name: /08:30/ }));
    const listsBefore = listCalls(calls, "/api/v1/interviews").length;
    await userEvent.click(within(dialog).getByRole("button", { name: "Xác nhận xếp lại" }));

    expect(await screen.findByText("Đã xếp lại lịch phỏng vấn.")).toBeInTheDocument();
    expect(posts(calls, "reschedule")[0].body).toEqual({ start_at: "2026-12-03T08:30:00+07:00", version: 3 });
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(listCalls(calls, "/api/v1/interviews").length).toBeGreaterThan(listsBefore));
  });

  it("lịch tháng: ngày bận có chấm đỏ, bấm vào xem lịch cụ thể; ngày không đặt được thì không có giờ", async () => {
    const { calls } = stubFetch(routes({ "GET /api/v1/interviews": () => page([manageable()]), ...scheduleRoutes() }));
    renderScreen(<InterviewCalendar />);
    await userEvent.click(await screen.findByRole("button", { name: `Xếp lại lịch ${NAME}` }));
    const dialog = await screen.findByRole("dialog");

    expect(await within(dialog).findByText("Tháng 12/2026")).toBeInTheDocument();
    const monthCall = listCalls(calls, "/api/v1/interviews/schedule/month").at(-1)!;
    expect(params(monthCall).get("interviewer_id")).toBe("iv-1");
    const busy = within(dialog).getByRole("button", { name: "04/12/2026, 1 lịch" });
    expect(within(busy).getByTestId("busy-dot")).toBeInTheDocument();
    expect(within(within(dialog).getByRole("button", { name: "03/12/2026" })).queryByTestId("busy-dot")).toBeNull();

    await userEvent.click(busy);
    expect(await within(dialog).findByText(/Phỏng vấn Lê Văn B – Backend/)).toBeInTheDocument();
    expect(within(dialog).getByText(/09:00–10:00/)).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole("button", { name: /^05\/12\/2026/ }));
    expect(await within(dialog).findByText(/không đặt lịch được/)).toBeInTheDocument();
    expect(within(dialog).queryAllByRole("radio")).toHaveLength(0);
  });

  it("xếp lại trùng khung giờ thì báo lỗi và tải lại lịch của ngày", async () => {
    const { calls } = stubFetch(
      routes({
        "GET /api/v1/interviews": () => page([manageable()]),
        ...scheduleRoutes(),
        "POST /api/v1/interviews/7/reschedule": () => errorResponse(409, "slot_conflict", "Khung giờ vừa có người đặt"),
      }),
    );
    renderScreen(<InterviewCalendar />);
    await userEvent.click(await screen.findByRole("button", { name: `Xếp lại lịch ${NAME}` }));
    const dialog = await screen.findByRole("dialog");
    await userEvent.click(await within(dialog).findByRole("button", { name: "03/12/2026" }));
    await userEvent.click(await within(dialog).findByRole("radio", { name: /08:00/ }));
    const dayCalls = listCalls(calls, "/api/v1/interviews/schedule/day").length;
    await userEvent.click(within(dialog).getByRole("button", { name: "Xác nhận xếp lại" }));

    expect(await within(dialog).findByText("Khung giờ vừa có người đặt")).toBeInTheDocument();
    await waitFor(() => expect(listCalls(calls, "/api/v1/interviews/schedule/day").length).toBeGreaterThan(dayCalls));
  });

  it("hủy lịch bắt buộc nhập lý do; gửi lý do và version; 409 đóng cửa sổ, báo lỗi và tải lại", async () => {
    let conflict = false;
    const { calls } = stubFetch(
      routes({
        "GET /api/v1/interviews": () => page([manageable({ status: "CONFIRMED", application_status: "INTERVIEW_CONFIRMED" })]),
        "POST /api/v1/interviews/7/cancel": () =>
          conflict
            ? errorResponse(409, "version_conflict", "Hồ sơ đã thay đổi, vui lòng tải lại")
            : jsonResponse({ interview_id: 7, interview_status: "CANCELLED", application_status: "PENDING_HR_REVIEW", application_version: 4 }),
      }),
    );
    renderScreen(<InterviewCalendar />);
    await userEvent.click(await screen.findByRole("button", { name: `Hủy lịch ${NAME}` }));
    let dialog = await screen.findByRole("dialog");
    const confirm = within(dialog).getByRole("button", { name: "Xác nhận hủy lịch" });
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Lý do hủy" }), "   ");
    expect(confirm).toBeDisabled();
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Lý do hủy" }), "Người phỏng vấn bận");
    await userEvent.click(confirm);

    expect(await screen.findByText("Đã hủy lịch phỏng vấn.")).toBeInTheDocument();
    expect(posts(calls, "cancel")[0].body).toEqual({ reason: "Người phỏng vấn bận", version: 3 });

    conflict = true;
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await userEvent.click(await screen.findByRole("button", { name: `Hủy lịch ${NAME}` }));
    dialog = await screen.findByRole("dialog");
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Lý do hủy" }), "Lý do khác");
    const listsBefore = listCalls(calls, "/api/v1/interviews").length;
    await userEvent.click(within(dialog).getByRole("button", { name: "Xác nhận hủy lịch" }));
    // Dữ liệu trong cửa sổ đã cũ: đóng, báo lỗi và tải lại để HR mở lại với version mới.
    expect(await screen.findByText("Hồ sơ đã thay đổi, vui lòng tải lại")).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    await waitFor(() => expect(listCalls(calls, "/api/v1/interviews").length).toBeGreaterThan(listsBefore));
  });
});

describe("Nhãn quá hạn", () => {
  it("HR: nhãn theo loại kèm hạn; bộ lọc Quá hạn gửi view=overdue; buổi không quá hạn không có nhãn", async () => {
    const { calls } = stubFetch(
      routes({
        "GET /api/v1/interviews": () =>
          page([
            interviewSummaryJson({
              status: "RESCHEDULE_REQUESTED",
              can_enter_result: false,
              overdue: true,
              reschedule_due_at: "2026-12-01T10:30:00+00:00",
            }),
            interviewSummaryJson({ id: 8, candidate_name: "Đúng hạn", result_due_at: "2026-12-04T10:30:00+00:00" }),
          ]),
      }),
    );
    renderScreen(<InterviewCalendar />);

    const row = (await screen.findByText(NAME)).closest("tr") as HTMLElement;
    expect(within(row).getByText("Quá hạn xếp lại lịch (hạn 17:30 01/12/2026)")).toBeInTheDocument();
    const onTime = screen.getByText("Đúng hạn").closest("tr") as HTMLElement;
    expect(within(onTime).queryByText(/Quá hạn/)).not.toBeInTheDocument();

    await userEvent.selectOptions(screen.getByRole("combobox", { name: "Nhóm" }), "overdue");
    await waitFor(() => expect(params(listCalls(calls, "/api/v1/interviews").at(-1)!).get("view")).toBe("overdue"));
  });

  it("người phỏng vấn thấy nhãn quá hạn nhập kết quả ở Chờ chấm", async () => {
    const late = interviewSummaryJson({ overdue: true, result_due_at: "2026-12-04T10:30:00+00:00" });
    stubFetch(routes({ "GET /api/v1/interviews/mine": () => page([late]) }));
    renderScreen(<InterviewerEvaluations />);
    expect(await screen.findByText("Quá hạn nhập kết quả (hạn 17:30 04/12/2026)")).toBeInTheDocument();

  });

  it("lịch: buổi quá hạn đã kết thúc nên báo số lượng và dẫn sang trang Chấm điểm", async () => {
    const { calls } = stubFetch(
      routes({
        "GET /api/v1/interviews/mine": (request) =>
          params(request).get("view") === "overdue"
            ? jsonResponse({ items: [], total: 2, page: 1, page_size: 1 })
            : page([]),
      }),
    );
    renderScreen(<InterviewerDashboard />);

    const link = await screen.findByRole("link", { name: /Bạn có 2 buổi quá hạn nhập kết quả/ });
    expect(link).toHaveAttribute("href", "/app/interviewer/evaluations");
    const views = listCalls(calls, "/api/v1/interviews/mine").map((call) => params(call).get("view"));
    expect(views).toEqual(expect.arrayContaining(["upcoming", "overdue"]));
  });

  it("lịch: không có buổi quá hạn thì không có thông báo", async () => {
    stubFetch(routes({ "GET /api/v1/interviews/mine": () => page([]) }));
    renderScreen(<InterviewerDashboard />);
    expect(await screen.findByText("Không có buổi phỏng vấn sắp tới.")).toBeInTheDocument();
    expect(screen.queryByText(/quá hạn nhập kết quả/)).not.toBeInTheDocument();
  });
});

describe("Gợi ý câu hỏi phỏng vấn bằng AI", () => {
  const PREP_PATH = "/api/v1/interviews/7/prep";
  const questions = {
    project_experience: [{ question: "Bạn làm gì ở dự án ví điện tử?", look_for: "Vai trò cụ thể", related_criterion: null }],
    skill_gaps: [{ question: "Bạn tối ưu truy vấn SQL thế nào?", look_for: "Index, EXPLAIN", related_criterion: "SQL" }],
    scenarios: [{ question: "API chậm giờ cao điểm thì làm gì?", look_for: "Cách điều tra", related_criterion: null }],
  };
  const prepJson = (overrides: Record<string, unknown> = {}) => ({
    interview_id: 7,
    questions: null,
    notes: null,
    model: null,
    generated_at: null,
    version: 0,
    can_edit: true,
    ...overrides,
  });

  async function openProfile() {
    renderScreen(<InterviewerDashboard />);
    await userEvent.click(await screen.findByRole("button", { name: `Xem hồ sơ ${NAME}` }));
    return screen.findByRole("dialog");
  }

  it("tạo bộ câu hỏi, hiện ba nhóm và điểm cần quan sát; lưu ghi chú gửi đúng version", async () => {
    const generated = prepJson({ questions, model: "gemini", generated_at: "2026-12-02T01:00:00Z", version: 1 });
    const { calls } = stubFetch(
      routes({
        [`GET ${PREP_PATH}`]: () => jsonResponse(prepJson()),
        [`POST ${PREP_PATH}/generate`]: () => jsonResponse(generated),
        [`PUT ${PREP_PATH}/notes`]: () => jsonResponse({ ...generated, notes: "Hỏi kỹ SQL", version: 2 }),
      }),
    );
    const dialog = await openProfile();

    await userEvent.click(await within(dialog).findByRole("button", { name: "Gợi ý câu hỏi bằng AI" }));

    expect(await within(dialog).findByText("Bạn tối ưu truy vấn SQL thế nào?")).toBeInTheDocument();
    for (const group of ["Xác minh kinh nghiệm dự án", "Kiểm tra kỹ năng còn thiếu", "Tình huống thực tế"]) {
      expect(within(dialog).getByText(group)).toBeInTheDocument();
    }
    expect(within(dialog).getByText("Cần quan sát: Index, EXPLAIN")).toBeInTheDocument();
    expect(calls.some((call) => call.method === "POST" && call.path === `${PREP_PATH}/generate`)).toBe(true);

    await userEvent.type(within(dialog).getByLabelText("Ghi chú của tôi"), "Hỏi kỹ SQL");
    await userEvent.click(within(dialog).getByRole("button", { name: "Lưu ghi chú" }));

    expect(await within(dialog).findByText("Đã lưu ghi chú.")).toBeInTheDocument();
    const put = calls.find((call) => call.method === "PUT")!;
    expect(put.body).toEqual({ notes: "Hỏi kỹ SQL", version: 1 });
  });

  it("Tạo lại mở hộp xác nhận riêng của app (không dùng hộp thoại trình duyệt); Hủy/Esc thì không gọi API", async () => {
    const existing = prepJson({ questions, notes: "Giữ tôi", version: 2, model: "m", generated_at: "2026-12-02T01:00:00Z" });
    const { calls } = stubFetch(
      routes({
        [`GET ${PREP_PATH}`]: () => jsonResponse(existing),
        [`POST ${PREP_PATH}/generate`]: () =>
          jsonResponse({ ...existing, questions: { ...questions, scenarios: [{ question: "Câu mới?", look_for: "Mới", related_criterion: null }] }, version: 3 }),
      }),
    );
    const confirm = vi.spyOn(window, "confirm");
    const dialog = await openProfile();
    const generates = () => calls.filter((call) => call.method === "POST" && call.path.endsWith("/prep/generate"));

    await userEvent.click(await within(dialog).findByRole("button", { name: "Tạo lại" }));
    // Hộp xác nhận là một hộp riêng (portal), không nằm trong modal hồ sơ.
    const box = screen.getByRole("alertdialog", { name: "Tạo lại bộ câu hỏi?" });
    expect(dialog).not.toContainElement(box);
    expect(within(box).getByText(/Ghi chú của bạn vẫn được giữ nguyên/)).toBeInTheDocument();
    expect(within(box).getByRole("button", { name: "Hủy" })).toHaveFocus();
    await userEvent.click(within(box).getByRole("button", { name: "Hủy" }));

    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(generates()).toHaveLength(0);

    // Esc chỉ đóng hộp xác nhận, modal hồ sơ vẫn mở.
    await userEvent.click(within(dialog).getByRole("button", { name: "Tạo lại" }));
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    expect(dialog).toBeInTheDocument();

    await userEvent.click(within(dialog).getByRole("button", { name: "Tạo lại" }));
    await userEvent.click(within(screen.getByRole("alertdialog")).getByRole("button", { name: "Tạo lại câu hỏi" }));

    expect(await within(dialog).findByText("Câu mới?")).toBeInTheDocument();
    expect(generates()).toHaveLength(1);
    expect(within(dialog).getByLabelText("Ghi chú của tôi")).toHaveValue("Giữ tôi");
    expect(confirm).not.toHaveBeenCalled();
  });

  it("HR chỉ xem: không có nút tạo hay lưu ghi chú", async () => {
    stubFetch(
      routes({
        [`GET ${PREP_PATH}`]: () =>
          jsonResponse(prepJson({ questions, notes: "Ghi chú của interviewer", version: 2, can_edit: false, model: "m", generated_at: "2026-12-02T01:00:00Z" })),
      }),
    );
    const dialog = await openProfile();

    expect(await within(dialog).findByText("Ghi chú của interviewer")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Tạo lại" })).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: "Lưu ghi chú" })).not.toBeInTheDocument();
  });

  it("lỗi AI chưa cấu hình và lỗi 409 khi lưu ghi chú hiện thông điệp", async () => {
    stubFetch(
      routes({
        [`GET ${PREP_PATH}`]: () => jsonResponse(prepJson()),
        [`POST ${PREP_PATH}/generate`]: () => errorResponse(503, "ai_not_configured", "x"),
        [`PUT ${PREP_PATH}/notes`]: () => errorResponse(409, "version_conflict", "Ghi chú vừa được cập nhật ở nơi khác."),
      }),
    );
    const dialog = await openProfile();

    await userEvent.click(await within(dialog).findByRole("button", { name: "Gợi ý câu hỏi bằng AI" }));
    expect(await within(dialog).findByText(/chưa được cấu hình/)).toBeInTheDocument();

    await userEvent.type(within(dialog).getByLabelText("Ghi chú của tôi"), "abc");
    await userEvent.click(within(dialog).getByRole("button", { name: "Lưu ghi chú" }));
    expect(await within(dialog).findByText("Ghi chú vừa được cập nhật ở nơi khác.")).toBeInTheDocument();
  });
});

describe("Cần xử lý đổi lịch: AI gợi ý slot (HR)", () => {
  const requested = () =>
    interviewSummaryJson({
      status: "RESCHEDULE_REQUESTED",
      application_status: "INTERVIEW_INVITED",
      can_enter_result: false,
      can_manage: true,
      reschedule_note: "bận sáng T5, rảnh chiều T5-T6",
      application_version: 3,
    });
  const suggestion = {
    interview_id: 7,
    note: "bận sáng T5, rảnh chiều T5-T6",
    summary: "Ứng viên rảnh chiều thứ Năm và thứ Sáu.",
    message: "Cảm ơn bạn đã báo lịch, chúng tôi đã sắp xếp lại buổi phỏng vấn.",
    model: "gemini",
    windows: [
      { date: "2026-12-03", start: "08:00", end: "12:00", kind: "unavailable" },
      { date: "2026-12-03", start: "13:00", end: "17:30", kind: "available" },
    ],
    slots: [
      { start_at: "2026-12-03T14:00:00+07:00", end_at: "2026-12-03T15:00:00+07:00", match: "preferred", reason: "Khớp khung rảnh chiều T5 03/12 ứng viên nêu" },
      { start_at: "2026-12-03T14:30:00+07:00", end_at: "2026-12-03T15:30:00+07:00", match: "preferred", reason: "Khớp khung rảnh chiều T5 03/12 ứng viên nêu" },
      { start_at: "2026-12-04T13:00:00+07:00", end_at: "2026-12-04T14:00:00+07:00", match: "fallback", reason: "Không còn giờ trống trong khung ứng viên nêu" },
    ],
  };
  const reschedulePost = (calls: RecordedRequest[]) =>
    calls.find((call) => call.method === "POST" && pathOf(call) === "/api/v1/interviews/7/reschedule");

  async function openAssist(extra: Record<string, RouteHandler> = {}) {
    const stub = stubFetch(
      routes({
        "GET /api/v1/interviews": () => page([requested()]),
        "POST /api/v1/interviews/7/reschedule-suggestions": () => jsonResponse(suggestion),
        "POST /api/v1/interviews/7/reschedule": () => jsonResponse({ application_id: 2, status: "SCHEDULED", version: 4 }),
        ...extra,
      }),
    );
    renderScreen(<InterviewCalendar />);
    await userEvent.click(await screen.findByRole("button", { name: `Gợi ý slot ${NAME}` }));
    return { ...stub, dialog: await screen.findByRole("dialog", { name: `Gợi ý đổi lịch: ${NAME}` }) };
  }

  it("nhóm Cần xử lý đổi lịch gửi view=reschedule", async () => {
    const { calls } = stubFetch(routes({ "GET /api/v1/interviews": () => page([requested()]) }));
    renderScreen(<InterviewCalendar />);
    await screen.findByText(NAME);

    await userEvent.selectOptions(screen.getByLabelText("Nhóm"), "reschedule");

    await waitFor(() => expect(listCalls(calls, "/api/v1/interviews").some((call) => params(call).get("view") === "reschedule")).toBe(true));
    expect(within(screen.getByLabelText("Nhóm")).getByText("Cần xử lý đổi lịch")).toBeInTheDocument();
  });

  it("hiện ghi chú, khung đã trích xuất, 3 slot, nháp lời nhắn; xác nhận 1 click gửi slot đầu và lời nhắn đã sửa", async () => {
    const { calls, dialog } = await openAssist();

    expect(await within(dialog).findByText(suggestion.summary)).toBeInTheDocument();
    expect(within(dialog).getByText(/bận sáng T5, rảnh chiều T5-T6/)).toBeInTheDocument();
    expect(within(dialog).getByText("Rảnh: T5 03/12 13:00–17:30")).toBeInTheDocument();
    expect(within(dialog).getByText("Bận: T5 03/12 08:00–12:00")).toBeInTheDocument();
    const radios = within(dialog).getAllByRole("radio");
    expect(radios).toHaveLength(3);
    expect(radios[0]).toBeChecked();
    expect(within(dialog).getByText("Gần nhất (ngoài khung)")).toBeInTheDocument();
    const message = within(dialog).getByLabelText("Lời nhắn gửi ứng viên");
    expect(message).toHaveValue(suggestion.message);

    await userEvent.clear(message);
    await userEvent.type(message, "Hẹn gặp bạn chiều thứ Năm.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Xác nhận đổi lịch" }));

    await waitFor(() => expect(reschedulePost(calls)).toBeDefined());
    expect(reschedulePost(calls)!.body).toEqual({
      start_at: "2026-12-03T14:00:00+07:00",
      version: 3,
      message: "Hẹn gặp bạn chiều thứ Năm.",
    });
    expect(await screen.findByText("Đã đổi lịch phỏng vấn.")).toBeInTheDocument();
  });

  it("chọn slot khác thì gửi đúng giờ đó", async () => {
    const { calls, dialog } = await openAssist();
    await within(dialog).findByText(suggestion.summary);

    await userEvent.click(within(dialog).getAllByRole("radio")[2]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Xác nhận đổi lịch" }));

    await waitFor(() => expect(reschedulePost(calls)).toBeDefined());
    expect(reschedulePost(calls)!.body).toMatchObject({ start_at: "2026-12-04T13:00:00+07:00" });
  });

  it("lỗi AI hiện thông điệp; Chọn giờ khác mở modal xếp lại thủ công", async () => {
    const { dialog } = await openAssist({
      "POST /api/v1/interviews/7/reschedule-suggestions": () => errorResponse(503, "ai_not_configured", "x"),
    });

    expect(await within(dialog).findByText(/chưa được cấu hình/)).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: "Chọn giờ khác" }));

    expect(await screen.findByRole("dialog", { name: `Xếp lại lịch: ${NAME}` })).toBeInTheDocument();
  });
});
