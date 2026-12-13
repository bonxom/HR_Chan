import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/features/auth/AuthProvider";
import { getApplicationCounts } from "./api";
import type { AiScoreStatus, ApplicationCounts, ApplicationStatus, ApplicationSummary } from "./types";

const INTERVIEWING: ApplicationStatus[] = ["INTERVIEW_INVITED", "INTERVIEW_CONFIRMED", "AWAITING_INTERVIEW_RESULT"];

/** Counts per status (one request), shared by the pipeline cards and the HR overview. */
/** Hồ sơ đang chấm điểm đổi trạng thái ở worker, nên tự tải lại tới khi chấm xong. */
export const SCORING_POLL_MS = 5_000;

export function useApplicationCounts() {
  const { authorized } = useAuth();
  return useQuery({
    queryKey: ["applications", "counts"],
    queryFn: () => authorized((token) => getApplicationCounts(token)),
    // Luôn lấy số mới khi mở màn hình để thẻ đếm khớp với danh sách vừa tải.
    refetchOnMount: "always",
    refetchInterval: (query) => ((query.state.data?.byStatus.SCORING ?? 0) > 0 ? SCORING_POLL_MS : false),
  });
}

export function countOf(counts: ApplicationCounts, statuses: ApplicationStatus[]): number {
  return statuses.reduce((sum, status) => sum + (counts.byStatus[status] ?? 0), 0);
}

/** Invited, confirmed or awaiting the interview result. */
export const interviewingCount = (counts: ApplicationCounts) => countOf(counts, INTERVIEWING);

const AI_STATUS_LABELS: Record<Exclude<AiScoreStatus, "SCORED">, string> = {
  PENDING: "Đang chấm điểm",
  NEEDS_REVIEW: "AI không chấm được",
  FAILED: "Lỗi chấm điểm",
};

/** Pending review whose working-day deadline has passed. */
export function isOverdue(application: Pick<ApplicationSummary, "status" | "reviewDueAt">, now = Date.now()) {
  if (application.status !== "PENDING_HR_REVIEW" || !application.reviewDueAt) return false;
  const due = new Date(application.reviewDueAt).getTime();
  return !Number.isNaN(due) && due < now;
}

/** Total AI score, or a label when there is none (never shows a fake 0). */
export function ScoreCell({ application }: { application: Pick<ApplicationSummary, "aiTotalScore" | "aiStatus" | "aiBudgetWaitingSince" | "aiTemporarilyUnavailable"> }) {
  if (application.aiStatus === 'PENDING' && application.aiTemporarilyUnavailable) {
    return <span className="text-xs font-semibold text-slate-500">AI tạm thời chưa sẵn sàng</span>;
  }
  if (application.aiStatus === 'PENDING' && application.aiBudgetWaitingSince) {
    return <span className="text-xs font-semibold text-amber-700">Chờ ngân sách AI</span>;
  }
  if (application.aiTotalScore === null) {
    const label = application.aiStatus === "SCORED" ? "Chưa có điểm" : AI_STATUS_LABELS[application.aiStatus];
    return <span className="text-xs font-semibold text-slate-500">{label}</span>;
  }
  return (
    <span className="font-extrabold text-sm px-2.5 py-1 rounded-md border bg-slate-50 text-slate-800 border-slate-200">
      {application.aiTotalScore}/100
    </span>
  );
}

/** score × weight / 100 rounded half-up to one decimal ("34.7" for 99 × 35). */
export function contribution(score: number, weight: number): string {
  return (Math.round((score * weight) / 10 + 1e-9) / 10).toFixed(1);
}

const AI_REASON_LABELS: Record<string, string> = {
  llm_not_configured: "Chưa cấu hình dịch vụ AI.",
  cv_unavailable: "Không thể truy cập hoặc xác minh tệp CV.",
  cv_unreadable: "Không thể đọc nội dung CV.",
  cv_too_long: "CV vượt giới hạn xử lý AI.",
  criteria_unavailable: "Không tìm thấy bộ tiêu chí đã lưu.",
  criteria_invalid: "Cấu hình bộ tiêu chí không hợp lệ.",
  mandatory_threshold_missing: "Chưa cấu hình điểm sàn cho tiêu chí bắt buộc.",
  invalid_ai_output: "Kết quả AI không hợp lệ.",
  unverified_evidence: "Không thể xác minh bằng chứng trong CV.",
  provider_rejected: "Dịch vụ AI từ chối xử lý.",
  provider_unavailable: "Dịch vụ AI tạm thời không khả dụng.",
  attempts_exhausted: "Đã hết số lần thử xử lý AI.",
  threshold_met: "Đạt ngưỡng điểm và các tiêu chí bắt buộc.",
  mandatory_not_met: "Chưa đạt tiêu chí bắt buộc.",
  below_threshold: "Điểm chưa đạt ngưỡng của vị trí.",
  low_score: "Điểm thấp hơn ngưỡng của vị trí trên 10 điểm.",
};

export function aiReasonLabel(code: string): string | null {
  return AI_REASON_LABELS[code] ?? null;
}
