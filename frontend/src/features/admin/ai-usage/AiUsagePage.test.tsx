import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { errorResponse, jsonResponse, stubFetch } from '@/test/apiStub';
import { adminUsageRoutes, renderAiUsage, usageCallFixture, usageSettingsFixture } from './testUtils';

describe('AI Usage', () => {
  it('shows automatically discovered model capabilities as read-only values', async () => {
    stubFetch(adminUsageRoutes({ 'GET /api/v1/admin/ai-usage/settings': () => jsonResponse(usageSettingsFixture({
      configured_model: 'th/deepseek-v4.1-flash:free',
      model_capabilities: {context_window:1000000, max_output_tokens:128000, input_ceiling:1000000,
        output_cap:16384, output_parameter:'max_tokens', source:'models', status_reason:null,
        checked_at:'2026-12-10T00:00:00Z'},
    })) }));
    renderAiUsage();
    const panel=await screen.findByRole('region', {name:'Thông số model AI'});
    expect(panel).toHaveTextContent('1.000.000');
    expect(panel).toHaveTextContent('128.000');
    expect(panel).toHaveTextContent('16.384');
    expect(panel).toHaveTextContent('Tự lấy từ provider / proxy');
    expect(panel.querySelector('input,select,textarea')).toBeNull();
  });

  it('shows real totals and distinguishes absent cache data', async () => {
    stubFetch(adminUsageRoutes());
    renderAiUsage();
    expect(await screen.findByText('Không có dữ liệu cache')).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: 'AI Usage' })).toBeInTheDocument();
    expect(screen.getByText('Chi phí theo đơn giá Admin')).toBeInTheDocument();
    expect(screen.getByTestId('ai-budget-limit')).toHaveTextContent('$100.00');
  });

  it('filters history without narrowing the budget card', async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch(adminUsageRoutes());
    renderAiUsage();
    await screen.findByText('Không có dữ liệu cache');
    await user.type(screen.getByLabelText('Model'), 'another-model');
    await user.click(screen.getByRole('button', { name: 'Lọc' }));
    expect(calls.some(call => call.path.includes('/calls?model=another-model'))).toBe(true);
    expect(calls.filter(call => call.path.startsWith('/api/v1/admin/ai-usage/budget')).every(call => !call.path.includes('?'))).toBe(true);
  });

  it('paginates with a cursor and keeps price snapshots', async () => {
    const user = userEvent.setup();
    const { calls } = stubFetch(adminUsageRoutes({
      'GET /api/v1/admin/ai-usage/calls': request => jsonResponse(request.path.includes('cursor=')
        ? { items: [], next_cursor: null }
        : { items: [usageCallFixture()], next_cursor: 'opaque-cursor' }),
    }));
    renderAiUsage();
    await user.click(await screen.findByRole('button', { name: 'Tải thêm' }));
    expect(calls.some(call => call.path.includes('cursor=opaque-cursor'))).toBe(true);
    await user.click(screen.getByText('Đơn giá áp dụng'));
    expect(screen.getByText(/0.006000/)).toBeInTheDocument();
  });

  it('shows an error without presenting failed history as empty', async () => {
    stubFetch(adminUsageRoutes({ 'GET /api/v1/admin/ai-usage/calls': () => errorResponse(503, 'ai_accounting_unavailable', 'Tạm thời chưa sẵn sàng') }));
    renderAiUsage();
    expect(await screen.findByText('Tạm thời chưa sẵn sàng')).toBeInTheDocument();
    expect(screen.queryByText('Chưa có lượt gọi phù hợp.')).not.toBeInTheDocument();
  });
});
