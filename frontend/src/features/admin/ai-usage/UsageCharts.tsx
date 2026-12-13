import { Card } from '@/shared/components/ui/Card';
import { formatTokens, formatUsd } from './format';
import { OPERATION_LABELS, type AiBudget, type Operation, type UsageGroup, type UsageSummary } from './types';

export function BudgetAllocation({ budget }: { budget: AiBudget }) {
  // Floating-point conversion is confined to drawing proportions, never accounting.
  const maximum = Number(budget.limit_usd);
  const parts = [
    { label: 'Đã tính', value: budget.usage_charged_usd, color: 'bg-brand' },
    { label: 'Tạm tính', value: budget.provisional_charged_usd, color: 'bg-amber-500' },
    { label: 'Đang giữ', value: budget.reserved_usd, color: 'bg-slate-400' },
  ];
  return <div className="space-y-3">
    <div role="img" aria-label="Phân bổ ngân sách: đã tính, tạm tính và đang giữ" className="flex h-3 overflow-hidden rounded-full bg-slate-100">
      {parts.map(part => <div key={part.label} title={`${part.label}: ${formatUsd(part.value)}`} className={part.color}
        style={{ width: `${maximum > 0 ? Math.min(100, Math.max(0, Number(part.value) / maximum * 100)) : 0}%` }} />)}
    </div>
    <div className="flex flex-wrap gap-x-5 gap-y-2 text-xs text-ink-muted">{parts.map(part => <span key={part.label} className="flex items-center gap-2"><span className={`h-2 w-2 rounded-full ${part.color}`} />{part.label}: <span className="font-mono tabular-nums text-ink">{formatUsd(part.value)}</span></span>)}</div>
  </div>;
}

function GroupTable({ title, rows, operations = false }: { title: string; rows: UsageGroup[]; operations?: boolean }) {
  return <Card className="min-w-0 overflow-x-auto p-4"><h3 className="mb-3 font-semibold text-ink">{title}</h3>
    {rows.length === 0 ? <p className="text-sm text-ink-muted">Chưa có dữ liệu.</p> : <table className="w-full text-left text-xs"><thead className="text-ink-muted"><tr><th className="py-2">Nhóm</th><th className="py-2">Lượt gọi</th><th className="py-2 text-right">Đã tính / tạm tính</th></tr></thead><tbody>{rows.map(row => <tr key={row.key} className="border-t border-line"><td className="max-w-48 break-words py-3 pr-2">{operations ? OPERATION_LABELS[row.key as Operation] ?? row.label : row.label}</td><td className="py-3 tabular-nums">{row.dispatched_calls}</td><td className="py-3 text-right font-mono tabular-nums">{formatUsd(row.usage_charged_usd)}<br /><span className="text-amber-700">{formatUsd(row.provisional_charged_usd)}</span></td></tr>)}</tbody></table>}
  </Card>;
}

export function UsageCharts({ summary }: { summary: UsageSummary }) {
  const rows = summary.daily;
  const maximum = Math.max(...rows.map(row => Number(row.usage_charged_usd) + Number(row.provisional_charged_usd)), 0.000000000001);
  const slot = 680 / Math.max(rows.length, 1);
  return <div className="space-y-4">
    <Card className="p-4"><div className="flex flex-wrap justify-between gap-2"><h3 className="font-semibold text-ink">Chi phí theo ngày</h3><p className="text-xs text-ink-muted">Xanh: đã tính · Vàng: tạm tính · UTC+7</p></div>
      {rows.length ? <><svg viewBox="0 0 700 160" role="img" aria-label="Biểu đồ chi phí AI theo ngày" className="mt-4 h-40 w-full"><line x1="10" x2="690" y1="130" y2="130" stroke="currentColor" className="text-line" />{rows.map((row, index) => {
        const known = Number(row.usage_charged_usd) / maximum * 110;
        const provisional = Number(row.provisional_charged_usd) / maximum * 110;
        return <g key={row.key}><title>{row.label}: {formatUsd(row.usage_charged_usd)} đã tính, {formatUsd(row.provisional_charged_usd)} tạm tính</title><rect x={10 + slot * index + 2} y={130 - known} width={Math.max(1, slot - 4)} height={known} className="fill-brand" /><rect x={10 + slot * index + 2} y={130 - known - provisional} width={Math.max(1, slot - 4)} height={provisional} className="fill-amber-500" /></g>;
      })}<text x="10" y="152" className="fill-ink-muted text-[10px]">{rows[0].label}</text><text x="690" y="152" textAnchor="end" className="fill-ink-muted text-[10px]">{rows[rows.length - 1].label}</text></svg>
      <details className="mt-2 text-xs text-ink-muted"><summary className="cursor-pointer">Xem bảng số liệu theo ngày</summary><table className="mt-3 w-full text-left"><thead><tr><th>Ngày</th><th>Input / output token</th><th>Đã tính</th><th>Tạm tính</th></tr></thead><tbody>{rows.map(row => <tr key={row.key}><td className="py-2">{row.label}</td><td>{formatTokens(row.input_tokens)} / {formatTokens(row.output_tokens)}</td><td>{formatUsd(row.usage_charged_usd)}</td><td>{formatUsd(row.provisional_charged_usd)}</td></tr>)}</tbody></table></details></> : <p className="py-8 text-center text-sm text-ink-muted">Chưa có dữ liệu trong khoảng này.</p>}
    </Card>
    <div className="grid gap-4 lg:grid-cols-3"><GroupTable title="Theo tính năng" rows={summary.by_operation} operations /><GroupTable title="Theo provider / model" rows={summary.by_model} /><GroupTable title="Theo người khởi tạo" rows={summary.by_actor} /></div>
  </div>;
}
