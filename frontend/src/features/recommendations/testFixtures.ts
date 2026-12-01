import type { RecommendedJobJson } from "./types";

export function recommendationJson(overrides: Partial<RecommendedJobJson> = {}): RecommendedJobJson {
  return {
    job_id: 21,
    title: "Backend Python Developer",
    department: "Phòng Kỹ thuật",
    location: "Hà Nội",
    deadline: "2026-12-31",
    score: 72,
    reasons: ["Khớp kỹ năng: Python, FastAPI", "Khớp tiêu chí: Kinh nghiệm Python"],
    ...overrides,
  };
}
