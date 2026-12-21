export type Operation = 'cv_parse' | 'cv_score' | 'job_draft' | 'candidate_compare' | 'interview_questions' | 'reschedule_extract'
  | 'job_query_rewrite' | 'job_match_explain' | 'job_embedding' | 'query_embedding'
  | 'cv_embedding' | 'talent_query_rewrite' | 'talent_match_explain' | 'probation_plan';
export type ExecutionSource = 'API' | 'WORKER' | 'PUBLIC';
export type CallStatus = 'RESERVED' | 'DISPATCHED' | 'SUCCEEDED' | 'FAILED' | 'UNKNOWN' | 'BLOCKED';
export interface PriceRates { input_rate: string; cache_read_rate: string; cache_write_rate: string; output_rate: string }
export interface PriceRevision extends PriceRates { revision_id: string }
export interface PriceOverride extends PriceRevision { provider_key: string; model: string }
export interface ModelCapabilities {
  context_window: number | null; max_output_tokens: number | null; input_ceiling: number | null;
  output_cap: number | null; output_parameter: string | null; source: string | null;
  status_reason: string | null; checked_at: string | null;
}
export interface AiSettings {
  currency: 'USD'; monthly_limit_usd: string; version: number; tracking_started_at: string;
  default_price: PriceRevision; initial_prices: PriceRates; overrides: PriceOverride[];
  configured_provider_key: string | null; configured_model: string | null; provider_alias: string; capability_ready: boolean;
  model_capabilities: ModelCapabilities | null;
}
export interface UsageTotals {
  dispatched_calls: number; blocked_attempts: number; provider_error_count: number; unknown_usage_count: number;
  usage_charged_usd: string; provisional_charged_usd: string;
  input_tokens: number | null; output_tokens: number | null; cache_read_tokens: number | null; cache_write_tokens: number | null;
  cache_known_calls: number; cache_coverage: string | null; confirmed_cache_hit_ratio: string | null;
}
export interface UsageGroup extends UsageTotals { key: string; label: string }
export interface UsageSummary {
  from_ts: string; to_ts: string; timezone: string; totals: UsageTotals;
  daily: UsageGroup[]; by_operation: UsageGroup[]; by_model: UsageGroup[]; by_actor: UsageGroup[];
}
export interface AiBudget extends UsageTotals {
  period_start: string; starts_at: string; ends_at: string; timezone: string; currency: 'USD';
  limit_usd: string; reserved_usd: string; available_usd: string; accounting_anomaly: boolean; blocked_reason: string | null;
  anomaly_period_start: string | null;
}
export interface UsageCall extends PriceRates {
  id: string; period_start: string; started_at: string; dispatched_at: string | null; finished_at: string | null;
  operation: Operation; execution_source: ExecutionSource; actor_id: string | null; actor_name: string | null;
  provider_key: string; provider_alias: string; requested_model: string; reported_model: string | null; price_revision_id: string;
  reserved_usd: string; charged_usd: string; input_tokens: number | null; output_tokens: number | null;
  ordinary_input_tokens: number | null; cache_read_tokens: number | null; cache_write_tokens: number | null;
  cache_detail: string; transport_status: CallStatus; charge_basis: string; duration_ms: number | null; error_code: string | null;
}
export interface UsageFilters {
  from?: string; to?: string; operation?: Operation; provider_key?: string; model?: string;
  actor_id?: string; execution_source?: ExecutionSource; status?: CallStatus;
}
export interface UsageCallPage { items: UsageCall[]; next_cursor: string | null }
export interface AiBudgetUpdate { monthly_limit_usd: string; expected_version: number }
export interface AiPriceUpdate extends PriceRates { expected_version: number }
export interface AiOverrideUpdate extends AiPriceUpdate { provider_key: string; model: string }
export interface AiOverrideDelete { provider_key: string; model: string; expected_version: number }
export interface AiMutationResult { settings: AiSettings; budget: AiBudget }

export const OPERATION_LABELS: Record<Operation, string> = {
  cv_parse: 'Đọc CV', cv_score: 'Chấm CV', job_draft: 'Soạn tin tuyển dụng',
  candidate_compare: 'So sánh ứng viên', interview_questions: 'Câu hỏi phỏng vấn', reschedule_extract: 'Phân tích đổi lịch',
  job_query_rewrite: 'Chuẩn hoá nhu cầu tìm việc', job_match_explain: 'Giải thích gợi ý việc làm',
  job_embedding: 'Vector hoá tin tuyển dụng', query_embedding: 'Vector hoá truy vấn tìm kiếm',
  cv_embedding: 'Vector hoá CV kho ứng viên', talent_query_rewrite: 'Chuẩn hoá yêu cầu tìm ứng viên',
  talent_match_explain: 'Giải thích ứng viên phù hợp',
  probation_plan: 'Kế hoạch thử việc',
};
export const STATUS_LABELS: Record<CallStatus, string> = {
  RESERVED: 'Đang giữ ngân sách', DISPATCHED: 'Đang gọi AI', SUCCEEDED: 'Đã nhận phản hồi',
  FAILED: 'Lỗi', UNKNOWN: 'Chưa xác định', BLOCKED: 'Đã chặn',
};
