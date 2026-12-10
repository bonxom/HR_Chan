import React from "react";
import { AlertTriangle, Clock, Info, RefreshCw, TrendingUp } from "lucide-react";
import { Badge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import {
  formatAsOfVietnam,
  formatHours,
  formatPercent,
  formatRateSample,
  funnelStageLabel,
} from "./format";
import type { FunnelReport, FunnelStageKey, RateSample } from "./types";

export interface RecruitmentFunnelReportViewProps {
  report: FunnelReport | undefined;
  isLoading: boolean;
  error: Error | null;
  onRetry: () => void;
}

const STAGE_BAR_COLORS: Record<FunnelStageKey, string> = {
  SUBMITTED: "bg-slate-700",
  INVITED: "bg-emerald-700",
  ATTENDED: "bg-teal-600",
  PASSED: "bg-brand",
};

const RateInline: React.FC<{ value: string | null; sample: RateSample | undefined }> = ({
  value,
  sample,
}) => {
  const isEmpty = value === null || value === undefined;
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <strong className="text-ink tabular-nums">{formatPercent(value)}</strong>
      <span className="text-ink-subtle tabular-nums">({formatRateSample(sample)})</span>
      {!isEmpty && sample?.is_small_sample && (
        <Badge variant="warning" size="sm">
          Mẫu nhỏ
        </Badge>
      )}
    </span>
  );
};

export const RecruitmentFunnelReportView: React.FC<RecruitmentFunnelReportViewProps> = ({
  report,
  isLoading,
  error,
  onRetry,
}) => {
  if (isLoading) {
    return (
      <Card>
        <div role="status" className="flex items-center justify-center py-12 text-sm text-ink-muted">
          Đang tải báo cáo phễu tuyển dụng…
        </div>
      </Card>
    );
  }

  if (error) {
    return (
      <Card>
        <div role="alert" className="flex flex-col items-center gap-3 py-10 text-center">
          <p className="text-sm font-medium text-danger-ink">
            {error.message || "Không thể tải báo cáo phễu tuyển dụng."}
          </p>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={onRetry}
            leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
          >
            Thử lại
          </Button>
        </div>
      </Card>
    );
  }

  if (!report || report.summary.total_applications === 0) {
    return (
      <Card>
        <div
          data-testid="funnel-empty-state"
          className="flex flex-col items-center gap-2 py-12 text-center"
        >
          <TrendingUp className="h-8 w-8 text-ink-subtle/60" />
          <p className="text-sm font-semibold text-ink">Chưa có hồ sơ trong khoảng lọc</p>
          <p className="text-xs text-ink-subtle">
            Thử mở rộng khoảng thời gian hoặc thay đổi bộ lọc phòng ban / tin tuyển dụng.
          </p>
        </div>
      </Card>
    );
  }

  const { summary, stages, dropoffs, by_job } = report;
  const maxStage = Math.max(summary.total_applications, 1);

  const dropoffItems = [
    {
      label: "Đang chờ sàng lọc / HR duyệt (chưa từng mời PV)",
      count: dropoffs.pending_review_count,
      tone: "bg-slate-50 border-slate-200",
    },
    {
      label: "Bị từ chối ở vòng sàng lọc",
      count: dropoffs.rejected_at_screening_count,
      tone: "bg-rose-50/70 border-rose-200",
    },
    {
      label: "Quay lại HR duyệt sau khi đã từng mời PV",
      count: dropoffs.returned_to_review_count,
      tone: "bg-amber-50/70 border-amber-200",
    },
    {
      label: "Bị từ chối sau khi đã từng mời PV",
      count: dropoffs.rejected_after_invitation_count,
      tone: "bg-rose-50/70 border-rose-200",
    },
    {
      label: "Đang chờ phỏng vấn / chờ kết quả PV",
      count: dropoffs.awaiting_interview_or_result_count,
      tone: "bg-sky-50/70 border-sky-200",
    },
    {
      label: "Ứng viên từ chối lời mời PV",
      count: dropoffs.candidate_declined_count,
      tone: "bg-orange-50/70 border-orange-200",
    },
    {
      label: "Ứng viên không phản hồi trong thời hạn",
      count: dropoffs.candidate_no_response_count,
      tone: "bg-orange-50/70 border-orange-200",
    },
    {
      label: "Ứng viên vắng mặt (No-show)",
      count: dropoffs.interview_no_show_count,
      tone: "bg-red-50/70 border-red-200",
    },
    {
      label: "Không đạt phỏng vấn (FAIL)",
      count: dropoffs.interview_failed_count,
      tone: "bg-red-50/70 border-red-200",
    },
    {
      label: "Chưa xác định kết quả PV",
      count: dropoffs.interview_outcome_unknown_count,
      tone: "bg-slate-100 border-slate-300",
    },
  ];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-subtle">
        <span className="inline-flex items-center gap-1.5">
          <Clock className="h-3.5 w-3.5" />
          Dữ liệu tính đến: <strong className="text-ink">{formatAsOfVietnam(report.as_of)}</strong>
        </span>
        <span>
          Mốc <strong>Được mời phỏng vấn</strong> đếm mọi hồ sơ{" "}
          <strong>đã từng có lời mời PV</strong> (bao gồm lịch đã hủy).
        </span>
      </div>

      {summary.is_small_sample && (
        <div
          data-testid="funnel-small-sample-banner"
          className="flex items-start gap-2.5 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-900"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <div>
            <strong>Cảnh báo cỡ mẫu nhỏ:</strong> Quần thể hiện tại chỉ có{" "}
            <strong>{summary.total_applications}</strong> hồ sơ (&lt; 10). Tỷ lệ chuyển đổi có thể
            biến động lớn.
          </div>
        </div>
      )}

      {/* KPI Strip */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-5">
        <Card className="p-4">
          <p className="text-xs text-ink-subtle">Đã nộp (OTP)</p>
          <p className="mt-1 text-2xl font-extrabold text-ink tabular-nums">
            {summary.total_applications}
          </p>
        </Card>
        <Card className="p-4">
          <p className="text-xs text-ink-subtle">Đã từng được mời PV</p>
          <p className="mt-1 text-2xl font-extrabold text-emerald-700 tabular-nums">
            {summary.invited_count}
          </p>
        </Card>
        <Card className="p-4">
          <p className="text-xs text-ink-subtle">Tham gia PV</p>
          <p className="mt-1 text-2xl font-extrabold text-teal-700 tabular-nums">
            {summary.attended_count}
          </p>
        </Card>
        <Card className="p-4">
          <p className="text-xs text-ink-subtle">Đạt PV</p>
          <p className="mt-1 text-2xl font-extrabold text-brand tabular-nums">
            {summary.passed_count}
          </p>
        </Card>
        <Card className="col-span-2 p-4 lg:col-span-1">
          <p className="text-xs text-ink-subtle">TB nộp → mời PV đầu tiên</p>
          <p className="mt-1 text-xl font-extrabold text-ink tabular-nums">
            {formatHours(summary.avg_submit_to_invite_hours)}
          </p>
        </Card>
      </div>

      {/* 4-Stage Visual Funnel */}
      <Card className="space-y-4">
        <div data-testid="funnel-stages-card" className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <TrendingUp className="h-4 w-4 text-brand" />
              <h3 className="text-sm font-bold text-ink">
                Phễu chuyển đổi tuyển dụng (4 giai đoạn đã triển khai)
              </h3>
            </div>
            <span className="text-xs text-ink-subtle">
              Cột mốc tính đến thời điểm quan sát; mỗi hồ sơ chỉ đếm 1 lần.
            </span>
          </div>

          <div className="space-y-3">
            {stages.map((stage, idx) => {
              const barWidth = Math.round((stage.count / maxStage) * 100);
              return (
                <div key={stage.key} className="space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                    <span className="font-semibold text-ink">
                      {idx + 1}. {funnelStageLabel(stage.key)}{" "}
                      <span className="font-bold text-brand tabular-nums">({stage.count})</span>
                    </span>
                    <div className="flex flex-wrap items-center gap-3">
                      <span>
                        Từ bước trước:{" "}
                        <RateInline
                          value={stage.conversion_from_previous_pct}
                          sample={stage.rate_samples.conversion_from_previous_pct}
                        />
                      </span>
                      <span>
                        Tích lũy từ nộp:{" "}
                        <RateInline
                          value={stage.conversion_from_submitted_pct}
                          sample={stage.rate_samples.conversion_from_submitted_pct}
                        />
                      </span>
                    </div>
                  </div>
                  <div className="h-3.5 w-full overflow-hidden rounded-full bg-slate-100">
                    <div
                      className={`h-full rounded-full transition-all ${STAGE_BAR_COLORS[stage.key]}`}
                      style={{ width: `${stage.count > 0 ? Math.max(barWidth, 2) : 0}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>

          {!summary.probation_stage_available && (
            <div className="flex items-start gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-xs text-ink-muted">
              <Info className="mt-0.5 h-4 w-4 shrink-0 text-ink-subtle" />
              <span>
                <strong>Giai đoạn Thử việc chưa triển khai:</strong> Các mốc Nhận offer thử việc,
                Cấp tài khoản và Đạt thử việc thuộc Nhóm 4 và chưa có dữ liệu thật trong hệ thống.
              </span>
            </div>
          )}
        </div>
      </Card>

      {/* Drop-off & In-Progress Breakdown */}
      <Card className="space-y-4">
        <div>
          <h3 className="text-sm font-bold text-ink">
            Phân tích rời phễu &amp; đang xử lý (tình trạng hiện tại)
          </h3>
          <p className="mt-0.5 text-xs text-ink-subtle">
            10 nhóm loại trừ lẫn nhau: tổng 10 nhóm + số hồ sơ Đạt PV ({summary.passed_count}) bằng
            đúng tổng hồ sơ đã nộp ({summary.total_applications}).
          </p>
        </div>

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          {dropoffItems.map((item) => (
            <div
              key={item.label}
              className={`flex items-center justify-between gap-2 rounded-xl border px-3.5 py-3 text-xs ${item.tone}`}
            >
              <span className="font-medium text-ink">{item.label}</span>
              <span className="shrink-0 text-base font-extrabold text-ink tabular-nums">
                {item.count}
              </span>
            </div>
          ))}
        </div>
      </Card>

      {/* Per-Job Funnel Table */}
      <Card className="space-y-4">
        <h3 className="text-sm font-bold text-ink">Phễu tuyển dụng theo tin tuyển dụng</h3>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[720px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-line text-[11px] uppercase tracking-wide text-ink-subtle">
                <th className="py-2 pr-3">Tin tuyển dụng</th>
                <th className="px-2 py-2">Phòng ban</th>
                <th className="px-2 py-2 text-right">Đã nộp</th>
                <th className="px-2 py-2 text-right">Đã từng mời PV</th>
                <th className="px-2 py-2 text-right">Tham gia PV</th>
                <th className="px-2 py-2 text-right">Đạt PV</th>
                <th className="px-2 py-2">Tỷ lệ mời PV</th>
                <th className="px-2 py-2">Tỷ lệ Đạt PV</th>
                <th className="py-2 pl-2">Tỷ lệ Đạt tổng</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {by_job.map((row) => (
                <tr key={row.job_id} className="hover:bg-slate-50/70">
                  <td className="py-2.5 pr-3 font-semibold text-ink">{row.job_title}</td>
                  <td className="px-2 py-2.5 text-ink-muted">{row.department_name}</td>
                  <td className="px-2 py-2.5 text-right font-bold tabular-nums">
                    {row.submitted_count}
                  </td>
                  <td className="px-2 py-2.5 text-right tabular-nums">{row.invited_count}</td>
                  <td className="px-2 py-2.5 text-right tabular-nums">{row.attended_count}</td>
                  <td className="px-2 py-2.5 text-right font-semibold text-brand tabular-nums">
                    {row.passed_count}
                  </td>
                  <td className="px-2 py-2.5">
                    <RateInline value={row.invite_rate} sample={row.rate_samples.invite_rate} />
                  </td>
                  <td className="px-2 py-2.5">
                    <RateInline
                      value={row.interview_pass_rate}
                      sample={row.rate_samples.interview_pass_rate}
                    />
                  </td>
                  <td className="py-2.5 pl-2">
                    <RateInline
                      value={row.overall_pass_rate}
                      sample={row.rate_samples.overall_pass_rate}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </div>
  );
};
