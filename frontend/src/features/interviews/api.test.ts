import { describe, expect, it } from "vitest";
import { jsonResponse, stubFetch } from "@/test/apiStub";
import { interviewQueryString, listInterviews } from "./api";
import { interviewJson } from "./testFixtures";

describe("interviews api", () => {
  it("repeats status and maps filters to snake_case", () => {
    expect(
      interviewQueryString({
        status: ["SCHEDULED", "CONFIRMED"],
        startFrom: "2026-12-01T00:00:00+07:00",
        order: "desc",
        page: 2,
        pageSize: 5,
      }),
    ).toBe(
      "?status=SCHEDULED&status=CONFIRMED&start_from=2026-12-01T00%3A00%3A00%2B07%3A00&order=desc&page=2&page_size=5",
    );
    expect(interviewQueryString({})).toBe("");
  });

  it("sends the token and maps the page", async () => {
    const { calls } = stubFetch({
      "GET /api/v1/interviews": () =>
        jsonResponse({ items: [interviewJson({ reschedule_note: "Bận sáng" })], total: 1, page: 1, page_size: 20 }),
    });

    const page = await listInterviews("token", { status: ["RESCHEDULE_REQUESTED"] });

    expect(calls[0].path).toBe("/api/v1/interviews?status=RESCHEDULE_REQUESTED");
    expect(calls[0].headers.authorization).toBe("Bearer token");
    expect(page.pageSize).toBe(20);
    expect(page.items[0]).toMatchObject({
      candidateName: "Trần Thị B",
      jobTitle: "Kỹ sư Backend",
      interviewerName: "Dev HR",
      rescheduleNote: "Bận sáng",
      needsManualCalendarFix: false,
    });
  });
});
