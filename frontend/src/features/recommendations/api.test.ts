import { describe, expect, it } from "vitest";
import { jsonResponse, stubFetch } from "@/test/apiStub";
import { getRecommendations } from "./api";
import { recommendationJson } from "./testFixtures";

describe("recommendations api", () => {
  it("sends the capability in the JSON body, never in the URL, and maps the result", async () => {
    const { calls } = stubFetch({
      "POST /api/v1/recommendations": () =>
        jsonResponse({ status: "ok", threshold: 40, items: [recommendationJson()] }),
    });

    const result = await getRecommendations({ submissionId: 7, submissionToken: "secret-token", expiresAt: "" });

    expect(calls[0].path).toBe("/api/v1/recommendations");
    expect(calls[0].body).toEqual({ submission_id: 7, submission_token: "secret-token" });
    expect(result).toEqual({
      status: "ok",
      threshold: 40,
      items: [
        {
          jobId: 21,
          title: "Backend Python Developer",
          department: "Phòng Kỹ thuật",
          location: "Hà Nội",
          deadline: "2026-12-31",
          score: 72,
          reasons: ["Khớp kỹ năng: Python, FastAPI", "Khớp tiêu chí: Kinh nghiệm Python"],
        },
      ],
    });
  });
});
