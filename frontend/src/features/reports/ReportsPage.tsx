import React, { useEffect, useMemo, useState } from "react";
import { Download, RefreshCw, Sparkles, TrendingUp, CheckCircle2 } from "lucide-react";
import { useAuth } from "@/features/auth/AuthProvider";
import { Button } from "@/shared/components/ui/Button";
import { showToast } from "@/shared/components/ui/Toast";
import { AiScreeningReportView } from "./AiScreeningReportView";
import { exportReport } from "./api";
import { fallbackExportFilename, shiftIsoDate, todayVietnamIso, validateDateRange } from "./format";
import { ProbationReportView } from "./ProbationReportView";
import { useAiScreeningReport, useFunnelReport, useProbationReport, useReportFilters } from "./queries";
import { RecruitmentFunnelReportView } from "./RecruitmentFunnelReportView";
import { ReportFiltersBar } from "./ReportFiltersBar";
import type { BreakdownGroupBy, ExportFormat, ReportFilterParams, ReportTab } from "./types";

function initialFilters(): ReportFilterParams {
  const toDate = todayVietnamIso();
  return {
    fromDate: shiftIsoDate(toDate, -29),
    toDate,
    departmentId: null,
    jobId: null,
    criteriaSetId: null,
    groupBy: "job",
  };
}

export const ReportsPage: React.FC = () => {
  const { authorized } = useAuth();
  const [activeTab, setActiveTab] = useState<ReportTab>("ai-screening");
  const [filters, setFilters] = useState<ReportFilterParams>(initialFilters);
  const [defaultsApplied, setDefaultsApplied] = useState(false);
  const [exportingFormat, setExportingFormat] = useState<ExportFormat | null>(null);
  const [exportError, setExportError] = useState<{ format: ExportFormat; message: string } | null>(
    null,
  );

  const filtersQuery = useReportFilters();

  useEffect(() => {
    if (!defaultsApplied && filtersQuery.data) {
      setFilters((prev) => ({
        ...prev,
        fromDate: filtersQuery.data.default_from_date,
        toDate: filtersQuery.data.default_to_date,
      }));
      setDefaultsApplied(true);
    }
  }, [defaultsApplied, filtersQuery.data]);

  const dateValidationError = useMemo(
    () => validateDateRange(filters.fromDate, filters.toDate),
    [filters.fromDate, filters.toDate],
  );
  const filtersValid = dateValidationError === null;

  const aiQuery = useAiScreeningReport(filters, activeTab === "ai-screening" && filtersValid);
  const funnelQuery = useFunnelReport(filters, activeTab === "funnel" && filtersValid);
  const probationQuery = useProbationReport(filters, activeTab === "probation" && filtersValid);

  const activeTotal =
    activeTab === "ai-screening"
      ? (aiQuery.data?.summary.total_applications ?? 0)
      : activeTab === "funnel"
        ? (funnelQuery.data?.summary.total_applications ?? 0)
        : (probationQuery.data?.summary.total_probations ?? 0);

  const exportDisabled =
    !filtersValid ||
    exportingFormat !== null ||
    activeTotal === 0 ||
    (activeTab === "ai-screening" && (aiQuery.isLoading || Boolean(aiQuery.error))) ||
    (activeTab === "funnel" && (funnelQuery.isLoading || Boolean(funnelQuery.error))) ||
    (activeTab === "probation" && (probationQuery.isLoading || Boolean(probationQuery.error)));

  const handleReset = () => {
    const defFrom = filtersQuery.data?.default_from_date ?? shiftIsoDate(todayVietnamIso(), -29);
    const defTo = filtersQuery.data?.default_to_date ?? todayVietnamIso();
    setFilters({
      fromDate: defFrom,
      toDate: defTo,
      departmentId: null,
      jobId: null,
      criteriaSetId: null,
      groupBy: "job",
    });
    setExportError(null);
  };

  const handleGroupByChange = (next: BreakdownGroupBy) => {
    setFilters((prev) => ({ ...prev, groupBy: next }));
  };

  const handleExport = async (format: ExportFormat) => {
    setExportError(null);
    setExportingFormat(format);
    try {
      const reportType = activeTab;
      const result = await authorized((token) => exportReport(token, reportType, format, filters));
      const filename =
        result.filename ??
        fallbackExportFilename(reportType, format, filters.fromDate, filters.toDate);
      const url = URL.createObjectURL(result.blob);
      try {
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = filename;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
      } finally {
        URL.revokeObjectURL(url);
      }
      showToast({
        type: "success",
        title: "Xuất báo cáo thành công",
        message: `Đã tải xuống ${filename} và ghi nhận vào nhật ký kiểm toán.`,
      });
    } catch (err) {
      const message =
        err instanceof Error && err.message
          ? err.message
          : "Không thể xuất tệp báo cáo. Vui lòng thử lại.";
      setExportError({ format, message });
      showToast({
        type: "error",
        title: "Xuất báo cáo thất bại",
        message,
      });
    } finally {
      setExportingFormat(null);
    }
  };

  const tabs: { key: ReportTab; label: string; icon: typeof Sparkles }[] = [
    { key: "ai-screening", label: "Hiệu quả chấm điểm AI", icon: Sparkles },
    { key: "funnel", label: "Phễu tuyển dụng", icon: TrendingUp },
    { key: "probation", label: "Hiệu quả thử việc", icon: CheckCircle2 },
  ];

  return (
    <div className="space-y-5">
      <div className="flex flex-col items-start justify-between gap-4 sm:flex-row sm:items-center">
        <div>
          <h2 className="text-xl font-extrabold text-ink">Báo cáo &amp; Phân tích Tuyển dụng</h2>
          <p className="mt-1 text-xs text-ink-subtle">
            Đánh giá hiệu quả chấm điểm AI, phân tích phễu tuyển dụng theo thời gian thực và xuất
            báo cáo Excel/PDF có kiểm toán (UC1.11 – UC1.15).
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={exportDisabled}
            isLoading={exportingFormat === "xlsx"}
            onClick={() => void handleExport("xlsx")}
            leftIcon={<Download className="h-3.5 w-3.5" />}
          >
            Xuất Excel (.xlsx)
          </Button>
          <Button
            type="button"
            size="sm"
            disabled={exportDisabled}
            isLoading={exportingFormat === "pdf"}
            onClick={() => void handleExport("pdf")}
            leftIcon={<Download className="h-3.5 w-3.5" />}
          >
            Xuất PDF
          </Button>
        </div>
      </div>

      {/* Tabs */}
      <div
        role="tablist"
        aria-label="Loại báo cáo tuyển dụng"
        className="flex flex-wrap gap-1.5 border-b border-line pb-2"
      >
        {tabs.map((tab) => {
          const Icon = tab.icon;
          const selected = activeTab === tab.key;
          return (
            <button
              key={tab.key}
              type="button"
              role="tab"
              aria-selected={selected}
              onClick={() => {
                setActiveTab(tab.key);
                setExportError(null);
              }}
              className={`inline-flex cursor-pointer items-center gap-2 rounded-control px-3.5 py-2 text-xs font-semibold transition-colors ${
                selected
                  ? "bg-brand text-white shadow-sm"
                  : "bg-white/70 text-ink-muted hover:bg-white hover:text-ink"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              <span>{tab.label}</span>
            </button>
          );
        })}
      </div>

      {exportError && (
        <div
          role="alert"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-danger-ink/20 bg-danger-soft px-4 py-3 text-xs text-danger-ink"
        >
          <span>
            <strong>Lỗi xuất báo cáo:</strong> {exportError.message}
          </span>
          <Button
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void handleExport(exportError.format)}
            leftIcon={<RefreshCw className="h-3.5 w-3.5" />}
          >
            Thử xuất lại
          </Button>
        </div>
      )}

      <ReportFiltersBar
        value={filters}
        options={filtersQuery.data}
        showCriteriaVersion={activeTab === "ai-screening"}
        onChange={(next) => {
          setFilters(next);
          setExportError(null);
        }}
        onReset={handleReset}
      />

      {activeTab === "ai-screening" && (
        <AiScreeningReportView
          report={aiQuery.data}
          isLoading={aiQuery.isLoading}
          error={aiQuery.error instanceof Error ? aiQuery.error : null}
          canGroupByCriteriaVersion={filters.jobId !== null}
          groupBy={filters.groupBy}
          onGroupByChange={handleGroupByChange}
          onRetry={() => void aiQuery.refetch()}
        />
      )}

      {activeTab === "funnel" && (
        <RecruitmentFunnelReportView
          report={funnelQuery.data}
          isLoading={funnelQuery.isLoading}
          error={funnelQuery.error instanceof Error ? funnelQuery.error : null}
          onRetry={() => void funnelQuery.refetch()}
        />
      )}

      {activeTab === "probation" && (
        <ProbationReportView
          report={probationQuery.data}
          isLoading={probationQuery.isLoading}
          error={probationQuery.error instanceof Error ? probationQuery.error : null}
          onRetry={() => void probationQuery.refetch()}
        />
      )}
    </div>
  );
};
