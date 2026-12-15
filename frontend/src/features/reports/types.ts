export type ReportType = "ai-screening" | "funnel" | "probation";
export type ReportTab = "ai-screening" | "funnel" | "probation";
export type ExportFormat = "xlsx" | "pdf";
export type BreakdownGroupBy = "job" | "criteria_version";
export type RecommendationCohortKey =
  | "INVITE_RECOMMENDED"
  | "CONSIDER"
  | "LOW_SCORE"
  | "REVIEW_REQUIRED"
  | "UNSCORED";
export type FunnelStageKey = "SUBMITTED" | "INVITED" | "ATTENDED" | "PASSED";

export interface RateSample {
  sample_count: number;
  is_small_sample: boolean;
}

export interface DepartmentOption {
  id: number;
  name: string;
}

export interface CriteriaVersionOption {
  id: number;
  version_no: number;
  job_threshold: string;
}

export interface JobOption {
  id: number;
  title: string;
  department_id: number;
  department_name: string;
  status: string;
  criteria_versions: CriteriaVersionOption[];
}

export interface ReportFiltersResponse {
  default_from_date: string;
  default_to_date: string;
  departments: DepartmentOption[];
  jobs: JobOption[];
}

export interface ReportFilterParams {
  fromDate: string;
  toDate: string;
  departmentId: number | null;
  jobId: number | null;
  criteriaSetId: number | null;
  groupBy: BreakdownGroupBy;
}

export interface AiScreeningFilters {
  from_date: string;
  to_date: string;
  department_id: number | null;
  department_name: string | null;
  job_id: number | null;
  job_title: string | null;
  criteria_set_id: number | null;
  criteria_version_no: number | null;
  group_by: BreakdownGroupBy;
}

export interface AiScreeningSummary {
  total_applications: number;
  processed_count: number;
  scored_count: number;
  needs_review_count: number;
  failed_count: number;
  pending_count: number;
  unscored_rate: string | null;
  scored_with_total_count: number;
  avg_score: string | null;
  median_score: string | null;
  ai_hr_agreement_count: number;
  ai_hr_agreement_sample_count: number;
  ai_hr_agreement_rate: string | null;
  invite_recommended_hr_invite_rate: string | null;
  low_score_hr_override_rate: string | null;
  invite_recommended_interview_pass_rate: string | null;
  avg_submit_to_scored_hours: string | null;
  avg_submit_to_invite_hours: string | null;
  is_small_sample: boolean;
  rate_samples: Record<string, RateSample>;
}

export interface ScoreBucket {
  label: string;
  min_score: number;
  max_score: number;
  count: number;
  percentage: string | null;
  rate_samples: Record<string, RateSample>;
}

export interface RecommendationCohort {
  recommendation: RecommendationCohortKey;
  total_count: number;
  share_pct: string | null;
  is_small_sample: boolean;
  hr_invited_count: number;
  hr_rejected_count: number;
  hr_pending_count: number;
  hr_decided_count: number;
  hr_invite_rate: string | null;
  interview_attended_count: number;
  interview_passed_count: number;
  interview_failed_count: number;
  interview_no_show_count: number;
  interview_outcome_unknown_count: number;
  interview_pass_rate: string | null;
  rate_samples: Record<string, RateSample>;
}

export interface AiScreeningBreakdownRow {
  job_id: number;
  job_title: string;
  department_name: string;
  criteria_set_id: number | null;
  criteria_version_no: number | null;
  job_threshold: string | null;
  total_applications: number;
  scored_count: number;
  unscored_rate: string | null;
  avg_score: string | null;
  ai_hr_agreement_rate: string | null;
  low_score_hr_override_rate: string | null;
  interview_pass_rate: string | null;
  is_small_sample: boolean;
  rate_samples: Record<string, RateSample>;
}

export interface AiScreeningReport {
  as_of: string;
  filters: AiScreeningFilters;
  summary: AiScreeningSummary;
  score_distribution: ScoreBucket[];
  recommendation_cohorts: RecommendationCohort[];
  breakdown: AiScreeningBreakdownRow[];
}

export interface FunnelFilters {
  from_date: string;
  to_date: string;
  department_id: number | null;
  department_name: string | null;
  job_id: number | null;
  job_title: string | null;
}

export interface FunnelSummary {
  total_applications: number;
  invited_count: number;
  attended_count: number;
  passed_count: number;
  avg_submit_to_invite_hours: string | null;
  is_small_sample: boolean;
  probation_stage_available: boolean;
}

export interface FunnelStage {
  key: FunnelStageKey;
  count: number;
  conversion_from_previous_pct: string | null;
  conversion_from_submitted_pct: string | null;
  rate_samples: Record<string, RateSample>;
}

export interface FunnelDropoffs {
  pending_review_count: number;
  rejected_at_screening_count: number;
  returned_to_review_count: number;
  rejected_after_invitation_count: number;
  awaiting_interview_or_result_count: number;
  candidate_declined_count: number;
  candidate_no_response_count: number;
  interview_no_show_count: number;
  interview_failed_count: number;
  interview_outcome_unknown_count: number;
}

export interface FunnelJobBreakdownRow {
  job_id: number;
  job_title: string;
  department_name: string;
  submitted_count: number;
  invited_count: number;
  attended_count: number;
  passed_count: number;
  invite_rate: string | null;
  interview_pass_rate: string | null;
  overall_pass_rate: string | null;
  rate_samples: Record<string, RateSample>;
}

export interface FunnelReport {
  as_of: string;
  filters: FunnelFilters;
  summary: FunnelSummary;
  stages: FunnelStage[];
  dropoffs: FunnelDropoffs;
  by_job: FunnelJobBreakdownRow[];
}

// Hiệu quả thử việc (UC1.14, đợt D2): đợt thử việc lọc theo ngày kết thúc thử việc.
export interface ProbationReportFilters {
  from_date: string;
  to_date: string;
  department_id: number | null;
  department_name: string | null;
  job_id: number | null;
  job_title: string | null;
}

export interface ProbationSummary {
  total_probations: number;
  ongoing_count: number;
  passed_count: number;
  failed_count: number;
  overdue_unconcluded_count: number;
  pass_rate: string | null;
  pass_rate_sample: RateSample;
  avg_duration_days: string | null;
}

export interface ProbationTaskStats {
  total_tasks: number;
  avg_tasks_per_probation: string | null;
  submitted_count: number;
  on_time_count: number;
  late_count: number;
  not_submitted_count: number;
  passed_count: number;
  failed_count: number;
  on_time_rate: string | null;
  on_time_sample: RateSample;
  task_pass_rate: string | null;
  task_pass_sample: RateSample;
}

export interface ProbationDepartmentRow {
  department_id: number;
  department_name: string;
  total_probations: number;
  passed_count: number;
  failed_count: number;
  pass_rate: string | null;
  pass_rate_sample: RateSample;
  task_pass_rate: string | null;
  task_pass_sample: RateSample;
}

export interface ProbationReport {
  as_of: string;
  filters: ProbationReportFilters;
  summary: ProbationSummary;
  tasks: ProbationTaskStats;
  by_department: ProbationDepartmentRow[];
}
