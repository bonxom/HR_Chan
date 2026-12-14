import { Button } from '@/shared/components/ui/Button';
import { Card } from '@/shared/components/ui/Card';
import { formatCompanyTime, formatTokens, formatUsd } from './format';
import { OPERATION_LABELS, STATUS_LABELS, type UsageCall } from './types';

export function UsageHistory({ rows, loading, error, hasMore, fetchingMore, onMore }: {
  rows: UsageCall[]; loading: boolean; error: string | null; hasMore: boolean; fetchingMore: boolean; onMore: () => void;
}) {
  return <Card className="overflow-hidden p-0"><h3 className="border-b border-line px-4 py-4 font-semibold text-ink">Lịch sử từng lượt gọi</h3>
    {loading ? <p role="status" className="p-6 text-sm text-ink-muted">Đang tải lịch sử…</p> : error ? <p role="alert" className="p-6 text-sm text-danger-ink">{error}</p> : !rows.length ? <p className="p-6 text-sm text-ink-muted">Chưa có lượt gọi phù hợp.</p> : <div className="overflow-x-auto"><table className="w-full min-w-[900px] text-left text-xs"><thead className="bg-slate-50 text-ink-muted"><tr>{['Thời điểm / tính năng', 'Nguồn / người dùng', 'Model / provider', 'Token', 'Cache', 'Chi phí', 'Trạng thái'].map(label => <th key={label} className="px-4 py-3 font-medium">{label}</th>)}</tr></thead><tbody className="divide-y divide-line">{rows.map(call => <tr key={call.id}>
      <td className="px-4 py-4"><p className="mb-1 font-medium text-ink">{OPERATION_LABELS[call.operation]}</p><p className="text-ink-muted">{formatCompanyTime(call.started_at)}</p><details className="mt-2"><summary className="cursor-pointer text-brand-ink">Đơn giá áp dụng</summary><dl className="mt-2 space-y-1 font-mono text-[10px]"><div>Input: {call.input_rate}</div><div>Cache read: {call.cache_read_rate}</div><div>Cache write: {call.cache_write_rate}</div><div>Output: {call.output_rate}</div></dl><p className="mt-2 text-ink-muted">USD / 1 triệu token</p></details></td>
      <td className="px-4 py-4"><p>{call.execution_source === 'WORKER' ? 'Hệ thống' : call.execution_source === 'PUBLIC' ? 'Ứng viên (công khai)' : call.actor_name ?? 'Tài khoản đã xóa'}</p><p className="mt-1 text-ink-muted">{call.execution_source}</p></td>
      <td className="max-w-48 break-words px-4 py-4"><p className="font-mono">{call.requested_model}</p><p className="mt-1 text-ink-muted">{call.provider_alias}</p>{call.reported_model && call.reported_model !== call.requested_model && <p>Phản hồi: {call.reported_model}</p>}</td>
      <td className="px-4 py-4 tabular-nums"><p>Input: {formatTokens(call.input_tokens)}</p><p>Output: {formatTokens(call.output_tokens)}</p></td>
      <td className="px-4 py-4">{call.cache_read_tokens === null ? <p>Không có dữ liệu cache</p> : <p>Đọc: {formatTokens(call.cache_read_tokens)}</p>}<p className="mt-1 text-ink-muted">Ghi: {formatTokens(call.cache_write_tokens)}</p></td>
      <td className="px-4 py-4"><p className="font-mono tabular-nums">{formatUsd(call.charged_usd)}</p><p className={`mt-1 ${call.charge_basis === 'PROVISIONAL' ? 'text-amber-700' : 'text-ink-muted'}`}>{call.charge_basis === 'PROVISIONAL' ? 'Tạm tính' : call.charge_basis === 'RESERVED' ? 'Đang giữ' : call.charge_basis === 'ZERO' ? 'Không tính phí' : 'Theo usage'}</p><p className="mt-1 text-ink-muted">Giữ trước: {formatUsd(call.reserved_usd)}</p></td>
      <td className="px-4 py-4"><span className={`rounded-full px-2 py-1 ${call.transport_status === 'SUCCEEDED' ? 'bg-brand-soft text-brand-ink' : 'bg-slate-100 text-ink-muted'}`}>{STATUS_LABELS[call.transport_status]}</span><p className="mt-2 text-ink-muted">{call.duration_ms === null ? '—' : `${call.duration_ms} ms`}</p>{call.error_code && <p className="mt-1 font-mono text-[10px]">{call.error_code}</p>}</td>
    </tr>)}</tbody></table></div>}
    {hasMore && <div className="border-t border-line p-4 text-center"><Button variant="outline" size="sm" isLoading={fetchingMore} onClick={onMore}>Tải thêm</Button></div>}
  </Card>;
}
