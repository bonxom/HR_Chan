import { apiBlob, apiRequest } from "@/shared/services/client";
import type {
  InterviewDetail,
  InterviewDetailJson,
  InterviewFilters,
  InterviewPage,
  InterviewScope,
  InterviewSummary,
  InterviewSummaryJson,
  ResultInput,
  ResultJson,
  Slot,
} from "./types";

function queryString(values: Record<string, string | number | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== "") params.set(key, String(value));
  }
  const serialized = params.toString();
  return serialized ? `?${serialized}` : "";
}

const toNumber = (value: number | string | null): number | null => (value === null ? null : Number(value));

function mapResult(data: ResultJson | null) {
  return data
    ? { outcome: data.outcome, comment: data.comment, evaluation: data.evaluation, enteredAt: data.entered_at }
    : null;
}

function mapSummary(data: InterviewSummaryJson): InterviewSummary {
  return {
    id: data.id,
    applicationId: data.application_id,
    startAt: data.start_at,
    endAt: data.end_at,
    status: data.status,
    meetLink: data.meet_link,
    candidateName: data.candidate_name,
    jobTitle: data.job_title,
    interviewerName: data.interviewer_name,
    applicationStatus: data.application_status,
    result: mapResult(data.result),
    canEnterResult: data.can_enter_result,
    rescheduleNote: data.reschedule_note,
    applicationVersion: data.application_version,
    canManage: data.can_manage,
    rescheduleDueAt: data.reschedule_due_at,
    resultDueAt: data.result_due_at,
    overdue: data.overdue,
  };
}

/** HR sees every interview; an interviewer only their own (`/mine`). */
export async function listInterviews(
  accessToken: string,
  scope: InterviewScope,
  filters: InterviewFilters,
): Promise<InterviewPage> {
  const query = queryString({
    page: filters.page,
    page_size: filters.pageSize,
    date_from: filters.dateFrom,
    date_to: filters.dateTo,
    status: filters.status,
    view: filters.view,
  });
  const path = scope === "mine" ? "/api/v1/interviews/mine" : "/api/v1/interviews";
  const data = await apiRequest<{ items: InterviewSummaryJson[]; total: number; page: number; page_size: number }>(
    `${path}${query}`,
    { accessToken },
  );
  return { items: data.items.map(mapSummary), total: data.total, page: data.page, pageSize: data.page_size };
}

export async function getInterview(accessToken: string, interviewId: number): Promise<InterviewDetail> {
  const data = await apiRequest<InterviewDetailJson>(`/api/v1/interviews/${interviewId}`, { accessToken });
  return {
    ...mapSummary(data),
    candidate: { fullName: data.candidate.full_name, email: data.candidate.email, phone: data.candidate.phone },
    aiTotalScore: toNumber(data.ai_total_score),
    criteria: data.criteria.map((item) => ({
      id: item.id,
      name: item.name,
      description: item.description,
      isMandatory: item.is_mandatory,
      weight: Number(item.weight),
      aiScore: toNumber(item.ai_score),
      aiComment: item.ai_comment,
    })),
  };
}

const CV_EXTENSIONS: Record<string, string> = {
  "application/pdf": ".pdf",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
};

export async function downloadInterviewCv(accessToken: string, interviewId: number, applicationId: number) {
  const { blob, filename } = await apiBlob(`/api/v1/interviews/${interviewId}/cv`, { accessToken });
  const mime = blob.type.split(";")[0].trim().toLowerCase();
  return { blob, filename: filename ?? `CV-hoso-${applicationId}${CV_EXTENSIONS[mime] ?? ""}` };
}

export async function enterInterviewResult(accessToken: string, interviewId: number, input: ResultInput) {
  const comment = input.comment?.trim();
  const evaluation =
    input.outcome === "NO_SHOW" || !input.evaluation
      ? undefined
      : Object.fromEntries(Object.entries(input.evaluation).map(([id, score]) => [String(id), score]));
  return apiRequest<{ application_status: string; application_version: number }>(
    `/api/v1/interviews/${interviewId}/result`,
    {
      method: "POST",
      accessToken,
      body: { outcome: input.outcome, ...(comment ? { comment } : {}), ...(evaluation ? { evaluation } : {}) },
    },
  );
}

/** Free slots of the same interviewer for rescheduling (HR only). */
export async function getRescheduleSlots(
  accessToken: string,
  interviewId: number,
  range: { dateFrom: string; dateTo: string },
): Promise<Slot[]> {
  const query = queryString({ date_from: range.dateFrom, date_to: range.dateTo });
  const data = await apiRequest<{ start_at: string; end_at: string }[]>(
    `/api/v1/interviews/${interviewId}/slots${query}`,
    { accessToken },
  );
  return data.map((slot) => ({ startAt: slot.start_at, endAt: slot.end_at }));
}

// start_at gửi nguyên chuỗi có múi giờ mà backend đã gợi ý.
export async function rescheduleInterview(
  accessToken: string,
  interviewId: number,
  input: { startAt: string; version: number },
): Promise<void> {
  await apiRequest<unknown>(`/api/v1/interviews/${interviewId}/reschedule`, {
    method: "POST",
    accessToken,
    body: { start_at: input.startAt, version: input.version },
  });
}

export async function cancelInterview(
  accessToken: string,
  interviewId: number,
  input: { reason: string; version: number },
): Promise<void> {
  await apiRequest<unknown>(`/api/v1/interviews/${interviewId}/cancel`, {
    method: "POST",
    accessToken,
    body: { reason: input.reason.trim(), version: input.version },
  });
}
