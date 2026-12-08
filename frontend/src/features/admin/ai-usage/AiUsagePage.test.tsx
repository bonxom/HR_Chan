import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { describe, expect, it } from 'vitest';
import { errorResponse, jsonResponse, stubFetch } from '@/test/apiStub';
import { adminUsageRoutes, renderAiUsage, usageCallFixture } from './testUtils';

describe('AI Usage', () => {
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
