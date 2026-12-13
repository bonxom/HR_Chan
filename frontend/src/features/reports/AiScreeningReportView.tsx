import React from "react";
import { AlertTriangle, BarChart3, Clock, RefreshCw, Sparkles } from "lucide-react";
import { Badge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import {
  formatAsOfVietnam,
  formatHours,
  formatPercent,
  formatRateSample,
  formatScore,
  recommendationLabel,
} from "./format";
import type { AiScreeningReport, BreakdownGroupBy, RateSample } from "./types";

export interface AiScreeningReportViewProps {
  report: AiScreeningReport | undefined;
  isLoading: boolean;
  error: Error | null;
  canGroupByCriteriaVersion: boolean;
  groupBy: BreakdownGroupBy;
  onGroupByChange: (next: BreakdownGroupBy) => void;
  onRetry: () => void;
}

const RateMetricInline: React.FC<{
  value: string | null;
  sample: RateSample | undefined;
  emphasis?: "lg" | "sm";
}> = ({ value, sample, emphasis = "sm" }) => {
  const isEmpty = value === null || value === undefined;
  return (
    <div className="inline-flex flex-wrap items-center gap-1.5">
      <span
        className={
          emphasis === "lg"
            ? "text-xl font-extrabold text-ink"
            : "font-semibold text-ink tabular-nums"
        }
      >
        {formatPercent(value)}
      </span>
      <span className="text-xs text-ink-subtle tabular-nums">
        ({formatRateSample(sample)})
      </span>
      {!isEmpty && sample?.is_small_sample && (
        <Badge variant="warning" size="sm">
          Mẫu nhỏ
        </Badge>
      )}
    </div>
  );
};

export const AiScreeningReportView: React.FC<AiScreeningReportViewProps> = ({
  report,
  isLoading,
  error,
  canGroupByCriteriaVersion,
  groupBy,
  onGroupByChange,
  onRetry,
}) => {
  if (isLoading) {
    return (
      <Card>
        <div role="status" className="flex items-center justify-center py-12 text-sm text-ink-muted">
          Đang tải báo cáo hiệu quả chấm điểm AI…
        </div>
      </Card>
    );
  }

  if (error) {
    return (
      <Card>
        <div role="alert" className="flex flex-col items-center gap-3 py-10 text-center">
          <p className="text-sm font-medium text-danger-ink">
            {error.message || "Không thể tải báo cáo hiệu quả chấm điểm AI."}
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
          data-testid="ai-empty-state"
          className="flex flex-col items-center gap-2 py-12 text-center"
        >
          <Sparkles className="h-8 w-8 text-ink-subtle/60" />
          <p className="text-sm font-semibold text-ink">Chưa có hồ sơ trong khoảng lọc</p>
          <p className="text-xs text-ink-subtle">
            Thử mở rộng khoảng thời gian hoặc thay đổi bộ lọc phòng ban / tin tuyển dụng.
          </p>
        </div>
      </Card>
    );
  }

  const { summary, score_distribution, recommendation_cohorts, breakdown } = report;
  const maxBucketCount = Math.max(...score_distribution.map((b) => b.count), 1);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-ink-subtle">
        <span className="inline-flex items-center gap-1.5">
          <Clock className="h-3.5 w-3.5" />
          Dữ liệu tính đến: <strong className="text-ink">{formatAsOfVietnam(report.as_of)}</strong>
        </span>
        <span>
          Độ tương đồng AI ↔ HR dựa trên <strong>quyết định HR hiện tại</strong>; thời gian mời PV
          tính theo mốc mời đầu tiên.
        </span>
      </div>

      {summary.is_small_sample && (
        <div
          data-testid="ai-small-sample-banner"
          className="flex items-start gap-2.5 rounded-xl border border-amber-300 bg-amber-50 px-4 py-3 text-xs text-amber-900"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
          <div>
            <strong>Cảnh báo cỡ mẫu nhỏ:</strong> Quần thể hiện tại chỉ có{" "}
            <strong>{summary.total_applications}</strong> hồ sơ (&lt; 10). Các tỷ lệ thống kê có thể
            biến động lớn.
          </div>
        </div>
      )}

      {/* KPI Cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        <Card className="space-y-2 p-4">
          <p className="text-xs font-medium text-ink-subtle">Tổng hồ sơ &amp; Trạng thái chấm AI</p>
          <p className="text-2xl font-extrabold text-ink tabular-nums">
            {summary.total_applications}
          </p>
          <div className="flex flex-wrap gap-1.5 text-xs">
            <Badge variant="success" size="sm">
              Đã chấm: {summary.scored_count}
            </Badge>
            <Badge variant="warning" size="sm">
              Cần xem xét: {summary.needs_review_count}
            </Badge>
            <Badge variant="danger" size="sm">
              Lỗi: {summary.failed_count}
            </Badge>
            <Badge variant="neutral" size="sm">
              Đang chờ: {summary.pending_count}
            </Badge>
          </div>
          <div className="pt-1 text-xs text-ink-muted">
            Chưa chấm được:{" "}
            <RateMetricInline
              value={summary.unscored_rate}
              sample={summary.rate_samples.unscored_rate}
            />
          </div>
        </Card>

        <Card className="space-y-2 p-4">
          <p className="text-xs font-medium text-ink-subtle">
            Độ tương đồng AI ↔ HR (quyết định HR hiện tại)
          </p>
          <RateMetricInline
            value={summary.ai_hr_agreement_rate}
            sample={summary.rate_samples.ai_hr_agreement_rate}
            emphasis="lg"
          />
          <p className="text-xs text-ink-muted">
            Đồng thuận: <strong>{summary.ai_hr_agreement_count}</strong> /{" "}
            {summary.ai_hr_agreement_sample_count} hồ sơ có khuyến nghị định hướng đã được HR quyết
            định.
          </p>
          <div className="text-xs text-ink-muted">
            HR mời nhóm Đề xuất mời:{" "}
            <RateMetricInline
              value={summary.invite_recommended_hr_invite_rate}
              sample={summary.rate_samples.invite_recommended_hr_invite_rate}
            />
          </div>
        </Card>

        <Card className="space-y-2 p-4">
          <div data-testid="kpi-low-score-override" className="space-y-1">
            <p className="text-xs font-medium text-ink-subtle">Tỷ lệ HR override nhóm điểm thấp</p>
            <RateMetricInline
              value={summary.low_score_hr_override_rate}
              sample={summary.rate_samples.low_score_hr_override_rate}
              emphasis="lg"
            />
          </div>
          <div
            data-testid="kpi-invite-pass-rate"
            className="border-t border-line pt-2 space-y-1"
          >
            <p className="text-xs font-medium text-ink-subtle">
              Tỷ lệ Đạt PV (nhóm AI đề xuất mời)
            </p>
            <RateMetricInline
              value={summary.invite_recommended_interview_pass_rate}
              sample={summary.rate_samples.invite_recommended_interview_pass_rate}
            />
          </div>
        </Card>

        <Card className="space-y-1.5 p-4">
          <p className="text-xs font-medium text-ink-subtle">Điểm AI trung bình / trung vị</p>
          <p className="text-xl font-extrabold text-ink tabular-nums">
            {formatScore(summary.avg_score)} / {formatScore(summary.median_score)}
          </p>
          <p className="text-xs text-ink-subtle">
            Tính trên n = {summary.scored_with_total_count} hồ sơ đã có điểm tổng.
          </p>
        </Card>

        <Card className="space-y-1.5 p-4 sm:col-span-2">
          <p className="text-xs font-medium text-ink-subtle">Thời gian xử lý trung bình</p>
          <div className="grid grid-cols-1 gap-3 pt-1 sm:grid-cols-2">
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-xs text-ink-subtle">Nộp hồ sơ → AI chấm xong</p>
              <p className="mt-0.5 text-lg font-bold text-ink tabular-nums">
                {formatHours(summary.avg_submit_to_scored_hours)}
              </p>
            </div>
            <div className="rounded-lg bg-slate-50 p-3">
              <p className="text-xs text-ink-subtle">Nộp hồ sơ → Mời PV đầu tiên</p>
              <p className="mt-0.5 text-lg font-bold text-ink tabular-nums">
                {formatHours(summary.avg_submit_to_invite_hours)}
              </p>
            </div>
          </div>
        </Card>
      </div>

      {/* Score Distribution */}
      <Card className="space-y-4">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <BarChart3 className="h-4 w-4 text-brand" />
            <h3 className="text-sm font-bold text-ink">Phân bố điểm AI</h3>
          </div>
          <span className="text-xs text-ink-subtle">
            n = {summary.scored_with_total_count} hồ sơ đã chấm điểm
          </span>
        </div>
        <div className="space-y-2.5">
          {score_distribution.map((bucket) => {
            const widthPct = Math.round((bucket.count / maxBucketCount) * 100);
            return (
              <div key={bucket.label} className="grid grid-cols-12 items-center gap-3 text-xs">
                <span className="col-span-2 font-semibold text-ink tabular-nums">
                  {bucket.label} đ
                </span>
                <div className="col-span-6 h-5 overflow-hidden rounded-md bg-slate-100">
                  <div
                    className="h-full rounded-md bg-brand transition-all"
                    style={{ width: `${bucket.count > 0 ? Math.max(widthPct, 2) : 0}%` }}
                  />
                </div>
                <div className="col-span-4 flex flex-wrap items-center justify-end gap-1.5 text-right">
                  <span className="font-bold text-ink tabular-nums">{bucket.count}</span>
                  <RateMetricInline
                    value={bucket.percentage}
                    sample={bucket.rate_samples.percentage}
                  />
                </div>
              </div>
            );
          })}
        </div>
      </Card>

      {/* AI Recommendation Effectiveness Matrix */}
      <Card className="space-y-4">
        <div>
          <h3 className="text-sm font-bold text-ink">Hiệu quả theo nhóm khuyến nghị AI</h3>
          <p className="mt-0.5 text-xs text-ink-subtle">
            So sánh <strong>Quyết định HR hiện tại</strong> với <strong>Kết quả phỏng vấn</strong>.
            Hồ sơ <code>INTERVIEW_FAILED</code> không có bản ghi kết quả PV được tách riêng ở cột{" "}
            <strong>Chưa xác định kết quả PV</strong> và không tính vào mẫu số tỷ lệ đạt PV.
          </p>
        </div>

        <div className="overflow-x-auto">
          <table
            data-testid="recommendation-cohorts-table"
            className="w-full min-w-[760px] border-collapse text-left text-xs"
          >
            <thead>
              <tr className="border-b border-line text-[11px] uppercase tracking-wide text-ink-subtle">
                <th className="py-2 pr-3">Nhóm khuyến nghị AI</th>
                <th className="px-2 py-2 text-right">Số hồ sơ</th>
                <th className="px-2 py-2">Tỷ trọng</th>
                <th className="px-2 py-2">Quyết định HR hiện tại (Mời / Từ chối / Chờ)</th>
                <th className="px-2 py-2">Tỷ lệ HR mời</th>
                <th className="px-2 py-2">Kết quả PV (Đạt / Trượt / No-show)</th>
                <th className="px-2 py-2 text-right">Chưa xác định kết quả PV</th>
                <th className="py-2 pl-2">Tỷ lệ Đạt PV</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {recommendation_cohorts.map((cohort) => (
                <tr key={cohort.recommendation} className="hover:bg-slate-50/70">
                  <td className="py-2.5 pr-3 font-semibold text-ink">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span>{recommendationLabel(cohort.recommendation)}</span>
                      {cohort.is_small_sample && (
                        <Badge variant="warning" size="sm">
                          Mẫu nhỏ
                        </Badge>
                      )}
                    </div>
                  </td>
                  <td className="px-2 py-2.5 text-right font-bold tabular-nums">
                    {cohort.total_count}
                  </td>
                  <td className="px-2 py-2.5">
                    <RateMetricInline
                      value={cohort.share_pct}
                      sample={cohort.rate_samples.share_pct}
                    />
                  </td>
                  <td className="px-2 py-2.5 tabular-nums text-ink-muted">
                    {cohort.hr_invited_count} / {cohort.hr_rejected_count} / {cohort.hr_pending_count}
                  </td>
                  <td className="px-2 py-2.5">
                    <RateMetricInline
                      value={cohort.hr_invite_rate}
                      sample={cohort.rate_samples.hr_invite_rate}
                    />
                  </td>
                  <td className="px-2 py-2.5 tabular-nums text-ink-muted">
                    {cohort.interview_passed_count} / {cohort.interview_failed_count} /{" "}
                    {cohort.interview_no_show_count}
                  </td>
                  <td className="px-2 py-2.5 text-right font-medium tabular-nums text-ink-muted">
                    {cohort.interview_outcome_unknown_count}
                  </td>
                  <td className="py-2.5 pl-2">
                    <RateMetricInline
                      value={cohort.interview_pass_rate}
                      sample={cohort.rate_samples.interview_pass_rate}
                    />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>

      {/* Breakdown Table */}
      <Card className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-sm font-bold text-ink">Phân rã chi tiết</h3>
          <div className="inline-flex rounded-control border border-line-strong bg-white p-0.5 text-xs">
            <button
              type="button"
              onClick={() => onGroupByChange("job")}
              className={`cursor-pointer rounded-control px-2.5 py-1 font-medium transition-colors ${
                groupBy === "job" ? "bg-brand text-white" : "text-ink-muted hover:text-ink"
              }`}
            >
              Theo tin tuyển dụng
            </button>
            <button
              type="button"
              disabled={!canGroupByCriteriaVersion}
              onClick={() => onGroupByChange("criteria_version")}
              title={
                canGroupByCriteriaVersion
                  ? "Phân rã theo phiên bản tiêu chí của tin đang chọn"
                  : "Chọn một tin tuyển dụng để xem theo phiên bản tiêu chí"
              }
              className={`cursor-pointer rounded-control px-2.5 py-1 font-medium transition-colors disabled:cursor-not-allowed disabled:opacity-45 ${
                groupBy === "criteria_version"
                  ? "bg-brand text-white"
                  : "text-ink-muted hover:text-ink"
              }`}
            >
              Theo phiên bản tiêu chí
            </button>
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full min-w-[760px] border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-line text-[11px] uppercase tracking-wide text-ink-subtle">
                <th className="py-2 pr-3">
                  {groupBy === "criteria_version" ? "Tin / Phiên bản tiêu chí" : "Tin tuyển dụng"}
                </th>
                <th className="px-2 py-2">Phòng ban</th>
                <th className="px-2 py-2 text-right">Hồ sơ / Đã chấm</th>
                <th className="px-2 py-2">Chưa chấm được</th>
                <th className="px-2 py-2 text-right">Điểm TB</th>
                <th className="px-2 py-2">Tương đồng AI ↔ HR</th>
                <th className="px-2 py-2">Override điểm thấp</th>
                <th className="py-2 pl-2">Đạt PV</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {breakdown.map((row) => (
                <tr
                  key={`${row.job_id}-${row.criteria_set_id ?? "all"}`}
                  className="hover:bg-slate-50/70"
                >
                  <td className="py-2.5 pr-3 font-semibold text-ink">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span>{row.job_title}</span>
                      {groupBy === "criteria_version" && row.criteria_version_no !== null && (
                        <Badge variant="info" size="sm">
                          v{row.criteria_version_no}
                          {row.job_threshold ? ` (≥ ${row.job_threshold}đ)` : ""}
                        </Badge>
                      )}
                      {row.is_small_sample && (
                        <Badge variant="warning" size="sm">
                          Mẫu nhỏ
                        </Badge>
                      )}
                    </div>
                  </td>
                  <td className="px-2 py-2.5 text-ink-muted">{row.department_name}</td>
                  <td className="px-2 py-2.5 text-right tabular-nums">
                    <strong>{row.total_applications}</strong> / {row.scored_count}
                  </td>
                  <td className="px-2 py-2.5">
                    <RateMetricInline
                      value={row.unscored_rate}
                      sample={row.rate_samples.unscored_rate}
                    />
                  </td>
                  <td className="px-2 py-2.5 text-right font-medium tabular-nums">
                    {formatScore(row.avg_score)}
                  </td>
                  <td className="px-2 py-2.5">
                    <RateMetricInline
                      value={row.ai_hr_agreement_rate}
                      sample={row.rate_samples.ai_hr_agreement_rate}
                    />
                  </td>
                  <td className="px-2 py-2.5">
                    <RateMetricInline
                      value={row.low_score_hr_override_rate}
                      sample={row.rate_samples.low_score_hr_override_rate}
                    />
                  </td>
                  <td className="py-2.5 pl-2">
                    <RateMetricInline
                      value={row.interview_pass_rate}
                      sample={row.rate_samples.interview_pass_rate}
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
