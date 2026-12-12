export type FitLevel = 'HIGH' | 'MEDIUM' | 'LOW';
// ok: gợi ý theo ngữ nghĩa; no_match / fallback: các vị trí đang tuyển mới nhất, không có mức phù hợp.
export type MatchStatus = 'ok' | 'no_match' | 'fallback';

export interface JobMatchItemJson {
  job_id: number;
  title: string;
  department_name: string;
  work_mode: string | null;
  location: string | null;
  deadline: string | null;
  fit_level: FitLevel | null;
  reasons: string[];
  missing_requirements: string[];
}

export interface JobMatchJson {
  status: MatchStatus;
  items: JobMatchItemJson[];
}

export interface JobMatchItem {
  jobId: number;
  title: string;
  departmentName: string;
  workMode: string | null;
  location: string | null;
  deadline: string | null;
  fitLevel: FitLevel | null;
  reasons: string[];
  missingRequirements: string[];
}

export interface JobMatchResult {
  status: MatchStatus;
  items: JobMatchItem[];
}

export interface JobMatchInput {
  /** Capability returned by the CV upload; the CV itself is not sent again. */
  submissionId: number;
  submissionToken: string;
  needs: string;
}
