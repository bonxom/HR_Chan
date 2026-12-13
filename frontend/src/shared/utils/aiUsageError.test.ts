import { expect, it } from 'vitest';
import { ApiError } from '@/shared/services/client';
import { describeAiUsageError } from './aiUsageError';
import { describeJobError } from '@/features/jobs/api';
import { describeCompareError } from '@/features/applications/api';
import { describePrepError } from '@/features/interviews/api';

it.each([describeJobError, describeCompareError, describePrepError])('prioritizes accounting failures in AI feature messages', describe => {
  const error = new ApiError(503, 'ai_accounting_unavailable', 'Internal generic message');
  expect(describe(error)).toContain('AI tạm thời chưa sẵn sàng');
});
it('recognizes only accounting errors', () => {
  expect(describeAiUsageError(new Error('network'))).toBeNull();
  expect(describeAiUsageError(new ApiError(409, 'different_conflict', 'Changed'))).toBeNull();
});
