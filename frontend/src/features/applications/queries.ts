import { useQuery } from '@tanstack/react-query';
import { useAuth } from '@/features/auth/AuthProvider';
import { getApplication, listApplications } from './api';
import type { ApplicationFilters } from './types';

export const applicationKeys = {
  list: (filters: ApplicationFilters) => ['applications', 'list', filters] as const,
  detail: (id: number) => ['applications', 'detail', id] as const,
};
// Query's focus manager pauses interval requests in hidden tabs.
const refreshOptions = {
  staleTime: 0,
  retry: false,
  refetchInterval: 15_000,
  refetchIntervalInBackground: false,
  refetchOnWindowFocus: 'always' as const,
};
export function useApplications(filters: ApplicationFilters) {
  const { authorized, status } = useAuth();
  return useQuery({
    ...refreshOptions,
    queryKey: applicationKeys.list(filters),
    enabled: status === 'authenticated',
    queryFn: ({ signal }) => authorized((token) => listApplications(token, filters, signal)),
  });
}
export function useApplication(id: number) {
  const { authorized, status } = useAuth();
  return useQuery({
    ...refreshOptions,
    queryKey: applicationKeys.detail(id),
    enabled: status === 'authenticated',
    gcTime: 0,
    queryFn: ({ signal }) => authorized((token) => getApplication(token, id, signal)),
  });
}
