import type { ExportFormat, FunnelStageKey, RateSample, RecommendationCohortKey, ReportType } from "./types";

const MAX_DATE_RANGE_DAYS = 366;
const MS_PER_DAY = 86_400_000;

export function formatPercent(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "Chưa có dữ liệu";
  return `${value}%`;
}

export function formatRateSample(sample: RateSample | undefined): string {
  return `n = ${sample?.sample_count ?? 0}`;
}

export function formatScore(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "Chưa có dữ liệu";
  return value;
}

export function formatHours(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "Chưa có dữ liệu";
  return `${value} giờ`;
}

export function formatAsOfVietnam(isoTimestamp: string): string {
  const dt = new Date(isoTimestamp);
  if (Number.isNaN(dt.getTime())) return isoTimestamp;
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Asia/Ho_Chi_Minh",
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).formatToParts(dt);
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `${get("day")}/${get("month")}/${get("year")} ${get("hour")}:${get("minute")} (UTC+7)`;
}

function parseIsoDateUtc(value: string): number | null {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return null;
  const [y, m, d] = value.split("-").map(Number);
  const ts = Date.UTC(y, m - 1, d);
  const check = new Date(ts);
  if (check.getUTCFullYear() !== y || check.getUTCMonth() !== m - 1 || check.getUTCDate() !== d) {
    return null;
  }
  return ts;
}

export function validateDateRange(fromDate: string, toDate: string): string | null {
  if (!fromDate && !toDate) return null;
  if (!fromDate || !toDate) {
    return "Vui lòng chọn đầy đủ ngày bắt đầu và ngày kết thúc.";
  }
  const fromTs = parseIsoDateUtc(fromDate);
  const toTs = parseIsoDateUtc(toDate);
  if (fromTs === null || toTs === null) {
    return "Định dạng ngày không hợp lệ (YYYY-MM-DD).";
  }
  if (fromTs > toTs) {
    return "Ngày bắt đầu không được lớn hơn ngày kết thúc.";
  }
  const inclusiveDays = Math.floor((toTs - fromTs) / MS_PER_DAY) + 1;
  if (inclusiveDays > MAX_DATE_RANGE_DAYS) {
    return "Khoảng thời gian báo cáo tối đa là 366 ngày.";
  }
  return null;
}

export function shiftIsoDate(isoDate: string, deltaDays: number): string {
  const ts = parseIsoDateUtc(isoDate);
  if (ts === null) return isoDate;
  const shifted = new Date(ts + deltaDays * MS_PER_DAY);
  const y = shifted.getUTCFullYear();
  const m = String(shifted.getUTCMonth() + 1).padStart(2, "0");
  const d = String(shifted.getUTCDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function todayVietnamIso(): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Ho_Chi_Minh",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const get = (type: string) => parts.find((p) => p.type === type)?.value ?? "";
  return `${get("year")}-${get("month")}-${get("day")}`;
}

export function fallbackExportFilename(
  reportType: ReportType,
  format: ExportFormat,
  fromDate: string,
  toDate: string,
): string {
  return `bao-cao-${reportType}-${fromDate}-den-${toDate}.${format}`;
}

const RECOMMENDATION_LABELS: Record<RecommendationCohortKey, string> = {
  INVITE_RECOMMENDED: "Đề xuất mời PV",
  CONSIDER: "Cân nhắc",
  LOW_SCORE: "Điểm thấp",
  REVIEW_REQUIRED: "Cần HR xem xét",
  UNSCORED: "Chưa chấm được",
};

export function recommendationLabel(key: RecommendationCohortKey): string {
  return RECOMMENDATION_LABELS[key] ?? key;
}

const STAGE_LABELS: Record<FunnelStageKey, string> = {
  SUBMITTED: "Đã nộp hồ sơ",
  INVITED: "Được mời phỏng vấn",
  ATTENDED: "Tham gia phỏng vấn",
  PASSED: "Đạt phỏng vấn",
};

export function funnelStageLabel(key: FunnelStageKey): string {
  return STAGE_LABELS[key] ?? key;
}
