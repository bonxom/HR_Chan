import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it } from 'vitest';
import { aiSurfaceRoutes, renderAiSurface } from '@/test/aiUsageTestUtils';
import { errorResponse, jsonResponse, stubFetch } from '@/test/apiStub';
import { InterviewPrepPanel } from './InterviewPrepPanel';

it('keeps interviewer notes editable after accounting failure', async () => {
  const user = userEvent.setup();
  const { calls } = stubFetch(aiSurfaceRoutes({
    'GET /api/v1/interviews/7/prep': () => jsonResponse({ interview_id: 7, questions: null, notes: 'Original notes', model: null, generated_at: null, version: 1, can_edit: true }),
    'POST /api/v1/interviews/7/prep/generate': () => errorResponse(503, 'ai_accounting_unavailable', 'Generic'),
  }));
  renderAiSurface(<InterviewPrepPanel interviewId={7} />);
  const notes = await screen.findByLabelText('Ghi chú của tôi');
  await user.clear(notes);
  await user.type(notes, 'Keep my draft');
  await user.click(screen.getByRole('button', { name: 'Gợi ý câu hỏi bằng AI' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('AI tạm thời chưa sẵn sàng');
  expect(notes).toHaveValue('Keep my draft');
  expect(screen.getByRole('button', { name: 'Lưu ghi chú' })).toBeEnabled();
  expect(calls.filter(call => call.path.endsWith('/prep/generate'))).toHaveLength(1);
});
