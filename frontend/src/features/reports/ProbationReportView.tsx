import React from "react";
import { CheckCircle2, Clock, RefreshCw } from "lucide-react";
import { Badge } from "@/shared/components/ui/Badge";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { formatAsOfVietnam, formatPercent, formatRateSample } from "./format";
import type { ProbationReport, RateSample } from "./types";

export interface ProbationReportViewProps {
  report: ProbationReport | undefined;
  isLoading: boolean;
  error: Error | null;
  onRetry: () => void;
}

const Rate: React.FC<{ value: string | null; sample: RateSample }> = ({ value, sample }) => (
  <span className="inline-flex flex-wrap items-center gap-1">
    <strong className="text-ink tabular-nums">{formatPercent(value)}</strong>
    <span className="text-ink-subtle tabular-nums">({formatRateSample(sample)})</span>
    {value !== null && sample.is_small_sample && (
      <Badge variant="warning" size="sm">
        Mẫu nhỏ
      </Badge>
    )}
  </span>
);

const Kpi: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <div className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-xs">
    <span className="text-slate-600">{label}</span>
    <span className="text-sm font-extrabold text-slate-900">{children}</span>
  </div>
);

// Báo cáo hiệu quả thử việc (UC1.14): không có tên nhân viên hay nhận xét.
export const ProbationReportView: React.FC<ProbationReportViewProps> = ({ report, isLoading, error, onRetry }) => {
  if (isLoading) {
    return (
      <Card>
        <div role="status" className="flex items-center justify-center py-12 text-sm text-ink-muted">
          Đang tải báo cáo hiệu quả thử việc…
        </div>
      </Card>
    );
  }

  if (error) {
    return (
      <Card>
        <div role="alert" className="flex flex-col items-center gap-3 py-10 text-center">
          <p className="text-sm font-medium text-danger-ink">
            {error.message || "Không thể tải báo cáo hiệu quả thử việc."}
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

  if (!report || report.summary.total_probations === 0) {
    return (
      <Card>
        <div data-testid="probation-empty-state" className="flex flex-col items-center gap-2 py-12 text-center">
          <CheckCircle2 className="h-8 w-8 text-ink-subtle/60" />
          <p className="text-sm font-semibold text-ink">Chưa có đợt thử việc kết thúc trong khoảng lọc</p>
          <p className="text-xs text-ink-subtle">
            Báo cáo tính các đợt thử việc có ngày kết thúc nằm trong khoảng thời gian đã chọn.
          </p>
        </div>
      </Card>
    );
  }

  const { summary, tasks, by_department } = report;
  return (
    <div className="space-y-5">
      <p className="flex items-center gap-1.5 text-xs text-ink-subtle">
        <Clock className="h-3.5 w-3.5" />
        Dữ liệu tính đến {formatAsOfVietnam(report.as_of)} · lọc theo ngày kết thúc thử việc
      </p>

      <Card className="space-y-3">
        <h3 className="text-sm font-bold text-ink">Đợt thử việc</h3>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <Kpi label="Tổng số đợt">{summary.total_probations}</Kpi>
          <Kpi label="Đang thử việc">{summary.ongoing_count}</Kpi>
          <Kpi label="Quá hạn chưa kết luận">{summary.overdue_unconcluded_count}</Kpi>
          <Kpi label="Đạt / Không đạt">
            {summary.passed_count} / {summary.failed_count}
          </Kpi>
          <Kpi label="Tỷ lệ Đạt">
            <Rate value={summary.pass_rate} sample={summary.pass_rate_sample} />
          </Kpi>
          <Kpi label="Thời gian thử việc trung bình">
            {summary.avg_duration_days === null ? "Chưa có dữ liệu" : `${summary.avg_duration_days} ngày`}
          </Kpi>
        </div>
      </Card>

      <Card className="space-y-3">
        <h3 className="text-sm font-bold text-ink">Task thử việc</h3>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
          <Kpi label="Tổng số task">{tasks.total_tasks}</Kpi>
          <Kpi label="Task trung bình mỗi đợt">{tasks.avg_tasks_per_probation ?? "Chưa có dữ liệu"}</Kpi>
          <Kpi label="Đã nộp / chưa nộp">
            {tasks.submitted_count} / {tasks.not_submitted_count}
          </Kpi>
          <Kpi label="Nộp đúng hạn / muộn">
            {tasks.on_time_count} / {tasks.late_count}
          </Kpi>
          <Kpi label="Tỷ lệ nộp đúng hạn">
            <Rate value={tasks.on_time_rate} sample={tasks.on_time_sample} />
          </Kpi>
          <Kpi label="Tỷ lệ task Đạt">
            <Rate value={tasks.task_pass_rate} sample={tasks.task_pass_sample} />
          </Kpi>
        </div>
      </Card>

      <Card className="overflow-x-auto">
        <h3 className="mb-3 text-sm font-bold text-ink">Theo phòng ban</h3>
        <table className="w-full text-left text-xs">
          <thead className="bg-slate-50 uppercase text-slate-500">
            <tr>
              <th className="p-2.5">Phòng ban</th>
              <th className="p-2.5 text-right">Số đợt</th>
              <th className="p-2.5 text-right">Đạt</th>
              <th className="p-2.5 text-right">Không đạt</th>
              <th className="p-2.5">Tỷ lệ Đạt</th>
              <th className="p-2.5">Tỷ lệ task Đạt</th>
            </tr>
          </thead>
          <tbody>
            {by_department.map((row) => (
              <tr key={row.department_id} className="border-t border-slate-100">
                <td className="p-2.5 font-semibold text-ink">{row.department_name}</td>
                <td className="p-2.5 text-right tabular-nums">{row.total_probations}</td>
                <td className="p-2.5 text-right tabular-nums">{row.passed_count}</td>
                <td className="p-2.5 text-right tabular-nums">{row.failed_count}</td>
                <td className="p-2.5">
                  <Rate value={row.pass_rate} sample={row.pass_rate_sample} />
                </td>
                <td className="p-2.5">
                  <Rate value={row.task_pass_rate} sample={row.task_pass_sample} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
    </div>
  );
};
