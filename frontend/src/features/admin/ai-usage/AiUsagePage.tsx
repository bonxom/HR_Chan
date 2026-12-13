import { useState } from 'react';
import { Activity, RefreshCw } from 'lucide-react';
import { useQueryClient } from '@tanstack/react-query';
import { Button } from '@/shared/components/ui/Button';
import { Card } from '@/shared/components/ui/Card';
import { describeUsageError } from './api';
import { formatCompanyTime, formatTokens, formatUsd } from './format';
import { aiUsageKeys, useAiUsageQueries } from './queries';
import { BudgetPricingForm } from './BudgetPricingForm';
import { ModelCapabilitiesPanel } from './ModelCapabilitiesPanel';
import { BudgetAllocation, UsageCharts } from './UsageCharts';
import { UsageFilters } from './UsageFilters';
import { UsageHistory } from './UsageHistory';
import type { UsageFilters as Filters } from './types';

const blockedLabels: Record<string, string> = {
  budget_exhausted: 'Đã hết ngân sách AI. Tăng hạn mức hoặc chờ kỳ ngân sách tiếp theo.',
  insufficient_reservation: 'Số dư hiện không đủ để giữ ngân sách cho một lượt gọi mới.',
  capability_unverified: 'AI chưa sẵn sàng. Cần xác minh cấu hình giới hạn token của provider.',
  accounting_anomaly: 'Có usage vượt giới hạn dự kiến. Cần kiểm tra cấu hình trước khi tiếp tục.',
};

export function AiUsagePage() {
  const [filters, setFilters] = useState<Filters>({});
  const queryClient = useQueryClient();
  const queries = useAiUsageQueries(filters);
  const budget = queries.budget.data;
  const totals = queries.summary.data?.totals;
  return <div className="space-y-6">
    <header className="flex flex-wrap items-start justify-between gap-4"><div><h2 className="flex items-center gap-2 text-xl font-extrabold text-ink"><Activity className="h-5 w-5 text-brand" />AI Usage</h2><p className="mt-1 text-sm text-ink-muted">Chi phí theo đơn giá Admin</p><p className="mt-1 text-xs text-ink-muted">Ngân sách chung toàn hệ thống · USD · UTC+7</p></div><Button variant="outline" size="sm" leftIcon={<RefreshCw className="h-4 w-4" />} onClick={() => void queryClient.invalidateQueries({ queryKey: ['ai-usage'] })}>Làm mới</Button></header>
    <Card className="space-y-4">
      {queries.budget.isPending ? <p role="status">Đang tải ngân sách…</p> : queries.budget.isError ? <p role="alert" className="text-danger-ink">{describeUsageError(queries.budget.error)}</p> : budget && <>
        <div className="flex flex-wrap justify-between gap-4"><div><p className="text-xs font-semibold uppercase tracking-wide text-ink-muted">Ngân sách tháng {budget.period_start.slice(0, 7)}</p><p data-testid="ai-budget-limit" className="mt-1 font-mono text-3xl font-semibold tabular-nums text-ink">{formatUsd(budget.limit_usd)}</p></div><div className="text-right"><p className="text-xs text-ink-muted">Còn khả dụng</p><p className="mt-1 font-mono text-2xl font-semibold tabular-nums text-brand-ink">{formatUsd(budget.available_usd)}</p><p className="mt-1 text-xs text-ink-muted">Kỳ mới: {formatCompanyTime(budget.ends_at)}</p></div></div>
        <BudgetAllocation budget={budget} />
        {budget.blocked_reason && <p role="status" className="rounded-control bg-amber-50 px-3 py-2 text-sm text-amber-900">{blockedLabels[budget.blocked_reason] ?? 'AI tạm thời chưa sẵn sàng.'}</p>}
        <p className="text-xs leading-relaxed text-ink-muted">Chi phí tạm tính giữ mức tối đa đã dự trù khi provider chưa trả usage. Ngân sách đang giữ dành cho lượt gọi chưa hoàn tất. Các khoản này được tính vào hạn mức.</p>
      </>}
    </Card>
    {queries.settings.data && <ModelCapabilitiesPanel settings={queries.settings.data} />}
    <Card className="p-4"><UsageFilters onApply={setFilters} /></Card>
    {queries.summary.isError ? <p role="alert" className="text-sm text-danger-ink">{describeUsageError(queries.summary.error)}</p> : queries.summary.isPending ? <p role="status" className="text-sm text-ink-muted">Đang tải báo cáo…</p> : queries.summary.data && <>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{[
        ['Lượt gọi provider', String(totals?.dispatched_calls ?? 0)], ['Input token', formatTokens(totals?.input_tokens ?? null)],
        ['Output token', formatTokens(totals?.output_tokens ?? null)], ['Lỗi / đã chặn', `${totals?.provider_error_count ?? 0} / ${totals?.blocked_attempts ?? 0}`],
      ].map(([label, value]) => <Card className="p-4" key={label}><p className="text-xs text-ink-muted">{label}</p><p className="mt-2 font-mono text-xl font-semibold tabular-nums text-ink">{value}</p></Card>)}</div>
      <p className="text-xs text-ink-muted">Cache đọc xác nhận: {formatTokens(totals?.cache_read_tokens ?? null)} token · Có đầy đủ chi tiết cache: {totals?.cache_known_calls ?? 0}/{totals?.dispatched_calls ?? 0} lượt · Usage chưa xác định: {totals?.unknown_usage_count ?? 0} lượt</p>
      <UsageCharts summary={queries.summary.data} />
    </>}
    <UsageHistory rows={queries.calls.data?.pages.flatMap(page => page.items) ?? []} loading={queries.calls.isPending} error={queries.calls.isError ? describeUsageError(queries.calls.error) : null} hasMore={queries.calls.hasNextPage} fetchingMore={queries.calls.isFetchingNextPage} onMore={() => void queries.calls.fetchNextPage()} />
    {queries.settings.data && budget && <BudgetPricingForm settings={queries.settings.data} budget={budget} onSaved={result => {
      queryClient.setQueryData(aiUsageKeys.settings, result.settings);
      queryClient.setQueryData(aiUsageKeys.budget, result.budget);
      void queryClient.invalidateQueries({ queryKey: ['ai-usage'] });
    }} />}
    {queries.settings.isError ? <p role="alert" className="text-sm text-danger-ink">{describeUsageError(queries.settings.error)}</p> : queries.settings.data && <p className="text-xs text-ink-muted">Bắt đầu ghi nhận: {formatCompanyTime(queries.settings.data.tracking_started_at)}. Không bao gồm chi phí trước thời điểm này.</p>}
  </div>;
}
