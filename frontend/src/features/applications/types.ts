import type { ApplicationStatus } from '@/shared/types/models';

export type StatusGroup = 'ALL' | 'PENDING_HR_REVIEW' | 'INTERVIEWS' | 'PROBATION';
export type AiStatus = 'PENDING' | 'SCORED' | 'FAILED' | 'NEEDS_REVIEW';
export type Recommendation = 'INVITE_RECOMMENDED' | 'LOW_SCORE' | 'CONSIDER' | 'REVIEW_REQUIRED';
export type ReasonCode =
  | 'llm_not_configured'
  | 'cv_unavailable'
  | 'cv_unreadable'
  | 'cv_too_long'
  | 'criteria_unavailable'
  | 'criteria_invalid'
  | 'mandatory_threshold_missing'
  | 'invalid_ai_output'
  | 'unverified_evidence'
  | 'provider_rejected'
  | 'provider_unavailable'
  | 'attempts_exhausted'
  | 'threshold_met'
  | 'mandatory_not_met'
  | 'below_threshold'
  | 'low_score';

// Pydantic serializes all Decimal fields as fixed-point strings, including zero.
export interface ApplicationSummaryJson {
  id: number;
  candidate_id: number;
  candidate_name: string;
  candidate_email: string;
  candidate_phone: string | null;
  job_id: number;
  job_title: string;
  department_name: string;
  status: ApplicationStatus;
  submitted_at: string;
  version: number;
  ai_status: AiStatus;
  ai_total_score: string | null;
  job_threshold: string | null;
  recommendation: Recommendation | null;
  ai_failure_reason: ReasonCode | null;
}
export interface CriterionResultJson {
  criterion_id: number;
  name: string;
  description: string;
  weight: string;
  is_mandatory: boolean;
  threshold: string | null;
  score: string;
  contribution: string;
  explanation: string;
  evidence_quote: string | null;
  meets_mandatory: boolean | null;
}
export interface AiResultJson {
  schema_version: 1;
  prompt_version: string;
  model: string;
  scored_at: string;
  criteria_set_id: number | null;
  criteria_version_no: number | null;
  job_threshold: string | null;
  recommendation: Recommendation;
  reason_codes: ReasonCode[];
  criteria: CriterionResultJson[];
}
export interface ApplicationDetailJson extends ApplicationSummaryJson {
  criteria_set_id: number | null;
  criteria_version_no: number | null;
  review_due_at: string | null;
  ai_result: AiResultJson | null;
}
export interface ApplicationPageJson {
  items: ApplicationSummaryJson[];
  total: number;
  page: number;
  page_size: number;
  counts: { all: number; pending_hr_review: number; interviews: number; probation: number };
}
export interface ApplicationSummary {
  id: number;
  candidateId: number;
  candidateName: string;
  candidateEmail: string;
  candidatePhone: string | null;
  jobId: number;
  jobTitle: string;
  departmentName: string;
  status: ApplicationStatus;
  submittedAt: string;
  version: number;
  aiStatus: AiStatus;
  aiTotalScore: number | null;
  jobThreshold: number | null;
  recommendation: Recommendation | null;
  aiFailureReason: ReasonCode | null;
}
export interface CriterionResult {
  criterionId: number;
  name: string;
  description: string;
  weight: number;
  isMandatory: boolean;
  threshold: number | null;
  score: number;
  contribution: number;
  explanation: string;
  evidenceQuote: string | null;
  meetsMandatory: boolean | null;
}
export interface AiResult {
  schemaVersion: 1;
  promptVersion: string;
  model: string;
  scoredAt: string;
  criteriaSetId: number | null;
  criteriaVersionNo: number | null;
  jobThreshold: number | null;
  recommendation: Recommendation;
  reasonCodes: ReasonCode[];
  criteria: CriterionResult[];
}
export interface ApplicationDetail extends ApplicationSummary {
  criteriaSetId: number | null;
  criteriaVersionNo: number | null;
  reviewDueAt: string | null;
  aiResult: AiResult | null;
}
export interface ApplicationPage {
  items: ApplicationSummary[];
  total: number;
  page: number;
  pageSize: number;
  counts: { all: number; pendingHrReview: number; interviews: number; probation: number };
}
export interface ApplicationFilters {
  q?: string;
  statusGroup?: StatusGroup;
  page?: number;
  pageSize?: number;
}
