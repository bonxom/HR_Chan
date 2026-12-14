import { useState, type FormEvent } from 'react';
import { Button } from '@/shared/components/ui/Button';
import { Input } from '@/shared/components/ui/Input';
import { OPERATION_LABELS, STATUS_LABELS, type UsageFilters as Filters } from './types';

const selectClass = 'mt-1 block w-full rounded-control border border-line-strong bg-surface p-2 text-sm focus:ring-2 focus:ring-brand';
export function UsageFilters({ onApply }: { onApply: (filters: Filters) => void }) {
  const [draft, setDraft] = useState<Record<string, string>>({});
  function change(key: string, value: string) { setDraft(old => ({ ...old, [key]: value })); }
  function apply(event: FormEvent) {
    event.preventDefault();
    const filters = Object.fromEntries(Object.entries(draft).filter(([, value]) => value.trim()).map(([key, value]) =>
      [key, key === 'from' || key === 'to' ? `${value}T00:00:00+07:00` : value.trim()]));
    onApply(filters as Filters);
  }
  return <form onSubmit={apply} className="space-y-4">
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <Input label="Từ ngày" type="date" value={draft.from ?? ''} onChange={e => change('from', e.target.value)} />
      <Input label="Đến ngày (không gồm)" type="date" value={draft.to ?? ''} onChange={e => change('to', e.target.value)} />
      <label className="text-[13px] font-medium text-ink">Tính năng<select aria-label="Tính năng" className={selectClass} value={draft.operation ?? ''} onChange={e => change('operation', e.target.value)}>
        <option value="">Tất cả</option>{Object.entries(OPERATION_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select></label>
      <Input label="Model" value={draft.model ?? ''} onChange={e => change('model', e.target.value)} />
    </div>
    <details><summary className="cursor-pointer text-sm text-ink-muted">Bộ lọc nâng cao</summary><div className="mt-3 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
      <Input label="Provider key" value={draft.provider_key ?? ''} onChange={e => change('provider_key', e.target.value)} />
      <Input label="Người khởi tạo (UUID)" value={draft.actor_id ?? ''} onChange={e => change('actor_id', e.target.value)} />
      <label className="text-sm">Nguồn<select className={selectClass} value={draft.execution_source ?? ''} onChange={e => change('execution_source', e.target.value)}><option value="">Tất cả</option><option value="API">Người dùng</option><option value="WORKER">Worker</option><option value="PUBLIC">Ứng viên (công khai)</option></select></label>
      <label className="text-sm">Trạng thái<select className={selectClass} value={draft.status ?? ''} onChange={e => change('status', e.target.value)}><option value="">Tất cả</option>{Object.entries(STATUS_LABELS).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>
    </div></details>
    <div className="flex items-center gap-3"><Button type="submit" size="sm">Lọc</Button><Button type="button" variant="outline" size="sm" onClick={() => { setDraft({}); onApply({}); }}>Xóa lọc</Button><span className="text-xs text-ink-muted">Mặc định: tháng hiện tại · UTC+7</span></div>
  </form>;
}
