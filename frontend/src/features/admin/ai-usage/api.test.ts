import { expect, it } from 'vitest';
import { jsonResponse, stubFetch } from '@/test/apiStub';
import { listAiUsageCalls, removeAiPriceOverride, upsertAiPriceOverride } from './api';
import { rates, usageBudgetFixture, usageSettingsFixture } from './testUtils';

it('encodes report filters and cursor without converting money', async () => {
  const { calls } = stubFetch({ 'GET /api/v1/admin/ai-usage/calls': () => jsonResponse({ items: [], next_cursor: null }) });
  await listAiUsageCalls('token', { model: 'some/model', execution_source: 'WORKER' }, 'opaque');
  expect(calls[0].path).toContain('model=some%2Fmodel');
  expect(calls[0].path).toContain('cursor=opaque');
  expect(calls[0].headers.authorization).toBe('Bearer token');
});

it('writes exact override scope and removes only its active pointer', async () => {
  const { calls } = stubFetch({
    'PUT /api/v1/admin/ai-usage/prices/override': () => jsonResponse({ settings: usageSettingsFixture(), budget: usageBudgetFixture() }),
    'DELETE /api/v1/admin/ai-usage/prices/override': () => jsonResponse({ settings: usageSettingsFixture(), budget: usageBudgetFixture() }),
  });
  await upsertAiPriceOverride('token', { ...rates, provider_key: 'a'.repeat(64), model: 'some-model', expected_version: 1 });
  await removeAiPriceOverride('token', { provider_key: 'a'.repeat(64), model: 'some-model', expected_version: 2 });
  expect(calls[0].body).toEqual({ ...rates, provider_key: 'a'.repeat(64), model: 'some-model', expected_version: 1 });
  expect(calls[1].body).toEqual({ provider_key: 'a'.repeat(64), model: 'some-model', expected_version: 2 });
});
