// Lớp gọi API phỏng vấn: đường dẫn theo phạm vi, tham số lọc, đổi tên trường, null và body kết quả.
import { describe, expect, it } from "vitest";
import { jsonResponse, stubFetch } from "@/test/apiStub";
import { enterInterviewResult, getInterview, listInterviews } from "./api";
import { interviewDetailJson, interviewSummaryJson } from "@/test/fixtures";

const TOKEN = "t";

describe("interviews api", () => {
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
});
