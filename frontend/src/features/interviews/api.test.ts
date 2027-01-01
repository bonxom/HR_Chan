// Lớp gọi API phỏng vấn: đường dẫn theo phạm vi, tham số lọc, đổi tên trường, null và body kết quả.
import { describe, expect, it } from "vitest";
import { jsonResponse, stubFetch } from "@/test/apiStub";
import {
  describePrepError,
  enterInterviewResult,
  generateInterviewPrep,
  getInterview,
  getInterviewPrep,
  getScheduleDay,
  getScheduleMonth,
  listInterviews,
  rescheduleInterview,
  suggestReschedule,
  saveInterviewPrepNotes,
} from "./api";
import { ApiError } from "@/shared/services/client";
import { interviewDetailJson, interviewSummaryJson } from "@/test/fixtures";

const TOKEN = "t";

describe("interviews api", () => {
  it("does not expose a legacy simulated meeting link", async () => {
    stubFetch({ "GET /api/v1/interviews/7": () => jsonResponse({ ...interviewDetailJson(), calendar_provider: "fake" }) });
    const detail = await getInterview(TOKEN, 7);
    expect(detail.meetLink).toBeNull();
    expect(detail).toMatchObject({ calendarProvider: "fake" });
  });
  it("HR gọi /interviews, người phỏng vấn gọi /interviews/mine; gửi bộ lọc và đổi camelCase", async () => {
    const page = () => jsonResponse({ items: [interviewSummaryJson()], total: 1, page: 1, page_size: 20 });
    const { calls } = stubFetch({ "GET /api/v1/interviews": page, "GET /api/v1/interviews/mine": page });

    const all = await listInterviews(TOKEN, "all", {
      page: 1,
      pageSize: 20,
      dateFrom: "2026-11-30",
      dateTo: "2026-12-01",
      status: "CONFIRMED",
    });
    await listInterviews(TOKEN, "mine", { page: 2, pageSize: 20, view: "to_grade" });

    expect(calls[0].path).toBe(
      "/api/v1/interviews?page=1&page_size=20&date_from=2026-11-30&date_to=2026-12-01&status=CONFIRMED",
    );
    expect(calls[1].path).toBe("/api/v1/interviews/mine?page=2&page_size=20&view=to_grade");
    expect(all.items[0]).toMatchObject({
      id: 7,
      candidateName: "Trần Thị Ứng Viên",
      interviewerName: "Dev Interviewer",
      canEnterResult: true,
      result: null,
    });
  });

  it("chi tiết đổi decimal và giữ null", async () => {
    stubFetch({ "GET /api/v1/interviews/7": () => jsonResponse(interviewDetailJson()) });

    const detail = await getInterview(TOKEN, 7);

    expect(detail.aiTotalScore).toBeNull();
    expect(detail.criteria[0]).toEqual({
      id: 11,
      name: "Python",
      description: "Kinh nghiệm Python",
      isMandatory: true,
      weight: 60,
      aiScore: 50,
      aiComment: "Ổn",
    });
    expect(detail.criteria[1].aiScore).toBeNull();
  });

  it("gửi kết quả: chuỗi khóa tiêu chí, bỏ evaluation khi vắng mặt, bỏ comment rỗng", async () => {
    const { calls } = stubFetch({
      "POST /api/v1/interviews/7/result": () =>
        jsonResponse({ interview_id: 7, result: null, application_status: "INTERVIEW_FAILED", application_version: 3 }),
    });

    await enterInterviewResult(TOKEN, 7, { outcome: "PASS", comment: " Tốt ", evaluation: { 11: 4, 12: 5 } });
    await enterInterviewResult(TOKEN, 7, { outcome: "NO_SHOW", comment: "  " });

    expect(calls[0].body).toEqual({ outcome: "PASS", comment: "Tốt", evaluation: { "11": 4, "12": 5 } });
    expect(calls[1].body).toEqual({ outcome: "NO_SHOW" });
  });

  it("bộ câu hỏi: GET, tạo, lưu ghi chú và đổi camelCase", async () => {
    const prep = {
      interview_id: 7,
      questions: {
        project_experience: [{ question: "Q1", look_for: "L1", related_criterion: null }],
        skill_gaps: [{ question: "Q2", look_for: "L2", related_criterion: "SQL" }],
        scenarios: [{ question: "Q3", look_for: "L3", related_criterion: null }],
      },
      notes: "N",
      model: "m",
      generated_at: "2026-12-02T01:00:00Z",
      version: 2,
      can_edit: true,
    };
    const { calls } = stubFetch({
      "GET /api/v1/interviews/7/prep": () => jsonResponse(prep),
      "POST /api/v1/interviews/7/prep/generate": () => jsonResponse(prep),
      "PUT /api/v1/interviews/7/prep/notes": () => jsonResponse(prep),
    });

    const read = await getInterviewPrep(TOKEN, 7);
    await generateInterviewPrep(TOKEN, 7);
    await saveInterviewPrepNotes(TOKEN, 7, "  Ghi chú  ", 2);

    expect(read).toMatchObject({ canEdit: true, version: 2, notes: "N", generatedAt: "2026-12-02T01:00:00Z" });
    expect(read.questions?.skillGaps[0]).toEqual({ question: "Q2", lookFor: "L2", relatedCriterion: "SQL" });
    expect(calls[1].method).toBe("POST");
    expect(calls[2].body).toEqual({ notes: "Ghi chú", version: 2 });
  });

  it("thông báo lỗi AI của bộ câu hỏi", () => {
    const error = (status: number, code: string) => new ApiError(status, code, "msg backend");
    expect(describePrepError(error(503, "ai_not_configured"))).toMatch(/chưa được cấu hình/);
    expect(describePrepError(error(503, "ai_unavailable"))).toMatch(/không phản hồi/);
    expect(describePrepError(error(502, "ai_invalid_output"))).toMatch(/không hợp lệ/);
    expect(describePrepError(error(409, "version_conflict"))).toBe("msg backend");
    expect(describePrepError(error(429, "rate_limited"))).toMatch(/quá nhiều/);
  });

  it("gợi ý đổi lịch: POST và đổi camelCase; xác nhận kèm lời nhắn khi có", async () => {
    const { calls } = stubFetch({
      "POST /api/v1/interviews/7/reschedule-suggestions": () =>
        jsonResponse({
          interview_id: 7,
          note: "rảnh chiều T5",
          summary: "Rảnh chiều thứ Năm",
          message: "Cảm ơn bạn",
          model: "m",
          windows: [{ date: "2026-12-03", start: "13:00", end: "17:30", kind: "available" }],
          slots: [{ start_at: "2026-12-03T14:00:00+07:00", end_at: "2026-12-03T15:00:00+07:00", match: "preferred", reason: "Khớp" }],
        }),
      "POST /api/v1/interviews/7/reschedule": () => jsonResponse({}),
    });

    const result = await suggestReschedule(TOKEN, 7);
    await rescheduleInterview(TOKEN, 7, { startAt: "2026-12-03T14:00:00+07:00", version: 3, message: "  Hẹn gặp  " });
    await rescheduleInterview(TOKEN, 7, { startAt: "2026-12-03T14:00:00+07:00", version: 3, message: "   " });

    expect(result.slots[0]).toEqual({
      startAt: "2026-12-03T14:00:00+07:00",
      endAt: "2026-12-03T15:00:00+07:00",
      match: "preferred",
      reason: "Khớp",
    });
    expect(result.windows[0]).toEqual({ date: "2026-12-03", start: "13:00", end: "17:30", kind: "available" });
    expect(calls[1].body).toEqual({ start_at: "2026-12-03T14:00:00+07:00", version: 3, message: "Hẹn gặp" });
    expect(calls[2].body).toEqual({ start_at: "2026-12-03T14:00:00+07:00", version: 3 });
  });

  it("lịch người phỏng vấn: tháng và ngày gửi đúng tham số, đổi camelCase", async () => {
    const { calls } = stubFetch({
      "GET /api/v1/interviews/schedule/month": () =>
        jsonResponse({ month: "2026-12", earliest_date: "2026-12-03", days: [{ date: "2026-12-03", working: true, selectable: true, events: 2 }] }),
      "GET /api/v1/interviews/schedule/day": () =>
        jsonResponse({
          date: "2026-12-03",
          working: true,
          selectable: true,
          events: [{ start_at: "a", end_at: "b", kind: "busy", title: "Bận (lịch Google)", status: null }],
          slots: [{ start_at: "c", end_at: "d" }],
        }),
    });

    const month = await getScheduleMonth(TOKEN, "iv-1", "2026-12");
    const day = await getScheduleDay(TOKEN, "iv-1", "2026-12-03");

    expect(calls[0].path).toBe("/api/v1/interviews/schedule/month?interviewer_id=iv-1&month=2026-12");
    expect(calls[1].path).toBe("/api/v1/interviews/schedule/day?interviewer_id=iv-1&date=2026-12-03");
    expect(month).toEqual({ month: "2026-12", earliestDate: "2026-12-03", days: [{ date: "2026-12-03", working: true, selectable: true, events: 2 }] });
    expect(day.events[0]).toEqual({ startAt: "a", endAt: "b", kind: "busy", title: "Bận (lịch Google)", status: null });
    expect(day.slots).toEqual([{ startAt: "c", endAt: "d" }]);
  });
});
