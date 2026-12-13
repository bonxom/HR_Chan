import React, { useMemo } from "react";
import { RotateCcw } from "lucide-react";
import { Button } from "@/shared/components/ui/Button";
import { Card } from "@/shared/components/ui/Card";
import { shiftIsoDate, todayVietnamIso, validateDateRange } from "./format";
import type { ReportFilterParams, ReportFiltersResponse } from "./types";

const PRESETS = [
  { label: "7 ngày", days: 7 },
  { label: "30 ngày", days: 30 },
  { label: "90 ngày", days: 90 },
  { label: "12 tháng", days: 365 },
] as const;

export interface ReportFiltersBarProps {
  value: ReportFilterParams;
  options: ReportFiltersResponse | undefined;
  showCriteriaVersion: boolean;
  disabled?: boolean;
  onChange: (next: ReportFilterParams) => void;
  onReset: () => void;
}

export const ReportFiltersBar: React.FC<ReportFiltersBarProps> = ({
  value,
  options,
  showCriteriaVersion,
  disabled = false,
  onChange,
  onReset,
}) => {
  const dateError = useMemo(
    () => validateDateRange(value.fromDate, value.toDate),
    [value.fromDate, value.toDate],
  );

  const availableJobs = useMemo(() => {
    const jobs = options?.jobs ?? [];
    if (value.departmentId === null) return jobs;
    return jobs.filter((job) => job.department_id === value.departmentId);
  }, [options?.jobs, value.departmentId]);

  const selectedJob = useMemo(
    () => availableJobs.find((job) => job.id === value.jobId) ?? null,
    [availableJobs, value.jobId],
  );

  const anchorToDate = options?.default_to_date ?? todayVietnamIso();

  const handlePreset = (days: number) => {
    const toDate = anchorToDate;
    const fromDate = shiftIsoDate(toDate, -(days - 1));
    onChange({ ...value, fromDate, toDate });
  };

  const handleDepartmentChange = (raw: string) => {
    const departmentId = raw ? Number(raw) : null;
    const jobStillValid =
      value.jobId !== null &&
      (options?.jobs ?? []).some(
        (job) =>
          job.id === value.jobId && (departmentId === null || job.department_id === departmentId),
      );
    onChange({
      ...value,
      departmentId,
      jobId: jobStillValid ? value.jobId : null,
      criteriaSetId: jobStillValid ? value.criteriaSetId : null,
      groupBy: jobStillValid ? value.groupBy : "job",
    });
  };

  const handleJobChange = (raw: string) => {
    const jobId = raw ? Number(raw) : null;
    onChange({
      ...value,
      jobId,
      criteriaSetId: null,
      groupBy: jobId === null ? "job" : value.groupBy,
    });
  };

  const handleCriteriaChange = (raw: string) => {
    const criteriaSetId = raw ? Number(raw) : null;
    onChange({ ...value, criteriaSetId });
  };

  const inputCls =
    "h-9 w-full rounded-control border border-line-strong bg-white px-2.5 text-sm text-ink focus:border-brand focus:outline-none focus:ring-2 focus:ring-brand/20 disabled:cursor-not-allowed disabled:bg-slate-100 disabled:text-ink-subtle";

  return (
    <Card className="space-y-4 p-4 sm:p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-xs font-medium text-ink-subtle">Khoảng nhanh (UTC+7):</span>
          {PRESETS.map((preset) => {
            const presetFrom = shiftIsoDate(anchorToDate, -(preset.days - 1));
            const isActive = value.fromDate === presetFrom && value.toDate === anchorToDate;
            return (
              <button
                key={preset.days}
                type="button"
                disabled={disabled}
                onClick={() => handlePreset(preset.days)}
                className={`h-7 cursor-pointer rounded-full px-2.5 text-xs font-medium transition-colors disabled:opacity-50 ${
                  isActive
                    ? "bg-brand text-white"
                    : "border border-line-strong bg-white/80 text-ink-muted hover:bg-white hover:text-ink"
                }`}
              >
                {preset.label}
              </button>
            );
          })}
        </div>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          disabled={disabled}
          onClick={onReset}
          leftIcon={<RotateCcw className="h-3.5 w-3.5" />}
        >
          Đặt lại
        </Button>
      </div>

      <div
        className={`grid grid-cols-1 gap-3 sm:grid-cols-2 ${
          showCriteriaVersion ? "lg:grid-cols-5" : "lg:grid-cols-4"
        }`}
      >
        <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
          <span>Từ ngày</span>
          <input
            type="date"
            aria-label="Từ ngày"
            value={value.fromDate}
            disabled={disabled}
            onChange={(e) => onChange({ ...value, fromDate: e.target.value })}
            className={inputCls}
          />
        </label>

        <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
          <span>Đến ngày</span>
          <input
            type="date"
            aria-label="Đến ngày"
            value={value.toDate}
            disabled={disabled}
            onChange={(e) => onChange({ ...value, toDate: e.target.value })}
            className={inputCls}
          />
        </label>

        <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
          <span>Phòng ban</span>
          <select
            aria-label="Phòng ban"
            value={value.departmentId ?? ""}
            disabled={disabled}
            onChange={(e) => handleDepartmentChange(e.target.value)}
            className={inputCls}
          >
            <option value="">Tất cả phòng ban</option>
            {(options?.departments ?? []).map((dept) => (
              <option key={dept.id} value={dept.id}>
                {dept.name}
              </option>
            ))}
          </select>
        </label>

        <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
          <span>Tin tuyển dụng</span>
          <select
            aria-label="Tin tuyển dụng"
            value={value.jobId ?? ""}
            disabled={disabled}
            onChange={(e) => handleJobChange(e.target.value)}
            className={inputCls}
          >
            <option value="">Tất cả tin tuyển dụng</option>
            {availableJobs.map((job) => (
              <option key={job.id} value={job.id}>
                {job.title}
              </option>
            ))}
          </select>
        </label>

        {showCriteriaVersion && (
          <label className="flex flex-col gap-1 text-xs font-medium text-ink-muted">
            <span>Phiên bản tiêu chí</span>
            <select
              aria-label="Phiên bản tiêu chí"
              value={value.criteriaSetId ?? ""}
              disabled={disabled || !selectedJob}
              onChange={(e) => handleCriteriaChange(e.target.value)}
              className={inputCls}
            >
              <option value="">
                {selectedJob ? "Tất cả phiên bản" : "Chọn tin trước"}
              </option>
              {(selectedJob?.criteria_versions ?? []).map((ver) => (
                <option key={ver.id} value={ver.id}>
                  v{ver.version_no} (ngưỡng {ver.job_threshold}đ)
                </option>
              ))}
            </select>
          </label>
        )}
      </div>

      {dateError && (
        <div
          role="alert"
          className="rounded-lg border border-danger-ink/20 bg-danger-soft px-3 py-2 text-xs font-medium text-danger-ink"
        >
          {dateError}
        </div>
      )}
    </Card>
  );
};
