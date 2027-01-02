import { ApiError, apiBlob, apiRequest } from "@/shared/services/client";
import { describeAiUsageError } from '@/shared/utils/aiUsageError';
import type {
  InterviewDetail,
  InterviewDetailJson,
  InterviewFilters,
  InterviewPrep,
  InterviewPrepJson,
  InterviewPage,
  InterviewScope,
  InterviewSummary,
  InterviewSummaryJson,
  PrepQuestionJson,
  RescheduleSuggestion,
  ScheduleDay,
  ScheduleDayJson,
  ScheduleMonth,
  ScheduleMonthJson,
  RescheduleSuggestionJson,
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
    interviewerId: data.interviewer_id,
    startAt: data.start_at,
    endAt: data.end_at,
    status: data.status,
    meetLink: data.calendar_provider === "fake" || data.calendar_provider === "disabled" ? null : data.meet_link,
    calendarProvider: data.calendar_provider,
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
  input: { startAt: string; version: number; message?: string },
): Promise<void> {
  const message = input.message?.trim();
  await apiRequest<unknown>(`/api/v1/interviews/${interviewId}/reschedule`, {
    method: "POST",
    accessToken,
    body: { start_at: input.startAt, version: input.version, ...(message && { message }) },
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

const mapQuestion = (item: PrepQuestionJson) => ({
  question: item.question,
  lookFor: item.look_for,
  relatedCriterion: item.related_criterion ?? null,
});

function mapPrep(data: InterviewPrepJson): InterviewPrep {
  return {
    interviewId: data.interview_id,
    questions: data.questions
      ? {
          projectExperience: data.questions.project_experience.map(mapQuestion),
          skillGaps: data.questions.skill_gaps.map(mapQuestion),
          scenarios: data.questions.scenarios.map(mapQuestion),
        }
      : null,
    notes: data.notes,
    model: data.model,
    generatedAt: data.generated_at,
    version: data.version,
    canEdit: data.can_edit,
  };
}

export async function getInterviewPrep(accessToken: string, interviewId: number): Promise<InterviewPrep> {
  return mapPrep(await apiRequest<InterviewPrepJson>(`/api/v1/interviews/${interviewId}/prep`, { accessToken }));
}

/** Generates or regenerates the question set; the saved notes are kept by the backend. */
export async function generateInterviewPrep(accessToken: string, interviewId: number): Promise<InterviewPrep> {
  return mapPrep(
    await apiRequest<InterviewPrepJson>(`/api/v1/interviews/${interviewId}/prep/generate`, {
      method: "POST",
      accessToken,
    }),
  );
}

export async function saveInterviewPrepNotes(
  accessToken: string,
  interviewId: number,
  notes: string,
  version: number,
): Promise<InterviewPrep> {
  const trimmed = notes.trim();
  return mapPrep(
    await apiRequest<InterviewPrepJson>(`/api/v1/interviews/${interviewId}/prep/notes`, {
      method: "PUT",
      accessToken,
      body: { notes: trimmed || null, version },
    }),
  );
}

export function describePrepError(error: unknown): string {
  const usageMessage = describeAiUsageError(error);
  if (usageMessage !== null) return usageMessage;
  if (error instanceof ApiError) {
    if (error.code === "ai_not_configured") return "Chức năng AI chưa được cấu hình. Vui lòng liên hệ quản trị viên.";
    if (error.code === "ai_unavailable") return "Dịch vụ AI tạm thời không phản hồi. Vui lòng thử lại sau.";
    if (error.code === "ai_invalid_output") return "AI trả về bộ câu hỏi không hợp lệ. Vui lòng thử tạo lại.";
    if (error.status === 429) return "Bạn đã tạo câu hỏi quá nhiều lần. Vui lòng thử lại sau ít phút.";
    if (error.status === 409 || error.status === 422) return error.message;
    if (error.status === 403) return "Bạn không có quyền thực hiện thao tác này.";
    if (error.status === 404) return "Không tìm thấy buổi phỏng vấn.";
  }
  return "Không thể hoàn tất thao tác. Vui lòng thử lại.";
}

/** AI reads the candidate's reschedule note; the backend ranks the interviewer's free slots. */
export async function suggestReschedule(accessToken: string, interviewId: number): Promise<RescheduleSuggestion> {
  const data = await apiRequest<RescheduleSuggestionJson>(
    `/api/v1/interviews/${interviewId}/reschedule-suggestions`,
    { method: "POST", accessToken },
  );
  return {
    interviewId: data.interview_id,
    note: data.note,
    summary: data.summary,
    message: data.message,
    model: data.model,
    windows: data.windows,
    slots: data.slots.map((slot) => ({
      startAt: slot.start_at,
      endAt: slot.end_at,
      match: slot.match,
      reason: slot.reason,
    })),
  };
}

export async function getScheduleMonth(accessToken: string, interviewerId: string, month: string): Promise<ScheduleMonth> {
  const data = await apiRequest<ScheduleMonthJson>(
    `/api/v1/interviews/schedule/month${queryString({ interviewer_id: interviewerId, month })}`,
    { accessToken },
  );
  return { month: data.month, earliestDate: data.earliest_date, days: data.days };
}

export async function getScheduleDay(accessToken: string, interviewerId: string, date: string): Promise<ScheduleDay> {
  const data = await apiRequest<ScheduleDayJson>(
    `/api/v1/interviews/schedule/day${queryString({ interviewer_id: interviewerId, date })}`,
    { accessToken },
  );
  return {
    date: data.date,
    working: data.working,
    selectable: data.selectable,
    events: data.events.map((event) => ({
      startAt: event.start_at,
      endAt: event.end_at,
      kind: event.kind,
      title: event.title,
      status: event.status,
    })),
    slots: data.slots.map((slot) => ({ startAt: slot.start_at, endAt: slot.end_at })),
  };
}
