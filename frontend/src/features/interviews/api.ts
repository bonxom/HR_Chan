import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/features/auth/AuthProvider";
import { ApiError, apiRequest } from "@/shared/services/client";
import type { Interview, InterviewJson, InterviewPage, InterviewPageJson, InterviewQuery } from "./types";

export function describeInterviewError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return "Bạn không có quyền xem lịch phỏng vấn.";
    if (error.status === 422) return "Bộ lọc lịch phỏng vấn chưa hợp lệ.";
    if (error.status === 429) return "Thao tác quá nhanh. Vui lòng thử lại sau ít phút.";
  }
  return "Không tải được lịch phỏng vấn. Vui lòng thử lại.";
}

export function interviewQueryString(query: InterviewQuery): string {
  const params = new URLSearchParams();
  for (const status of query.status ?? []) params.append("status", status);
  if (query.startFrom) params.set("start_from", query.startFrom);
  if (query.startTo) params.set("start_to", query.startTo);
  if (query.order) params.set("order", query.order);
  if (query.page) params.set("page", String(query.page));
  if (query.pageSize) params.set("page_size", String(query.pageSize));
  const serialized = params.toString();
  return serialized ? `?${serialized}` : "";
}

function mapInterview(data: InterviewJson): Interview {
  return {
    id: data.id,
    applicationId: data.application_id,
    jobId: data.job_id,
    jobTitle: data.job_title,
    candidateName: data.candidate_name,
    candidateEmail: data.candidate_email,
    interviewerId: data.interviewer_id,
    interviewerName: data.interviewer_name,
    startAt: data.start_at,
    endAt: data.end_at,
    status: data.status,
    meetLink: data.meet_link,
    rescheduleNote: data.reschedule_note,
    declineReason: data.decline_reason,
    needsManualCalendarFix: data.needs_manual_calendar_fix,
    autoScheduled: data.auto_scheduled,
  };
}

export async function listInterviews(accessToken: string, query: InterviewQuery): Promise<InterviewPage> {
  const data = await apiRequest<InterviewPageJson>(`/api/v1/interviews${interviewQueryString(query)}`, {
    accessToken,
  });
  return { items: data.items.map(mapInterview), total: data.total, page: data.page, pageSize: data.page_size };
}

/** HR interview schedule; the query object is part of the cache key. */
export function useInterviews(query: InterviewQuery) {
  const { authorized } = useAuth();
  return useQuery({
    queryKey: ["interviews", query],
    queryFn: () => authorized((token) => listInterviews(token, query)),
  });
}
