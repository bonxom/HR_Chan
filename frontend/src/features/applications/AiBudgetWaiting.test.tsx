import { render, screen } from '@testing-library/react';
import { expect, it } from 'vitest';
import { ScoreCell } from './display';

it('shows budget waiting without fabricated score or money', () => {
  render(<ScoreCell application={{ aiTotalScore: null, aiStatus: 'PENDING', aiBudgetWaitingSince: '2026-12-08T00:00:00Z', aiTemporarilyUnavailable: false }} />);
  expect(screen.getByText('Chờ ngân sách AI')).toBeVisible();
});
it('prioritizes unavailable accounting over budget exhaustion', () => {
  render(<ScoreCell application={{ aiTotalScore: null, aiStatus: 'PENDING', aiBudgetWaitingSince: '2026-12-08T00:00:00Z', aiTemporarilyUnavailable: true }} />);
  expect(screen.getByText('AI tạm thời chưa sẵn sàng')).toBeVisible();
});
