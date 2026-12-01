// Contract for `POST /api/v1/recommendations` (UC2.03).
// Response types describe the API; they do not validate runtime JSON.

export type RecommendationStatus = "ok" | "no_match" | "unavailable";

export interface RecommendedJobJson {
  job_id: number;
  title: string;
  department: string;
  location: string | null;
  deadline: string | null;
  score: number;
  reasons: string[];
}

export interface RecommendationJson {
  status: RecommendationStatus;
  threshold: number;
  items: RecommendedJobJson[];
}

export interface RecommendedJob {
  jobId: number;
  title: string;
  department: string;
  location: string | null;
  deadline: string | null;
  score: number;
  reasons: string[];
}

export interface Recommendations {
  status: RecommendationStatus;
  threshold: number;
  items: RecommendedJob[];
}
