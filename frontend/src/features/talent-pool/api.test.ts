import { describe, expect, it } from "vitest";
import { ApiError } from "@/shared/services/client";
import { jsonResponse, stubFetch } from "@/test/apiStub";
import {
  describeTalentPoolError,
  downloadTalentPoolCv,
  getTalentPoolCvPreview,
  listTalentPool,
} from "./api";

describe("talent-pool API", () => {
  it("listTalentPool maps snake_case response and passes query filters", async () => {
    const { calls } = stubFetch({
      "GET /api/v1/talent-pool": () =>
        jsonResponse({
          items: [
            {
              consent_id: 10,
              candidate_id: 42,
              full_name: "Nguyễn Minh Anh",
              email: "anh@example.test",
              phone: "0912345678",
              application_id: 100,
              job_id: 7,
              job_title: "Backend Engineer",
              application_status: "REJECTED",
              ai_total_score: "78.50",
              source: "SUBMISSION_FORM",
              policy_ver: "talent-pool-v1",
              consented_at: "2026-11-29T10:00:00Z",
              expires_at: "2027-11-29T10:00:00Z",
              is_expired: false,
              cv_original_name: "cv.pdf",
              cv_mime_type: "application/pdf",
            },
          ],
          total: 1,
          page: 1,
          page_size: 20,
          counts: { active: 3, expiring_soon: 1, expired: 2 },
        }),
    });

    const page = await listTalentPool("hr-token", {
      page: 1,
      pageSize: 20,
      q: "  anh ",
      status: "expiring_soon",
      sort: "expires_at",
      order: "asc",
    });

    expect(calls[0]?.path).toContain("q=anh");
    expect(calls[0]?.path).toContain("status=expiring_soon");
    expect(calls[0]?.path).toContain("sort=expires_at");
    expect(calls[0]?.path).toContain("order=asc");
    expect(page.counts).toEqual({ active: 3, expiringSoon: 1, expired: 2 });
    expect(page.items[0]).toMatchObject({
      consentId: 10,
      candidateId: 42,
      fullName: "Nguyễn Minh Anh",
      jobTitle: "Backend Engineer",
      aiTotalScore: 78.5,
      source: "SUBMISSION_FORM",
      isExpired: false,
      cvMimeType: "application/pdf",
    });
  });

  it("downloadTalentPoolCv returns blob and fallback filename", async () => {
    stubFetch({
      "GET /api/v1/talent-pool/42/cv": () =>
        new Response(new Blob(["%PDF-1.4"], { type: "application/pdf" }), {
          status: 200,
          headers: { "Content-Type": "application/pdf" },
        }),
    });

    const result = await downloadTalentPoolCv("hr-token", 42);
    expect(result.filename).toBe("CV-ung-vien-42.pdf");
    expect(result.blob.type).toContain("application/pdf");
  });

  it("getTalentPoolCvPreview maps extracted text payload", async () => {
    stubFetch({
      "GET /api/v1/talent-pool/42/cv/preview": () =>
        jsonResponse({
          filename: "resume.docx",
          mime_type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          text: "Kinh nghiệm Python",
          is_truncated: true,
        }),
    });

    const preview = await getTalentPoolCvPreview("hr-token", 42);
    expect(preview).toEqual({
      filename: "resume.docx",
      mimeType: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
      text: "Kinh nghiệm Python",
      isTruncated: true,
    });
  });

  it("describeTalentPoolError returns clear Vietnamese messages", () => {
    expect(describeTalentPoolError(new ApiError(404, "not_found", "missing"))).toContain("Không tìm thấy");
    expect(describeTalentPoolError(new ApiError(403, "forbidden", "denied"))).toContain("không có quyền");
    expect(describeTalentPoolError(new ApiError(422, "cv_unreadable", "Không đọc được tệp"))).toBe(
      "Không đọc được tệp",
    );
    expect(describeTalentPoolError(new Error("boom"))).toContain("Không thể hoàn tất");
  });
});
