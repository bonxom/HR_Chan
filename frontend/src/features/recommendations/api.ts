import { apiRequest } from "@/shared/services/client";
import type { Submission } from "@/features/candidates/types";
import type { RecommendationJson, Recommendations } from "./types";

/** Jobs matching the uploaded CV; the capability goes in the body, never in the URL. */
export async function getRecommendations(submission: Submission): Promise<Recommendations> {
  const data = await apiRequest<RecommendationJson>("/api/v1/recommendations", {
    method: "POST",
    body: { submission_id: submission.submissionId, submission_token: submission.submissionToken },
  });
  return {
    status: data.status,
    threshold: data.threshold,
    items: data.items.map((item) => ({
      jobId: item.job_id,
      title: item.title,
      department: item.department,
      location: item.location,
      deadline: item.deadline,
      score: item.score,
      reasons: item.reasons,
    })),
  };
}
