// Contracts for the HR application review API (`/api/v1/applications`).
// Response types describe the API; they do not validate runtime JSON.
// Review responses are plain dicts, so decimals arrive as JSON numbers; accept strings too.

import type { ApplicationStatus } from "@/shared/types/models";

export type { ApplicationStatus };
export type AiScoreStatus = "PENDING" | "SCORED" | "NEEDS_REVIEW" | "FAILED";
export type Recommendation = "INVITE_RECOMMENDED" | "CONSIDER" | "LOW_SCORE" | "REVIEW_REQUIRED";
export type RejectReason =
  | "NOT_QUALIFIED"
  | "SKILL_MISMATCH"
  | "INSUFFICIENT_EXPERIENCE"
  | "POSITION_FILLED"
  | "OTHER";

type Decimal = number | string;

export interface ApplicationSummaryJson {
  id: number;
  job_id: number;
  job_title: string;
  full_name: string;
  email: string;
  submitted_at: string;
  status: ApplicationStatus;
  ai_status: AiScoreStatus;
  ai_budget_waiting_since?: string | null;
  ai_temporarily_unavailable?: boolean;
  ai_total_score: Decimal | null;
  job_threshold?: Decimal | null;
  recommendation?: Recommendation | null;
  review_due_at: string | null;
  email_issue: string | null;
  version: number;
}

export interface ApplicationPageJson {
  items: ApplicationSummaryJson[];
  total: number;
  page: number;
  page_size: number;
}

export interface CriterionScoreJson {
  criterion_id: number;
  name: string;
  is_mandatory: boolean;
  score: Decimal;
  weight_snapshot: Decimal;
  ai_comment: string | null;
  evidence_quote?: string | null;
  // Present only on mandatory criteria.
  min_score?: Decimal | null;
  meets_mandatory?: boolean | null;
}

export interface StatusChangeJson {
  at: string;
  actor_id: string | null;
  before?: ApplicationStatus | null;
  after?: ApplicationStatus | null;
}

export interface ApplicationDetailJson extends ApplicationSummaryJson {
  candidate: { id: number; full_name: string; email: string; phone: string | null };
  criteria_set_id: number | null;
  criteria_version_no?: number | null;
  ai_failure_reason: string | null;
  ai_model?: string | null;
  ai_scored_at?: string | null;
  ai_reason_codes?: string[];
  hr_note: string | null;
  cv_mime_type?: string | null;
  scores: CriterionScoreJson[];
  status_history: StatusChangeJson[];
  interview: { id: number; status: string; needs_manual_calendar_fix: boolean } | null;
  probation_offer?: ProbationOfferJson | null;
}

/** PENDING, ACCEPTED, DECLINED, EXPIRED or INVALIDATED (state of the response link). */
export interface ProbationOfferJson {
  id: number;
  start_date: string;
  duration_days: number;
  location: string;
  manager_id: string;
  manager_name: string | null;
  created_at: string;
  expires_at: string | null;
  response_state: string;
  decline_reason: string | null;
}

export interface ProbationOffer {
  startDate: string;
  durationDays: number;
  location: string;
  managerName: string | null;
  expiresAt: string | null;
  responseState: string;
  declineReason: string | null;
}

export interface OfferOptionsJson {
  managers: { id: string; full_name: string }[];
  earliest_start_date: string;
  default_location: string;
}

export interface OfferOptions {
  managers: { id: string; fullName: string }[];
  earliestStartDate: string;
  defaultLocation: string;
}

export interface OfferInput {
  startDate: string;
  durationDays: number;
  location: string;
  managerId: string;
  version: number;
}

export interface InterviewSlotJson {
  start_at: string;
  end_at: string;
}

export interface ApplicationSummary {
  id: number;
  jobId: number;
  jobTitle: string;
  fullName: string;
  email: string;
  submittedAt: string;
  status: ApplicationStatus;
  aiStatus: AiScoreStatus;
  aiBudgetWaitingSince?: string | null;
  aiTemporarilyUnavailable?: boolean;
  aiTotalScore: number | null;
  jobThreshold?: number | null;
  recommendation?: Recommendation | null;
  reviewDueAt: string | null;
  emailIssue: string | null;
  version: number;
}

export interface ApplicationPage {
  items: ApplicationSummary[];
  total: number;
  page: number;
  pageSize: number;
}

export interface CriterionScore {
  criterionId: number;
  name: string;
  isMandatory: boolean;
  score: number;
  weight: number;
  aiComment: string | null;
  evidenceQuote?: string | null;
  /** Mandatory criteria only; undefined for optional ones. */
  minScore?: number | null;
  meetsMandatory?: boolean | null;
}

export interface StatusChange {
  at: string;
  actorId: string | null;
  before: ApplicationStatus | null;
  after: ApplicationStatus | null;
}

export interface ApplicationDetail extends ApplicationSummary {
  candidate: { id: number; fullName: string; email: string; phone: string | null };
  criteriaVersionNo?: number | null;
  aiFailureReason: string | null;
  aiModel?: string | null;
  aiScoredAt?: string | null;
  aiReasonCodes?: string[];
  hrNote: string | null;
  cvMimeType?: string | null;
  scores: CriterionScore[];
  statusHistory: StatusChange[];
  interview: { id: number; status: string; needsManualCalendarFix: boolean } | null;
  probationOffer: ProbationOffer | null;
}

export interface ApplicationListFilters {
  page: number;
  pageSize: number;
  q?: string;
  /** Undefined means all statuses. */
  status?: ApplicationStatus;
  jobId?: number;
  sort?: "submitted_at" | "ai_total_score" | "review_due_at";
  order?: "asc" | "desc";
}

export interface ApplicationCountsJson {
  total: number;
  overdue: number;
  by_status: Partial<Record<ApplicationStatus, number>>;
}

export interface ApplicationCounts {
  total: number;
  overdue: number;
  byStatus: Partial<Record<ApplicationStatus, number>>;
}

export interface InterviewSlot {
  startAt: string;
  endAt: string;
}

export interface SlotQuery {
  dateFrom: string;
  dateTo: string;
  interviewerId?: string;
}

export interface RejectInput {
  reasonCode: RejectReason;
  reasonText?: string;
  version: number;
}

export interface InviteInput {
  startAt: string;
  version: number;
  interviewerId?: string;
}

export interface CvDownload {
  blob: Blob;
  filename: string;
}

export interface CvPreviewJson {
  filename: string;
  mime_type: string;
  text: string;
  is_truncated: boolean;
}

export interface CvPreview {
  filename: string;
  mimeType: string;
  text: string;
  isTruncated: boolean;
}

/** AI comparison of 2–5 pending applications of one posting (nothing is stored). */
export interface ComparisonJson {
  job_id: number;
  job_title: string;
  model: string;
  generated_at: string;
  summary: string;
  candidates: {
    application_id: number;
    full_name: string;
    label: string;
    rank: number;
    rank_reason: string;
    ai_total_score: number | string | null;
    recommendation: Recommendation | null;
    mandatory: { name: string; score: number | string; min_score: number | string | null; met: boolean | null }[];
    strengths: string[];
    weaknesses: string[];
    mandatory_assessment: string;
  }[];
}

export interface MandatoryResult {
  name: string;
  score: number | null;
  minScore: number | null;
  met: boolean | null;
}

export interface ComparedCandidate {
  applicationId: number;
  fullName: string;
  label: string;
  rank: number;
  rankReason: string;
  aiTotalScore: number | null;
  recommendation: Recommendation | null;
  mandatory: MandatoryResult[];
  strengths: string[];
  weaknesses: string[];
  mandatoryAssessment: string;
}

export interface CandidateComparison {
  jobId: number;
  jobTitle: string;
  model: string;
  generatedAt: string;
  summary: string;
  /** Sorted by the suggested rank (1 = invite first). */
  candidates: ComparedCandidate[];
}
