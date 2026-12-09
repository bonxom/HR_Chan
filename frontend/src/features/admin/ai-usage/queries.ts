import { useInfiniteQuery, useQuery } from '@tanstack/react-query';
import { useAuth } from '@/features/auth/AuthProvider';
import { getAiBudget, getAiUsageSettings, getAiUsageSummary, listAiUsageCalls } from './api';
import type { UsageFilters } from './types';

export const aiUsageKeys = {
  settings: ['ai-usage', 'settings'] as const, budget: ['ai-usage', 'budget'] as const,
  summary: (filters: UsageFilters) => ['ai-usage', 'summary', filters] as const,
  calls: (filters: UsageFilters) => ['ai-usage', 'calls', filters] as const,
};
export function useAiUsageQueries(filters: UsageFilters) {
  const { authorized, status } = useAuth();
  const enabled = status === 'authenticated';
  return {
    settings: useQuery({ queryKey: aiUsageKeys.settings, queryFn: () => authorized(getAiUsageSettings), enabled, retry: false }),
    budget: useQuery({ queryKey: aiUsageKeys.budget, queryFn: () => authorized(getAiBudget), enabled, retry: false }),
    summary: useQuery({ queryKey: aiUsageKeys.summary(filters), queryFn: () => authorized(token => getAiUsageSummary(token, filters)), enabled, retry: false }),
    calls: useInfiniteQuery({ queryKey: aiUsageKeys.calls(filters), queryFn: ({ pageParam }) => authorized(token => listAiUsageCalls(token, filters, pageParam)),
      initialPageParam: null as string | null, getNextPageParam: last => last.next_cursor ?? undefined, enabled, retry: false }),
  };
}
