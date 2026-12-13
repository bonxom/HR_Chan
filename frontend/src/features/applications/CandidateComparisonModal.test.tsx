import { useState } from 'react';
import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { expect, it, vi } from 'vitest';
import { aiSurfaceRoutes, renderAiSurface } from '@/test/aiUsageTestUtils';
import { errorResponse, stubFetch } from '@/test/apiStub';
import { CandidateComparisonModal } from './CandidateComparisonModal';

it('keeps an accounting error on reopening without another paid request', async () => {
  const user = userEvent.setup();
  const { calls } = stubFetch(aiSurfaceRoutes({ 'POST /api/v1/applications/compare': () => errorResponse(409, 'ai_budget_exceeded', 'Budget exceeded') }));
  function Surface() {
    const [open, setOpen] = useState(true);
    return <><button onClick={() => setOpen(true)}>Mở so sánh</button>{open && <CandidateComparisonModal applicationIds={[1, 2]} onClose={() => setOpen(false)} onOpenApplication={vi.fn()} />}</>;
  }
  renderAiSurface(<Surface />);
  expect(await screen.findByRole('alert')).toHaveTextContent('Ngân sách AI hiện không đủ');
  await user.click(screen.getByRole('button', { name: /^Đóng$/ }));
  await user.click(screen.getByRole('button', { name: 'Mở so sánh' }));
  await screen.findByRole('alert');
  await waitFor(() => expect(calls.filter(call => call.path === '/api/v1/applications/compare')).toHaveLength(1));
});
