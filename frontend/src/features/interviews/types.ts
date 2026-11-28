// Contract for the HR interview schedule API (`GET /api/v1/interviews`).
// Response types describe the API; they do not validate runtime JSON.

import type { InterviewStatus } from "@/shared/types/models";

export type { InterviewStatus };

export interface InterviewJson {
  id: number;
  application_id: number;
  job_id: number;
  job_title: string;
  candidate_name: string;
  candidate_email: string;
  interviewer_id: string;
  interviewer_name: string;
  start_at: string;
  end_at: string;
  status: InterviewStatus;
  meet_link: string | null;
  reschedule_note: string | null;
  decline_reason: string | null;
  needs_manual_calendar_fix: boolean;
  auto_scheduled: boolean;
}

export interface InterviewPageJson {
  items: InterviewJson[];
  total: number;
  page: number;
  page_size: number;
}

export interface Interview {
  id: number;
  applicationId: number;
  jobId: number;
  jobTitle: string;
  candidateName: string;
  candidateEmail: string;
  interviewerId: string;
  interviewerName: string;
  startAt: string;
  endAt: string;
  status: InterviewStatus;
  meetLink: string | null;
  rescheduleNote: string | null;
  declineReason: string | null;
  needsManualCalendarFix: boolean;
  autoScheduled: boolean;
}

export interface InterviewPage {
  items: Interview[];
  total: number;
  page: number;
  pageSize: number;
}

export interface InterviewQuery {
  status?: InterviewStatus[];
  /** ISO datetime with offset. */
  startFrom?: string;
  startTo?: string;
  order?: "asc" | "desc";
  page?: number;
  pageSize?: number;
}
