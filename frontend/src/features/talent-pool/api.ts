import { ApiError, apiBlob, apiRequest } from "@/shared/services/client";
import type {
  TalentPoolCvDownload,
  TalentPoolCvPreview,
  TalentPoolCvPreviewJson,
  TalentPoolFilters,
  TalentPoolItem,
  TalentPoolItemJson,
  TalentPoolList,
  TalentPoolListJson,
  TalentSearchInput,
  TalentSearchJson,
  TalentSearchResult,
} from "./types";

const GENERIC_ERROR = "Không thể hoàn tất thao tác. Vui lòng thử lại.";

const CV_EXTENSIONS: Record<string, string> = {
  "application/pdf": ".pdf",
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
};

export function describeTalentPoolError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 422 && error.code === "request_failed") {
      return "Dữ liệu lọc chưa hợp lệ. Vui lòng kiểm tra lại.";
    }
    if (error.status === 422 || error.status === 503) return error.message;
    if (error.status === 404) return "Không tìm thấy ứng viên hoặc đồng ý lưu hồ sơ đã hết hạn.";
    if (error.status === 403) return "Bạn không có quyền truy cập kho ứng viên tiềm năng.";
    if (error.status === 429) return "Thao tác quá nhanh. Vui lòng thử lại sau ít phút.";
  }
  return GENERIC_ERROR;
}

function queryString(values: Record<string, string | number | null | undefined>): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(values)) {
    if (value !== undefined && value !== null && value !== "") params.set(key, String(value));
  }
  const serialized = params.toString();
  return serialized ? `?${serialized}` : "";
}

function mapItem(data: TalentPoolItemJson): TalentPoolItem {
  return {
    consentId: data.consent_id,
    candidateId: data.candidate_id,
    fullName: data.full_name,
    email: data.email,
    phone: data.phone,
    applicationId: data.application_id,
    jobId: data.job_id,
    jobTitle: data.job_title,
    applicationStatus: data.application_status,
    aiTotalScore: data.ai_total_score === null ? null : Number(data.ai_total_score),
    source: data.source,
    policyVer: data.policy_ver,
    consentedAt: data.consented_at,
    expiresAt: data.expires_at,
    isExpired: data.is_expired,
    cvOriginalName: data.cv_original_name,
    cvMimeType: data.cv_mime_type,
  };
}

export async function listTalentPool(
  accessToken: string,
  filters: TalentPoolFilters,
): Promise<TalentPoolList> {
  const query = queryString({
    page: filters.page,
    page_size: filters.pageSize,
    q: filters.q?.trim(),
    status: filters.status,
    sort: filters.sort,
    order: filters.order,
  });
  const data = await apiRequest<TalentPoolListJson>(`/api/v1/talent-pool${query}`, { accessToken });
  return {
    items: data.items.map(mapItem),
    total: data.total,
    page: data.page,
    pageSize: data.page_size,
    counts: {
      active: data.counts.active,
      expiringSoon: data.counts.expiring_soon,
      expired: data.counts.expired,
    },
  };
}

export async function downloadTalentPoolCv(
  accessToken: string,
  candidateId: number,
): Promise<TalentPoolCvDownload> {
  const { blob, filename } = await apiBlob(`/api/v1/talent-pool/${candidateId}/cv`, { accessToken });
  if (filename) return { blob, filename };
  const mime = blob.type.split(";")[0].trim().toLowerCase();
  return { blob, filename: `CV-ung-vien-${candidateId}${CV_EXTENSIONS[mime] ?? ""}` };
}

export async function getTalentPoolCvPreview(
  accessToken: string,
  candidateId: number,
): Promise<TalentPoolCvPreview> {
  const data = await apiRequest<TalentPoolCvPreviewJson>(`/api/v1/talent-pool/${candidateId}/cv/preview`, {
    accessToken,
  });
  return {
    filename: data.filename,
    mimeType: data.mime_type,
    text: data.text,
    isTruncated: data.is_truncated,
  };
}

export function describeTalentSearchError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 429) return "Bạn đã tìm kiếm quá nhiều lần. Vui lòng thử lại sau ít phút.";
    if (error.status === 404) return "Tin tuyển dụng không còn mở. Vui lòng chọn tin khác.";
    if (error.status === 403) return "Bạn không có quyền tìm kiếm trong kho ứng viên tiềm năng.";
    if (error.status === 422 && error.code === "request_failed") {
      return "Vui lòng nhập yêu cầu tìm kiếm hoặc chọn một tin tuyển dụng.";
    }
    if ([409, 422, 502, 503].includes(error.status)) return error.message;
  }
  return GENERIC_ERROR;
}

export async function searchTalentPool(
  accessToken: string,
  input: TalentSearchInput,
): Promise<TalentSearchResult> {
  const body = "jobId" in input ? { job_id: input.jobId } : { query: input.query.trim() };
  const data = await apiRequest<TalentSearchJson>("/api/v1/talent-pool/search", {
    method: "POST",
    accessToken,
    body,
  });
  return {
    indexed: data.indexed,
    criteria: {
      roles: data.criteria.roles,
      skills: data.criteria.skills,
      experienceYears:
        data.criteria.experience_years === null ? null : Number(data.criteria.experience_years),
    },
    items: data.items.map((item) => ({
      candidateId: item.candidate_id,
      fullName: item.full_name,
      email: item.email,
      phone: item.phone,
      jobTitle: item.last_job_title,
      lastAppliedAt: item.last_applied_at,
      expiresAt: item.expires_at,
      cvOriginalName: item.cv_original_name,
      cvMimeType: item.cv_mime_type,
      fitLevel: item.fit_level,
      matchedSkills: item.matched_skills,
      reasons: item.reasons,
      gaps: item.gaps,
    })),
  };
}
