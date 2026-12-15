// Thử việc đợt D1: task, bài nộp, đánh giá, tổng hợp, kết luận (API thật).

export type ProbationStatus = "ONGOING" | "PASSED" | "FAILED";
export type ReviewResult = "PASS" | "FAIL";
export type ConclusionResult = "PASSED" | "FAILED";

export interface AttachmentJson {
  index: number;
  file_name: string;
  size_bytes: number;
  mime_type: string;
}

export interface SubmissionJson {
  content_link: string | null;
  file_name: string | null;
  size_bytes: number | null;
  mime_type: string | null;
  note: string | null;
  submitted_at: string;
  late: boolean;
  revision: number;
  result: ReviewResult | null;
  review_comment: string | null;
  reviewed_at: string | null;
}

export interface TaskJson {
  id: number;
  title: string;
  description: string | null;
  due_at: string;
  created_at: string;
  version: number;
  attachments: AttachmentJson[];
  submission: SubmissionJson | null;
}

export interface SummaryJson {
  total: number;
  passed: number;
  failed: number;
  pending_review: number;
  not_submitted: number;
  overdue: number;
  late: number;
}

export interface ConclusionStateJson {
  opens_on: string;
  can_conclude: boolean;
  blocked_reason: string | null;
}

export interface ProbationJson {
  id: number;
  trainee_id: string;
  trainee_name: string;
  trainee_email: string;
  job_title: string;
  department_name: string;
  start_date: string;
  end_date: string;
  status: ProbationStatus;
  concluded_at: string | null;
  conclusion_note: string | null;
  version: number;
  summary: SummaryJson;
  conclusion: ConclusionStateJson;
}

export interface ProbationDetailJson extends ProbationJson {
  tasks: TaskJson[];
}

export interface Attachment {
  index: number;
  fileName: string;
  sizeBytes: number;
  mimeType: string;
}

export interface Submission {
  contentLink: string | null;
  fileName: string | null;
  sizeBytes: number | null;
  note: string | null;
  submittedAt: string;
  late: boolean;
  revision: number;
  result: ReviewResult | null;
  reviewComment: string | null;
  reviewedAt: string | null;
}

export interface ProbationTask {
  id: number;
  title: string;
  description: string | null;
  dueAt: string;
  createdAt: string;
  version: number;
  attachments: Attachment[];
  submission: Submission | null;
}

export interface ProbationSummary {
  total: number;
  passed: number;
  failed: number;
  pendingReview: number;
  notSubmitted: number;
  overdue: number;
  late: number;
}

export interface ConclusionState {
  opensOn: string;
  canConclude: boolean;
  blockedReason: string | null;
}

export interface Probation {
  id: number;
  traineeName: string;
  traineeEmail: string;
  jobTitle: string;
  departmentName: string;
  startDate: string;
  endDate: string;
  status: ProbationStatus;
  concludedAt: string | null;
  conclusionNote: string | null;
  version: number;
  summary: ProbationSummary;
  conclusion: ConclusionState;
}

export interface ProbationDetail extends Probation {
  tasks: ProbationTask[];
}

export interface TaskInput {
  title: string;
  description: string;
  /** ISO 8601 with offset, e.g. 2026-12-20T17:00:00+07:00 */
  dueAt: string;
}

export interface SubmissionInput {
  link: string;
  note: string;
  file: File | null;
  removeFile: boolean;
  /** Revision the trainee saw; null for the first submission. */
  revision: number | null;
}
