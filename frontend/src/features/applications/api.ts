import { ApiError, apiRequest } from '@/shared/services/client';
import type {
  AiResult,
  AiResultJson,
  ApplicationDetail,
  ApplicationDetailJson,
  ApplicationFilters,
  ApplicationPage,
  ApplicationPageJson,
  ApplicationSummary,
  ApplicationSummaryJson,
} from './types';

const decimal = (value: string | null): number | null => (value === null ? null : Number(value));
function mapSummary(data: ApplicationSummaryJson): ApplicationSummary {
  return {
    id: data.id,
    candidateId: data.candidate_id,
    candidateName: data.candidate_name,
    candidateEmail: data.candidate_email,
    candidatePhone: data.candidate_phone,
    jobId: data.job_id,
    jobTitle: data.job_title,
    departmentName: data.department_name,
    status: data.status,
    submittedAt: data.submitted_at,
    version: data.version,
    aiStatus: data.ai_status,
    aiTotalScore: decimal(data.ai_total_score),
    jobThreshold: decimal(data.job_threshold),
    recommendation: data.recommendation,
    aiFailureReason: data.ai_failure_reason,
  };
}
function mapResult(data: AiResultJson): AiResult {
  return {
    schemaVersion: data.schema_version,
    promptVersion: data.prompt_version,
    model: data.model,
    scoredAt: data.scored_at,
    criteriaSetId: data.criteria_set_id,
    criteriaVersionNo: data.criteria_version_no,
    jobThreshold: decimal(data.job_threshold),
    recommendation: data.recommendation,
    reasonCodes: data.reason_codes,
    criteria: data.criteria.map((row) => ({
      criterionId: row.criterion_id,
      name: row.name,
      description: row.description,
      weight: Number(row.weight),
      isMandatory: row.is_mandatory,
      threshold: decimal(row.threshold),
      score: Number(row.score),
      contribution: Number(row.contribution),
      explanation: row.explanation,
      evidenceQuote: row.evidence_quote,
      meetsMandatory: row.meets_mandatory,
    })),
  };
}
export async function listApplications(
  accessToken: string,
  filters: ApplicationFilters = {},
  signal?: AbortSignal,
): Promise<ApplicationPage> {
  const params = new URLSearchParams();
  const q = filters.q?.trim();
  if (q) params.set('q', q);
  if (filters.statusGroup) params.set('status_group', filters.statusGroup);
  if (filters.page !== undefined) params.set('page', String(filters.page));
  if (filters.pageSize !== undefined) params.set('page_size', String(filters.pageSize));
  const query = params.toString();
  const data = await apiRequest<ApplicationPageJson>(
    `/api/v1/applications${query ? `?${query}` : ''}`,
    { accessToken, signal },
  );
  return {
    items: data.items.map(mapSummary),
    total: data.total,
    page: data.page,
    pageSize: data.page_size,
    counts: {
      all: data.counts.all,
      pendingHrReview: data.counts.pending_hr_review,
      interviews: data.counts.interviews,
      probation: data.counts.probation,
    },
  };
}
export async function getApplication(
  accessToken: string,
  applicationId: number,
  signal?: AbortSignal,
): Promise<ApplicationDetail> {
  const data = await apiRequest<ApplicationDetailJson>(`/api/v1/applications/${applicationId}`, {
    accessToken,
    signal,
  });
  return {
    ...mapSummary(data),
    criteriaSetId: data.criteria_set_id,
    criteriaVersionNo: data.criteria_version_no,
    reviewDueAt: data.review_due_at,
    aiResult: data.ai_result === null ? null : mapResult(data.ai_result),
  };
}
export function describeApplicationError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return 'Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại.';
    if (error.status === 403) return 'Bạn không có quyền xem hồ sơ.';
    if (error.status === 404) return 'Không tìm thấy hồ sơ.';
  }
  return 'Không thể tải hồ sơ. Vui lòng thử lại.';
}

export function isApplicationAccessError(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 401 || error.status === 403);
}
