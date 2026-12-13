import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { aiSurfaceRoutes, renderAiSurface } from '@/test/aiUsageTestUtils';
import { errorResponse, stubFetch } from '@/test/apiStub';
import { RescheduleAssistModal } from './RescheduleAssistModal';
import type { InterviewSummary } from './types';

it('keeps manual rescheduling available after budget denial', async () => {
  const user = userEvent.setup();
  const onManual = vi.fn();
  const item: InterviewSummary = {
    id: 7, applicationId: 2, interviewerId: 'iv-1', startAt: '2026-12-02T01:00:00Z', endAt: '2026-12-02T02:00:00Z',
    status: 'RESCHEDULE_REQUESTED', meetLink: null, candidateName: 'Synthetic candidate', jobTitle: 'Engineer', interviewerName: 'Interviewer',
    applicationStatus: 'INTERVIEW_INVITED', result: null, canEnterResult: false, rescheduleNote: 'Đổi lịch', applicationVersion: 1, canManage: true,
    rescheduleDueAt: null, resultDueAt: null, overdue: false,
  };
  const { calls } = stubFetch(aiSurfaceRoutes({ 'POST /api/v1/interviews/7/reschedule-suggestions': () => errorResponse(409, 'ai_budget_exceeded', 'Budget exceeded') }));
  renderAiSurface(<RescheduleAssistModal item={item} onClose={vi.fn()} onManual={onManual} />);
  expect(await screen.findByRole('alert')).toHaveTextContent('Ngân sách AI hiện không đủ');
  await user.click(screen.getByRole('button', { name: 'Chọn giờ khác' }));
  expect(onManual).toHaveBeenCalledOnce();
  expect(calls.filter(call => call.path.endsWith('/reschedule-suggestions'))).toHaveLength(1);
});
