import { useQuery } from "@tanstack/react-query";
import { useAuth } from "@/features/auth/AuthProvider";
import { getAiScreeningReport, getFunnelReport, getProbationReport, getReportFilters } from "./api";
import type { ReportFilterParams } from "./types";

export const reportKeys = {
  filters: ["reports", "filters"] as const,
  aiScreening: (params: ReportFilterParams) => ["reports", "ai-screening", params] as const,
  funnel: (params: ReportFilterParams) =>
    [
      "reports",
      "funnel",
      {
        fromDate: params.fromDate,
        toDate: params.toDate,
        departmentId: params.departmentId,
        jobId: params.jobId,
      },
    ] as const,
  probation: (params: ReportFilterParams) =>
    [
      "reports",
      "probation",
      {
        fromDate: params.fromDate,
        toDate: params.toDate,
        departmentId: params.departmentId,
        jobId: params.jobId,
      },
    ] as const,
};

export function useReportFilters() {
  const { authorized, status } = useAuth();
  return useQuery({
    queryKey: reportKeys.filters,
    queryFn: ({ signal }) => authorized((token) => getReportFilters(token, signal)),
    enabled: status === "authenticated",
    retry: false,
  });
}

export function useAiScreeningReport(params: ReportFilterParams, enabled: boolean) {
  const { authorized, status } = useAuth();
  return useQuery({
    queryKey: reportKeys.aiScreening(params),
    queryFn: ({ signal }) => authorized((token) => getAiScreeningReport(token, params, signal)),
    enabled: status === "authenticated" && enabled,
    retry: false,
  });
}

export function useFunnelReport(params: ReportFilterParams, enabled: boolean) {
  const { authorized, status } = useAuth();
  return useQuery({
    queryKey: reportKeys.funnel(params),
    queryFn: ({ signal }) => authorized((token) => getFunnelReport(token, params, signal)),
    enabled: status === "authenticated" && enabled,
    retry: false,
  });
}

export function useProbationReport(params: ReportFilterParams, enabled: boolean) {
  const { authorized, status } = useAuth();
  return useQuery({
    queryKey: reportKeys.probation(params),
    queryFn: ({ signal }) => authorized((token) => getProbationReport(token, params, signal)),
    enabled: status === "authenticated" && enabled,
    retry: false,
  });
}
