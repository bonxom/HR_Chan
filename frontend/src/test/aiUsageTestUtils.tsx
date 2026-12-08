import type { ReactNode } from 'react';
import { render } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter } from 'react-router';
import { AuthProvider } from '@/features/auth/AuthProvider';
import { CSRF_ROUTE, jsonResponse, type RouteHandler } from './apiStub';
import { accountJson } from './fixtures';

export function aiSurfaceRoutes(routes: Record<string, RouteHandler>) {
  const account = accountJson({ roles: ['HR', 'INTERVIEWER'] });
  return { ...CSRF_ROUTE,
    'POST /api/v1/auth/refresh': () => jsonResponse({ access_token: 'employee-token', token_type: 'bearer', expires_in: 300, account }),
    'GET /api/v1/auth/me': () => jsonResponse(account), ...routes };
}
export function renderAiSurface(children: ReactNode) {
  return render(<QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } })}>
    <AuthProvider><MemoryRouter>{children}</MemoryRouter></AuthProvider>
  </QueryClientProvider>);
}
