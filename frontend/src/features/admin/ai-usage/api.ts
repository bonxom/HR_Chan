import { ApiError, apiRequest } from '@/shared/services/client';
import type { AiBudget, AiSettings, UsageCallPage, UsageFilters, UsageSummary, AiBudgetUpdate, AiPriceUpdate, AiOverrideUpdate, AiOverrideDelete, AiMutationResult } from './types';

const BASE = '/api/v1/admin/ai-usage';
function query(filters: UsageFilters, cursor?: string | null) {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(filters)) if (value) params.set(key, value);
  if (cursor) params.set('cursor', cursor);
  return params.size ? `?${params}` : '';
}
export const getAiUsageSettings = (accessToken: string) => apiRequest<AiSettings>(`${BASE}/settings`, { accessToken });
export const getAiBudget = (accessToken: string) => apiRequest<AiBudget>(`${BASE}/budget`, { accessToken });
export const getAiUsageSummary = (accessToken: string, filters: UsageFilters) => apiRequest<UsageSummary>(`${BASE}/summary${query(filters)}`, { accessToken });
export const listAiUsageCalls = (accessToken: string, filters: UsageFilters, cursor?: string | null) => apiRequest<UsageCallPage>(`${BASE}/calls${query(filters, cursor)}`, { accessToken });
export const updateAiBudget = (accessToken: string, body: AiBudgetUpdate) => apiRequest<AiMutationResult>(`${BASE}/budget`, { method: 'PUT', accessToken, body });
export const updateAiDefaultPrice = (accessToken: string, body: AiPriceUpdate) => apiRequest<AiMutationResult>(`${BASE}/prices/default`, { method: 'PUT', accessToken, body });
export const upsertAiPriceOverride = (accessToken: string, body: AiOverrideUpdate) => apiRequest<AiMutationResult>(`${BASE}/prices/override`, { method: 'PUT', accessToken, body });
export const removeAiPriceOverride = (accessToken: string, body: AiOverrideDelete) => apiRequest<AiMutationResult>(`${BASE}/prices/override`, { method: 'DELETE', accessToken, body });
export const acknowledgeAiUsageAnomaly = (accessToken: string, body: { period_start: string; expected_version: number }) => apiRequest<AiMutationResult>(`${BASE}/acknowledge-anomaly`, { method: 'POST', accessToken, body });
export function describeUsageError(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 422) return 'Dữ liệu chưa hợp lệ. Vui lòng kiểm tra các giá trị đã nhập.';
    if (error.code === 'ai_settings_conflict') return 'Cấu hình đã thay đổi. Tải lại trước khi lưu.';
    return error.message;
  }
  return 'Không tải được dữ liệu AI. Vui lòng thử lại.';
}
