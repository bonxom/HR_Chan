import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { aiSurfaceRoutes, renderAiSurface } from '@/test/aiUsageTestUtils';
import { errorResponse, stubFetch } from '@/test/apiStub';
import { AiDraftPanel } from './AiDraftPanel';

it('retains the HR brief after budget denial without retrying generation', async () => {
  const user = userEvent.setup();
  const onDraft = vi.fn();
  const { calls } = stubFetch(aiSurfaceRoutes({ 'POST /api/v1/jobs/draft': () => errorResponse(409, 'ai_budget_exceeded', 'Budget exceeded') }));
  renderAiSurface(<AiDraftPanel departments={[{ id: 1, name: 'Engineering', isActive: true }]} initial={{ title: 'Backend Engineer', departmentId: '1', workMode: 'Hybrid' }} onDraft={onDraft} />);
  await user.click(screen.getByRole('button', { name: 'Sinh nháp bằng AI' }));
  await user.type(screen.getByLabelText('Cấp bậc'), 'Senior');
  await user.type(screen.getByLabelText('Kỹ năng chính'), 'Python');
  await user.click(screen.getByRole('button', { name: 'Tạo nháp' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Ngân sách AI hiện không đủ');
  expect(screen.getByLabelText('Vị trí cần tuyển')).toHaveValue('Backend Engineer');
  expect(screen.getByLabelText('Kỹ năng chính')).toHaveValue('Python');
  expect(onDraft).not.toHaveBeenCalled();
  expect(calls.filter(call => call.path.endsWith('/jobs/draft'))).toHaveLength(1);
});
