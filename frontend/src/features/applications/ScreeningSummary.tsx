import { RecommendationBadge } from './RecommendationBadge';
import type { ApplicationSummary, ReasonCode } from './types';

const reasons: Record<ReasonCode, string> = {
  llm_not_configured: 'Chưa cấu hình dịch vụ AI.',
  cv_unavailable: 'Không thể truy cập hoặc xác minh tệp CV.',
  cv_unreadable: 'Không thể đọc nội dung CV.',
  cv_too_long: 'CV vượt giới hạn xử lý AI.',
  criteria_unavailable: 'Không tìm thấy bộ tiêu chí đã lưu.',
  criteria_invalid: 'Cấu hình bộ tiêu chí không hợp lệ.',
  mandatory_threshold_missing: 'Chưa cấu hình ngưỡng cho tiêu chí bắt buộc.',
  invalid_ai_output: 'Kết quả AI không hợp lệ.',
  unverified_evidence: 'Không thể xác minh bằng chứng trong CV.',
  provider_rejected: 'Dịch vụ AI từ chối xử lý.',
  provider_unavailable: 'Dịch vụ AI tạm thời không khả dụng.',
  attempts_exhausted: 'Đã hết số lần thử xử lý AI.',
  threshold_met: 'Đạt ngưỡng điểm và các tiêu chí bắt buộc.',
  mandatory_not_met: 'Chưa đạt tiêu chí bắt buộc.',
  below_threshold: 'Điểm chưa đạt ngưỡng của vị trí.',
  low_score: 'Điểm thấp hơn ngưỡng của vị trí trên 10 điểm.',
};
// Values have already been rounded once by the backend; do not round comparisons in the UI.
export const formatScore = (value: number): string => String(value);
export function ScreeningSummary({
  application,
  reasonCodes = [],
}: {
  application: ApplicationSummary;
  reasonCodes?: ReasonCode[];
}) {
  const pending = application.aiStatus === 'PENDING';
  const failed = application.aiStatus === 'FAILED' || application.aiStatus === 'NEEDS_REVIEW';
  const codes = [
    ...new Set([
      ...reasonCodes,
      ...(application.aiFailureReason ? [application.aiFailureReason] : []),
    ]),
  ];
  return (
    <div className="space-y-1.5 text-xs">
      {pending ? (
        <p className="text-slate-500">Đang chấm điểm</p>
      ) : (
        <>
          {application.recommendation && (
            <RecommendationBadge recommendation={application.recommendation} />
          )}
          {application.aiTotalScore !== null && (
            <p className="text-sm font-extrabold text-slate-900">
              {formatScore(application.aiTotalScore)} / 100
            </p>
          )}
          {!application.recommendation && !failed && (
            <p className="text-slate-500">Chưa có kết quả AI</p>
          )}
          {failed && !application.recommendation && (
            <RecommendationBadge recommendation="REVIEW_REQUIRED" />
          )}
          {failed && codes.length === 0 && (
            <p className="text-slate-600">Kết quả AI không khả dụng. Cần HR đánh giá.</p>
          )}
        </>
      )}
      {application.jobThreshold !== null && (
        <p className="text-slate-500">Ngưỡng {formatScore(application.jobThreshold)}</p>
      )}
      {codes.map((code) => (
        <p key={code} className="text-slate-600">
          {reasons[code] ?? 'Cần HR đánh giá kết quả AI.'}
        </p>
      ))}
    </div>
  );
}
