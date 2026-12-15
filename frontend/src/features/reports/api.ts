import { apiBlob, apiRequest, type BlobResult } from "@/shared/services/client";
import type {
  AiScreeningReport,
  ExportFormat,
  FunnelReport,
  ProbationReport,
  ReportFilterParams,
  ReportFiltersResponse,
  ReportType,
} from "./types";

function buildQuery(params: ReportFilterParams, includeAiOnly: boolean): URLSearchParams {
  const qs = new URLSearchParams();
  if (params.fromDate && params.toDate) {
    qs.set("from_date", params.fromDate);
    qs.set("to_date", params.toDate);
  }
  if (params.departmentId !== null) {
    qs.set("department_id", String(params.departmentId));
  }
  if (params.jobId !== null) {
    qs.set("job_id", String(params.jobId));
  }
  if (includeAiOnly) {
    if (params.criteriaSetId !== null && params.jobId !== null) {
      qs.set("criteria_set_id", String(params.criteriaSetId));
    }
    const effectiveGroupBy =
      params.groupBy === "criteria_version" && params.jobId === null ? "job" : params.groupBy;
    qs.set("group_by", effectiveGroupBy);
  }
  return qs;
}

export async function getReportFilters(
  accessToken: string,
  signal?: AbortSignal,
): Promise<ReportFiltersResponse> {
  return apiRequest<ReportFiltersResponse>("/api/v1/reports/filters", { accessToken, signal });
}

export async function getAiScreeningReport(
  accessToken: string,
  params: ReportFilterParams,
  signal?: AbortSignal,
): Promise<AiScreeningReport> {
  const qs = buildQuery(params, true).toString();
  const path = qs ? `/api/v1/reports/ai-screening?${qs}` : "/api/v1/reports/ai-screening";
  return apiRequest<AiScreeningReport>(path, { accessToken, signal });
}

export async function getFunnelReport(
  accessToken: string,
  params: ReportFilterParams,
  signal?: AbortSignal,
): Promise<FunnelReport> {
  const qs = buildQuery(params, false).toString();
  const path = qs ? `/api/v1/reports/funnel?${qs}` : "/api/v1/reports/funnel";
  return apiRequest<FunnelReport>(path, { accessToken, signal });
}

export async function getProbationReport(
  accessToken: string,
  params: ReportFilterParams,
  signal?: AbortSignal,
): Promise<ProbationReport> {
  const qs = buildQuery(params, false).toString();
  const path = qs ? `/api/v1/reports/probation?${qs}` : "/api/v1/reports/probation";
  return apiRequest<ProbationReport>(path, { accessToken, signal });
}

export async function exportReport(
  accessToken: string,
  reportType: ReportType,
  format: ExportFormat,
  params: ReportFilterParams,
): Promise<BlobResult> {
  const qs = new URLSearchParams();
  qs.set("format", format);
  const filterQs = buildQuery(params, reportType === "ai-screening");
  filterQs.forEach((value, key) => qs.set(key, value));
  return apiBlob(`/api/v1/reports/${reportType}/export?${qs.toString()}`, { accessToken });
}
