// Contracts for `/api/v1/interviews`. Response types describe the API; they do not validate JSON.
import type { ApplicationStatus } from "@/shared/types/models";

export type InterviewStatus = "SCHEDULED" | "CONFIRMED" | "RESCHEDULE_REQUESTED" | "CANCELLED" | "COMPLETED";
export type Outcome = "PASS" | "FAIL" | "NO_SHOW";
type Decimal = number | string;

export interface ResultJson {
  outcome: Outcome;
  comment: string | null;
  evaluation: Record<string, number> | null;
  entered_by: string;
  entered_at: string;
}

export interface InterviewSummaryJson {
  id: number;
  application_id: number;
  start_at: string;
  end_at: string;
  status: InterviewStatus;
  meet_link: string | null;
  calendar_provider?: "google" | "mcp" | "fake" | "disabled";
  candidate_name: string;
  job_title: string;
  interviewer_id: string;
  interviewer_name: string;
  application_status: ApplicationStatus;
  result: ResultJson | null;
  can_enter_result: boolean;
  reschedule_note: string | null;
  application_version: number;
  /** HR may reschedule or cancel (never true on `/mine`). */
  can_manage: boolean;
  reschedule_due_at: string | null;
  result_due_at: string | null;
  overdue: boolean;
}

export interface InterviewDetailJson extends InterviewSummaryJson {
  candidate: { full_name: string; email: string; phone: string | null };
  ai_total_score: Decimal | null;
  criteria: {
    id: number;
    name: string;
    description: string;
    is_mandatory: boolean;
    weight: Decimal;
    ai_score: Decimal | null;
    ai_comment: string | null;
  }[];
}

export interface InterviewResult {
  outcome: Outcome;
  comment: string | null;
  evaluation: Record<string, number> | null;
  enteredAt: string;
}

export interface InterviewSummary {
  interviewerId: string;
  id: number;
  applicationId: number;
  startAt: string;
  endAt: string;
  status: InterviewStatus;
  meetLink: string | null;
  calendarProvider?: "google" | "mcp" | "fake" | "disabled";
  candidateName: string;
  jobTitle: string;
  interviewerName: string;
  applicationStatus: ApplicationStatus;
  result: InterviewResult | null;
  canEnterResult: boolean;
  rescheduleNote: string | null;
  applicationVersion: number;
  canManage: boolean;
  rescheduleDueAt: string | null;
  resultDueAt: string | null;
  overdue: boolean;
}

export interface InterviewCriterion {
  id: number;
  name: string;
  description: string;
  isMandatory: boolean;
  weight: number;
  aiScore: number | null;
  aiComment: string | null;
}

export interface InterviewDetail extends InterviewSummary {
  candidate: { fullName: string; email: string; phone: string | null };
  aiTotalScore: number | null;
  criteria: InterviewCriterion[];
}

export interface InterviewPage {
  items: InterviewSummary[];
  total: number;
  page: number;
  pageSize: number;
}

export type InterviewScope = "all" | "mine";
/** Server-side view: upcoming, ready to grade, or graded; omitted = all. */
export type InterviewView = "upcoming" | "to_grade" | "graded" | "overdue" | "reschedule";

export interface InterviewFilters {
  page: number;
  pageSize: number;
  dateFrom?: string;
  dateTo?: string;
  status?: InterviewStatus;
  view?: InterviewView;
}

export interface ResultInput {
  outcome: Outcome;
  comment?: string;
  /** criterion id → 1..5; omitted for NO_SHOW. */
  evaluation?: Record<number, number>;
}

export interface Slot {
  startAt: string;
  endAt: string;
}

/** Interview prep (AI question set and the interviewer's notes) as the API returns it. */
export interface PrepQuestionJson {
  question: string;
  look_for: string;
  related_criterion: string | null;
}

export interface InterviewPrepJson {
  interview_id: number;
  questions: {
    project_experience: PrepQuestionJson[];
    skill_gaps: PrepQuestionJson[];
    scenarios: PrepQuestionJson[];
  } | null;
  notes: string | null;
  model: string | null;
  generated_at: string | null;
  version: number;
  can_edit: boolean;
}

export interface PrepQuestion {
  question: string;
  lookFor: string;
  relatedCriterion: string | null;
}

export interface InterviewPrep {
  interviewId: number;
  questions: { projectExperience: PrepQuestion[]; skillGaps: PrepQuestion[]; scenarios: PrepQuestion[] } | null;
  notes: string | null;
  model: string | null;
  generatedAt: string | null;
  /** 0 means nothing has been saved for this interview yet. */
  version: number;
  canEdit: boolean;
}

export type SlotMatch = "preferred" | "neutral" | "fallback";

export interface RescheduleWindow {
  date: string;
  start: string | null;
  end: string | null;
  kind: "available" | "unavailable";
}

export interface RescheduleSuggestionJson {
  interview_id: number;
  note: string;
  summary: string;
  message: string;
  model: string;
  windows: RescheduleWindow[];
  slots: { start_at: string; end_at: string; match: SlotMatch; reason: string }[];
}

/** AI reading of a reschedule note plus up to 3 ranked free slots; nothing is stored. */
export interface RescheduleSuggestion {
  interviewId: number;
  note: string;
  summary: string;
  message: string;
  model: string;
  windows: RescheduleWindow[];
  slots: { startAt: string; endAt: string; match: SlotMatch; reason: string }[];
}

/** Month overview of an interviewer's calendar for the schedule picker. */
export interface ScheduleMonthJson {
  month: string;
  earliest_date: string;
  days: { date: string; working: boolean; selectable: boolean; events: number }[];
}

export interface ScheduleMonth {
  month: string;
  earliestDate: string;
  days: { date: string; working: boolean; selectable: boolean; events: number }[];
}

export interface ScheduleDayJson {
  date: string;
  working: boolean;
  selectable: boolean;
  events: { start_at: string; end_at: string; kind: "interview" | "busy"; title: string; status: string | null }[];
  slots: { start_at: string; end_at: string }[];
}

export interface ScheduleDay {
  date: string;
  working: boolean;
  selectable: boolean;
  events: { startAt: string; endAt: string; kind: "interview" | "busy"; title: string; status: string | null }[];
  slots: { startAt: string; endAt: string }[];
}
