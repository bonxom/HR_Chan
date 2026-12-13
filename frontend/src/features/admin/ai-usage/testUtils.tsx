import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router';
import { render } from '@testing-library/react';
import { AuthProvider } from '@/features/auth/AuthProvider';
import { CSRF_ROUTE, jsonResponse, type RouteHandler } from '@/test/apiStub';
import { adminAccountJson } from '@/test/fixtures';
import { AiUsagePage } from './AiUsagePage';
import type { AiBudget, AiSettings, UsageCall, UsageSummary, UsageTotals } from './types';

export const rates = { input_rate: '0.300000', cache_read_rate: '0.006000', cache_write_rate: '0.300000', output_rate: '1.200000' };
export const totals: UsageTotals = {
  dispatched_calls: 1, blocked_attempts: 0, provider_error_count: 0, unknown_usage_count: 0,
  usage_charged_usd: '0.000005400000', provisional_charged_usd: '0.000000000000',
  input_tokens: 10, output_tokens: 2, cache_read_tokens: null, cache_write_tokens: 0,
  cache_known_calls: 0, cache_coverage: '0', confirmed_cache_hit_ratio: null,
};
export function usageBudgetFixture(overrides: Partial<AiBudget> = {}): AiBudget {
  return { ...totals, period_start: '2026-12-01', starts_at: '2026-11-30T17:00:00Z',
    ends_at: '2026-12-31T17:00:00Z', timezone: 'Asia/Ho_Chi_Minh', currency: 'USD',
    limit_usd: '100.000000000000', reserved_usd: '0.000000000000', available_usd: '99.999994600000',
    accounting_anomaly: false, anomaly_period_start: null, blocked_reason: null, ...overrides };
}
export function usageSummaryFixture(overrides: Partial<UsageSummary> = {}): UsageSummary {
  const group = { ...totals, key: '2026-12-08', label: '2026-12-08' };
  return { from_ts: '2026-11-30T17:00:00Z', to_ts: '2026-12-31T17:00:00Z',
    timezone: 'Asia/Ho_Chi_Minh', totals, daily: [group],
    by_operation: [{ ...totals, key: 'job_draft', label: 'job_draft' }], by_model: [], by_actor: [], ...overrides };
}
export function usageCallFixture(overrides: Partial<UsageCall> = {}): UsageCall {
  return { ...rates, id: '33333333-3333-4333-8333-333333333333', period_start: '2026-12-01',
    started_at: '2026-12-08T10:00:00Z', dispatched_at: '2026-12-08T10:00:00Z', finished_at: '2026-12-08T10:00:01Z',
    operation: 'job_draft', execution_source: 'API', actor_id: adminAccountJson().id, actor_name: 'Test HR',
    provider_key: 'a'.repeat(64), provider_alias: 'Configured AI provider', requested_model: 'synthetic-model',
    reported_model: null, price_revision_id: '44444444-4444-4444-8444-444444444444', reserved_usd: '0.334233600000',
    charged_usd: totals.usage_charged_usd, input_tokens: 10, output_tokens: 2, ordinary_input_tokens: null,
    cache_read_tokens: null, cache_write_tokens: 0, cache_detail: 'UNKNOWN', transport_status: 'SUCCEEDED',
    charge_basis: 'USAGE', duration_ms: 1000, error_code: null, ...overrides };
}
export function usageSettingsFixture(overrides: Partial<AiSettings> = {}): AiSettings {
  return { currency: 'USD', monthly_limit_usd: '100.000000000000', version: 1,
    tracking_started_at: '2026-12-08T00:00:00Z', default_price: { ...rates, revision_id: '44444444-4444-4444-8444-444444444444' },
    initial_prices: rates, overrides: [], configured_provider_key: 'a'.repeat(64), configured_model: 'synthetic-model',
    provider_alias: 'Configured AI provider', capability_ready: true, model_capabilities: null, ...overrides };
}
export function adminUsageRoutes(overrides: Record<string, RouteHandler> = {}) {
  return { ...CSRF_ROUTE,
    'POST /api/v1/auth/refresh': () => jsonResponse({ access_token: 'admin-token', token_type: 'bearer', expires_in: 300, account: adminAccountJson() }),
    'GET /api/v1/auth/me': () => jsonResponse(adminAccountJson()),
    'GET /api/v1/admin/ai-usage/settings': () => jsonResponse(usageSettingsFixture()),
    'GET /api/v1/admin/ai-usage/budget': () => jsonResponse(usageBudgetFixture()),
    'GET /api/v1/admin/ai-usage/summary': () => jsonResponse(usageSummaryFixture()),
    'GET /api/v1/admin/ai-usage/calls': () => jsonResponse({ items: [usageCallFixture()], next_cursor: null }),
    ...overrides };
}
export function renderAiUsage() {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })}>
    <AuthProvider><MemoryRouter><AiUsagePage /></MemoryRouter></AuthProvider>
  </QueryClientProvider>);
}
