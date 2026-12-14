import type { ApplicationStatus } from "@/features/applications/types";

export type ConsentSource = "SUBMISSION_FORM" | "THANK_YOU_LINK" | "NO_MATCH_SCREEN";
export type TalentPoolStatusFilter = "active" | "expiring_soon" | "expired" | "all";
export type TalentPoolSort = "consented_at" | "expires_at" | "full_name";
export type TalentPoolOrder = "asc" | "desc";

export interface TalentPoolItemJson {
  consent_id: number;
  candidate_id: number;
  full_name: string;
  email: string;
  phone: string;
  application_id: number | null;
  job_id: number | null;
  job_title: string | null;
  application_status: ApplicationStatus | null;
  ai_total_score: number | string | null;
  source: ConsentSource;
  policy_ver: string;
  consented_at: string;
  expires_at: string;
  is_expired: boolean;
  cv_original_name: string | null;
  cv_mime_type: string | null;
}

export interface TalentPoolCountsJson {
  active: number;
  expiring_soon: number;
  expired: number;
}

export interface TalentPoolListJson {
  items: TalentPoolItemJson[];
  total: number;
  page: number;
  page_size: number;
  counts: TalentPoolCountsJson;
}

export interface TalentPoolItem {
  consentId: number;
  candidateId: number;
  fullName: string;
  email: string;
  phone: string;
  applicationId: number | null;
  jobId: number | null;
  jobTitle: string | null;
  applicationStatus: ApplicationStatus | null;
  aiTotalScore: number | null;
  source: ConsentSource;
  policyVer: string;
  consentedAt: string;
  expiresAt: string;
  isExpired: boolean;
  cvOriginalName: string | null;
  cvMimeType: string | null;
}

export interface TalentPoolCounts {
  active: number;
  expiringSoon: number;
  expired: number;
}

export interface TalentPoolList {
  items: TalentPoolItem[];
  total: number;
  page: number;
  pageSize: number;
  counts: TalentPoolCounts;
}

export interface TalentPoolFilters {
  page: number;
  pageSize: number;
  q?: string;
  status?: TalentPoolStatusFilter;
  sort?: TalentPoolSort;
  order?: TalentPoolOrder;
}

export interface TalentPoolCvDownload {
  blob: Blob;
  filename: string;
}

export interface TalentPoolCvPreviewJson {
  filename: string;
  mime_type: string;
  text: string;
  is_truncated: boolean;
}

export interface TalentPoolCvPreview {
  filename: string;
  mimeType: string;
  text: string;
  isTruncated: boolean;
}

// ---- Agent tìm kiếm ngữ nghĩa trong Talent Pool ---------------------------------

export type TalentFitLevel = "HIGH" | "MEDIUM" | "LOW";

/** Exactly one source: a natural-language request or an OPEN posting. */
export type TalentSearchInput = { query: string } | { jobId: number };

export interface TalentMatchJson {
  candidate_id: number;
  full_name: string;
  email: string;
  phone: string;
  last_job_title: string | null;
  last_applied_at: string | null;
  expires_at: string;
  cv_original_name: string | null;
  cv_mime_type: string | null;
  fit_level: TalentFitLevel;
  matched_skills: string[];
  reasons: string[];
  gaps: string[];
}

export interface TalentSearchJson {
  indexed: boolean;
  criteria: { roles: string[]; skills: string[]; experience_years: string | number | null };
  items: TalentMatchJson[];
}

export interface TalentMatch {
  candidateId: number;
  fullName: string;
  email: string;
  phone: string;
  jobTitle: string | null;
  lastAppliedAt: string | null;
  expiresAt: string;
  cvOriginalName: string | null;
  cvMimeType: string | null;
  fitLevel: TalentFitLevel;
  matchedSkills: string[];
  reasons: string[];
  gaps: string[];
}

export interface TalentSearchResult {
  indexed: boolean;
  criteria: { roles: string[]; skills: string[]; experienceYears: number | null };
  items: TalentMatch[];
}

/** What the CV modal needs; both list rows and search matches provide it. */
export type TalentCvTarget = Pick<
  TalentPoolItem,
  "candidateId" | "fullName" | "email" | "phone" | "jobTitle" | "expiresAt" | "cvMimeType"
>;
