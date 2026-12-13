import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { errorResponse, jsonResponse, stubFetch } from '@/test/apiStub';
import { adminUsageRoutes, renderAiUsage, usageBudgetFixture, usageSettingsFixture } from './testUtils';

describe('Budget and price controls', () => {
  it('acknowledges the original anomaly month after rollover', async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch(adminUsageRoutes({
      'GET /api/v1/admin/ai-usage/budget': () => jsonResponse(usageBudgetFixture({
        accounting_anomaly: true, blocked_reason: 'accounting_anomaly',
        anomaly_period_start: '2026-11-01',
      })),
      'POST /api/v1/admin/ai-usage/acknowledge-anomaly': () => jsonResponse({
        settings: usageSettingsFixture({ version: 2 }), budget: usageBudgetFixture(),
      }),
    }));
    renderAiUsage();
    await user.click(await screen.findByRole('checkbox', { name: 'Tôi đã kiểm tra và khắc phục cấu hình giới hạn token.' }));
    await user.click(screen.getByRole('button', { name: 'Xác nhận đã kiểm tra bất thường' }));
    await waitFor(() => expect(calls.find(call => call.method === 'POST' && call.path.endsWith('/acknowledge-anomaly'))?.body).toEqual({
      period_start: '2026-11-01', expected_version: 1,
    }));
  });

  it('sends a decimal string and version when updating the monthly budget', async () => {
    const user = userEvent.setup();
    let saved = false;
    const { calls } = stubFetch(adminUsageRoutes({
      'GET /api/v1/admin/ai-usage/settings': () => jsonResponse(usageSettingsFixture(saved ? { version: 2, monthly_limit_usd: '150' } : {})),
      'GET /api/v1/admin/ai-usage/budget': () => jsonResponse(usageBudgetFixture(saved ? { limit_usd: '150' } : {})),
      'PUT /api/v1/admin/ai-usage/budget': () => { saved = true; return jsonResponse({ settings: usageSettingsFixture({ version: 2, monthly_limit_usd: '150' }), budget: usageBudgetFixture({ limit_usd: '150' }) }); },
    }));
    renderAiUsage();
    const input = await screen.findByLabelText('Ngân sách tháng (USD)');
    await user.clear(input);
    await user.type(input, '150');
    await user.click(screen.getByRole('button', { name: 'Lưu ngân sách' }));
    await screen.findByText('Đã lưu cấu hình AI.');
    expect(calls.find(call => call.method === 'PUT' && call.path.endsWith('/budget'))?.body).toEqual({ monthly_limit_usd: '150', expected_version: 1 });
    await waitFor(() => expect(screen.getByTestId('ai-budget-limit')).toHaveTextContent('$150.00'));
  });

  it('preserves edits on a conflict and never retries the write', async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch(adminUsageRoutes({ 'PUT /api/v1/admin/ai-usage/budget': () => errorResponse(409, 'ai_settings_conflict', 'Changed') }));
    renderAiUsage();
    const input = await screen.findByLabelText('Ngân sách tháng (USD)');
    await user.clear(input);
    await user.type(input, '200');
    await user.click(screen.getByRole('button', { name: 'Lưu ngân sách' }));
    await screen.findByText('Cấu hình đã thay đổi. Tải lại trước khi lưu.');
    expect(input).toHaveValue('200');
    expect(calls.filter(call => call.method === 'PUT')).toHaveLength(1);
    expect(screen.getByRole('button', { name: 'Tải lại cấu hình' })).toBeVisible();
  });

  it('rejects prices with excessive precision before sending', async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch(adminUsageRoutes());
    renderAiUsage();
    const input = await screen.findByLabelText('Input thường');
    await user.clear(input);
    await user.type(input, '0.0000001');
    await user.click(screen.getByRole('button', { name: 'Lưu đơn giá mặc định' }));
    expect(await screen.findByText(/Giá phải từ 0 đến 1,000,000/)).toBeVisible();
    expect(calls.filter(call => call.method === 'PUT')).toHaveLength(0);
  });
});
