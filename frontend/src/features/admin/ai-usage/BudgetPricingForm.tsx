import { useState, type FormEvent } from 'react';
import { useMutation, useQueryClient } from '@tanstack/react-query';
import { useAuth } from '@/features/auth/AuthProvider';
import { ApiError } from '@/shared/services/client';
import { Button } from '@/shared/components/ui/Button';
import { Input } from '@/shared/components/ui/Input';
import { Card } from '@/shared/components/ui/Card';
import { acknowledgeAiUsageAnomaly, describeUsageError, getAiUsageSettings, removeAiPriceOverride, updateAiBudget, updateAiDefaultPrice, upsertAiPriceOverride } from './api';
import { formatUsd, validDecimal } from './format';
import { aiUsageKeys } from './queries';
import type { AiBudget, AiBudgetUpdate, AiMutationResult, AiOverrideDelete, AiOverrideUpdate, AiPriceUpdate, AiSettings, PriceRates } from './types';

type Action = { kind: 'budget'; body: AiBudgetUpdate } | { kind: 'default'; body: AiPriceUpdate }
  | { kind: 'override'; body: AiOverrideUpdate } | { kind: 'remove'; body: AiOverrideDelete }
  | { kind: 'acknowledge'; body: { period_start: string; expected_version: number } };
const priceLabels: Record<keyof PriceRates, string> = { input_rate: 'Input thường', cache_read_rate: 'Cache đọc', cache_write_rate: 'Cache ghi', output_rate: 'Output' };
const pickRates = (rates: PriceRates): PriceRates => ({ input_rate: rates.input_rate, cache_read_rate: rates.cache_read_rate, cache_write_rate: rates.cache_write_rate, output_rate: rates.output_rate });

function PriceInputs({ value, onChange, suffix = '' }: { value: PriceRates; onChange: (value: PriceRates) => void; suffix?: string }) {
  return <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{(Object.keys(priceLabels) as (keyof PriceRates)[]).map(key => <Input key={key} label={`${priceLabels[key]}${suffix}`} inputMode="decimal" value={value[key]} onChange={event => onChange({ ...value, [key]: event.target.value })} />)}</div>;
}

export function BudgetPricingForm({ settings, budget, onSaved }: { settings: AiSettings; budget: AiBudget; onSaved: (result: AiMutationResult) => void }) {
  const { authorized } = useAuth();
  const queryClient = useQueryClient();
  const [version, setVersion] = useState(settings.version);
  const [limit, setLimit] = useState(settings.monthly_limit_usd);
  const [prices, setPrices] = useState<PriceRates>(() => pickRates(settings.default_price));
  const [overridePrices, setOverridePrices] = useState<PriceRates>(() => pickRates(settings.default_price));
  const [model, setModel] = useState(settings.configured_model ?? '');
  const [provider, setProvider] = useState(settings.configured_provider_key ?? '');
  const [message, setMessage] = useState<{ error: boolean; text: string } | null>(null);
  const [conflict, setConflict] = useState(false);
  const [reloading, setReloading] = useState(false);
  const [reviewed, setReviewed] = useState(false);
  const mutation = useMutation({
    mutationFn: (action: Action) => authorized(token => {
      switch (action.kind) {
        case 'budget': return updateAiBudget(token, action.body);
        case 'default': return updateAiDefaultPrice(token, action.body);
        case 'override': return upsertAiPriceOverride(token, action.body);
        case 'remove': return removeAiPriceOverride(token, action.body);
        case 'acknowledge': return acknowledgeAiUsageAnomaly(token, action.body);
      }
    }), retry: false,
    onSuccess: result => { setVersion(result.settings.version); setConflict(false); setMessage({ error: false, text: 'Đã lưu cấu hình AI.' }); onSaved(result); },
    onError: error => { setConflict(error instanceof ApiError && error.code === 'ai_settings_conflict'); setMessage({ error: true, text: describeUsageError(error) }); },
  });
  async function reload() {
    setReloading(true);
    try {
      const fresh = await authorized(getAiUsageSettings);
      setVersion(fresh.version); setLimit(fresh.monthly_limit_usd); setPrices(pickRates(fresh.default_price));
      setOverridePrices(pickRates(fresh.default_price)); setModel(fresh.configured_model ?? ''); setProvider(fresh.configured_provider_key ?? '');
      queryClient.setQueryData(aiUsageKeys.settings, fresh);
      setConflict(false); setMessage(null);
    } catch (error) { setMessage({ error: true, text: describeUsageError(error) }); }
    finally { setReloading(false); }
  }
  function submitPrices(event: FormEvent, override: boolean) {
    event.preventDefault();
    const rates = override ? overridePrices : prices;
    if (!Object.values(rates).every(value => validDecimal(value, 6))) { setMessage({ error: true, text: 'Giá phải từ 0 đến 1,000,000 và tối đa 6 chữ số thập phân.' }); return; }
    if (override) mutation.mutate({ kind: 'override', body: { ...rates, provider_key: provider, model: model.trim(), expected_version: version } });
    else mutation.mutate({ kind: 'default', body: { ...rates, expected_version: version } });
  }
  const providers = [...new Set([settings.configured_provider_key, ...settings.overrides.map(item => item.provider_key)].filter((key): key is string => !!key))];
  return <Card className="space-y-6">
    <div><h3 className="font-semibold text-ink">Ngân sách và đơn giá</h3><p className="mt-1 text-xs text-ink-muted">Giá áp dụng cho các lượt gọi mới. Lịch sử giữ nguyên đơn giá đã ghi nhận.</p></div>
    {message && <p role={message.error ? 'alert' : 'status'} className={`text-sm ${message.error ? 'text-danger-ink' : 'text-brand-ink'}`}>{message.text}</p>}
    {conflict && <Button variant="outline" size="sm" isLoading={reloading} onClick={() => void reload()}>Tải lại cấu hình</Button>}
    <form className="flex flex-wrap items-end gap-3" onSubmit={event => { event.preventDefault(); if (!validDecimal(limit, 12)) { setMessage({ error: true, text: 'Ngân sách phải từ 0 đến 1,000,000 USD, tối đa 12 chữ số thập phân.' }); return; } mutation.mutate({ kind: 'budget', body: { monthly_limit_usd: limit, expected_version: version } }); }}>
      <div className="w-full sm:max-w-xs"><Input label="Ngân sách tháng (USD)" inputMode="decimal" value={limit} onChange={event => setLimit(event.target.value)} helperText="Áp dụng tháng hiện tại và các kỳ sau." /></div><Button type="submit" size="sm" isLoading={mutation.isPending}>Lưu ngân sách</Button>
    </form>
    <form className="space-y-3 border-t border-line pt-5" onSubmit={event => submitPrices(event, false)}><div><h4 className="text-sm font-semibold text-ink">Đơn giá mặc định</h4><p className="text-xs text-ink-muted">USD / 1 triệu token · Dùng khi model chưa có giá riêng.</p></div><PriceInputs value={prices} onChange={setPrices} /><div className="flex flex-wrap gap-2"><Button type="submit" size="sm" isLoading={mutation.isPending}>Lưu đơn giá mặc định</Button><Button type="button" size="sm" variant="outline" onClick={() => setPrices(pickRates(settings.initial_prices))}>Điền giá ban đầu</Button></div></form>
    <form className="space-y-3 border-t border-line pt-5" onSubmit={event => submitPrices(event, true)}><h4 className="text-sm font-semibold text-ink">Giá riêng theo model</h4><div className="grid gap-3 sm:grid-cols-2"><label className="text-[13px] font-medium text-ink">Provider<select value={provider} onChange={event => setProvider(event.target.value)} className="mt-1 block w-full rounded-control border border-line-strong bg-surface p-2 text-sm"><option value="">Chọn provider</option>{providers.map((key, index) => <option key={key} value={key}>{key === settings.configured_provider_key ? settings.provider_alias : `Provider ${index + 1}`}</option>)}</select></label><Input label="Model áp dụng" required value={model} onChange={event => setModel(event.target.value)} /></div><PriceInputs value={overridePrices} onChange={setOverridePrices} suffix=" (model)" /><Button type="submit" size="sm" disabled={!provider} isLoading={mutation.isPending}>Lưu giá riêng</Button>
      {settings.overrides.length > 0 && <ul className="space-y-2">{settings.overrides.map(item => <li className="flex flex-wrap items-center justify-between gap-2 rounded-control bg-slate-50 p-3 text-xs" key={`${item.provider_key}:${item.model}`}><span className="font-mono">{item.model} · input {item.input_rate} / output {item.output_rate}</span><div className="flex gap-2"><Button type="button" variant="ghost" size="sm" onClick={() => { setProvider(item.provider_key); setModel(item.model); setOverridePrices(pickRates(item)); }}>Sửa</Button><Button type="button" variant="outline" size="sm" disabled={mutation.isPending} onClick={() => mutation.mutate({ kind: 'remove', body: { provider_key: item.provider_key, model: item.model, expected_version: version } })}>Dùng giá mặc định</Button></div></li>)}</ul>}
    </form>
    <div className="border-t border-line pt-4 text-xs text-ink-muted"><p>Giới hạn token của provider: {settings.capability_ready ? 'Đã xác minh' : 'Chưa xác minh'}. Chi phí tạm tính hiện tại: {formatUsd(budget.provisional_charged_usd)}.</p>{budget.accounting_anomaly && <div className="mt-3 space-y-3"><p>Bất thường kỳ {budget.anomaly_period_start ?? budget.period_start}.</p><label className="flex items-center gap-2"><input type="checkbox" checked={reviewed} onChange={event => setReviewed(event.target.checked)} />Tôi đã kiểm tra và khắc phục cấu hình giới hạn token.</label><Button size="sm" variant="outline" disabled={!reviewed || !settings.capability_ready || mutation.isPending} onClick={() => mutation.mutate({ kind: 'acknowledge', body: { period_start: budget.anomaly_period_start ?? budget.period_start, expected_version: version } })}>Xác nhận đã kiểm tra bất thường</Button></div>}</div>
  </Card>;
}
