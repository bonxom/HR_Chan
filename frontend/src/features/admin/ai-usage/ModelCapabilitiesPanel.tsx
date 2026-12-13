import { Card } from '@/shared/components/ui/Card';
import { formatCompanyTime, formatTokens } from './format';
import type { AiSettings } from './types';

const reasons: Record<string, string> = {
  not_checked: 'Chưa đọc thông số model.',
  metadata_missing: 'Provider / proxy chưa cung cấp đủ giới hạn token.',
  model_not_found: 'Không tìm thấy model đang cấu hình trong danh sách provider / proxy.',
  metadata_invalid: 'Thông số model không hợp lệ hoặc không nhất quán.',
  output_limit_unsupported: 'Model chưa hỗ trợ tham số giới hạn output cần thiết.',
  provider_unavailable: 'Chưa kết nối được provider / proxy để đọc thông số.',
};

export function ModelCapabilitiesPanel({ settings }: { settings: AiSettings }) {
  const info=settings.model_capabilities;
  return <section aria-label="Thông số model AI"><Card className="space-y-4">
    <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="font-semibold text-ink">Thông số model AI</h3><span className="text-xs text-ink-muted">Chỉ xem · Hệ thống tự cập nhật</span></div>
    <dl className="grid gap-4 text-sm sm:grid-cols-2 lg:grid-cols-3">
      <div><dt className="text-xs text-ink-muted">Model đang dùng</dt><dd className="mt-1 break-all font-mono">{settings.configured_model ?? 'Chưa cấu hình'}</dd></div>
      <div><dt className="text-xs text-ink-muted">Context tối đa của model</dt><dd className="mt-1 font-mono">{formatTokens(info?.context_window ?? null)}</dd></div>
      <div><dt className="text-xs text-ink-muted">Output tối đa của model</dt><dd className="mt-1 font-mono">{formatTokens(info?.max_output_tokens ?? null)}</dd></div>
      <div><dt className="text-xs text-ink-muted">Giới hạn input dùng dự trù ngân sách</dt><dd className="mt-1 font-mono">{formatTokens(info?.input_ceiling ?? null)}</dd></div>
      <div><dt className="text-xs text-ink-muted">Giới hạn output mỗi lượt gọi</dt><dd className="mt-1 font-mono">{formatTokens(info?.output_cap ?? null)}</dd></div>
      <div><dt className="text-xs text-ink-muted">Tham số giới hạn đang dùng</dt><dd className="mt-1 font-mono">{info?.output_parameter ?? 'Chưa xác định'}</dd></div>
    </dl>
    <p className="text-xs text-ink-muted">{info?.source === 'models' ? 'Tự lấy từ provider / proxy' : info?.source === 'catalogue' ? 'Theo danh mục model của hệ thống' : 'Chưa có nguồn thông số'}{info?.checked_at && ` · Kiểm tra: ${formatCompanyTime(info.checked_at)}`}</p>
    <p role="status" className={`text-sm ${settings.capability_ready ? 'text-brand-ink' : 'text-amber-800'}`}>{settings.capability_ready ? 'Đã xác định giới hạn token cho kiểm soát ngân sách.' : reasons[info?.status_reason ?? ''] ?? 'AI chưa được cấu hình.'}</p>
  </Card></section>;
}
