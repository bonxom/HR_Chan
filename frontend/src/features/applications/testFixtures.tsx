import type {
  ApplicationSummaryJson,
  CriterionResultJson,
  AiResultJson,
  ApplicationDetailJson,
  ApplicationPageJson,
} from './types';
import type { ReactNode } from 'react';
import { render } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AuthProvider } from '@/features/auth/AuthProvider';
import { CSRF_ROUTE, jsonResponse } from '@/test/apiStub';
import { accountJson } from '@/test/fixtures';

export const applicationJson: ApplicationSummaryJson = {
  id: 42,
  candidate_id: 7,
  candidate_name: 'Ứng viên kiểm thử',
  candidate_email: 'screening@example.test',
  candidate_phone: '0900000042',
  job_id: 9,
  job_title: 'Kỹ sư kiểm thử',
  department_name: 'Kỹ thuật',
  status: 'PENDING_HR_REVIEW',
  submitted_at: '2026-11-25T03:00:00Z',
  version: 2,
  ai_status: 'SCORED',
  ai_total_score: '85.50',
  job_threshold: '80.00',
  recommendation: 'INVITE_RECOMMENDED',
  ai_failure_reason: null,
};
export const criterionJson: CriterionResultJson = {
  criterion_id: 11,
  name: 'Python',
  description: 'Phát triển dịch vụ',
  weight: '60.00',
  is_mandatory: true,
  threshold: '80.00',
  score: '85.51',
  contribution: '51.31',
  explanation: 'Có kinh nghiệm phát triển API.',
  evidence_quote: 'Built Python APIs <script>alert(1)</script>',
  meets_mandatory: true,
};
export const resultJson: AiResultJson = {
  schema_version: 1,
  prompt_version: 'cv-scorer-v1',
  model: 'test-model',
  scored_at: '2026-11-25T03:01:00Z',
  criteria_set_id: 5,
  criteria_version_no: 3,
  job_threshold: '80.00',
  recommendation: 'INVITE_RECOMMENDED',
  reason_codes: ['threshold_met'],
  criteria: [
    criterionJson,
    {
      ...criterionJson,
      criterion_id: 12,
      name: 'SQL',
      description: 'Thiết kế dữ liệu',
      weight: '40.00',
      is_mandatory: false,
      threshold: null,
      score: '85.49',
      contribution: '34.20',
      explanation: 'Có kinh nghiệm SQL.',
      evidence_quote: 'Worked with relational databases.',
      meets_mandatory: null,
    },
  ],
};
export const detailJson: ApplicationDetailJson = {
  ...applicationJson,
  criteria_set_id: 5,
  criteria_version_no: 3,
  review_due_at: null,
  ai_result: resultJson,
};
export const pageJson: ApplicationPageJson = {
  items: [applicationJson],
  total: 41,
  page: 1,
  page_size: 20,
  counts: { all: 41, pending_hr_review: 24, interviews: 12, probation: 5 },
};
export function sessionRoutes() {
  const account = accountJson();
  return {
    ...CSRF_ROUTE,
    'POST /api/v1/auth/refresh': () =>
      jsonResponse({ access_token: 'hr-token', token_type: 'bearer', expires_in: 300, account }),
    'GET /api/v1/auth/me': () => jsonResponse(account),
  };
}
export function renderApplications(ui: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: 0 } } });
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>
      <AuthProvider>{children}</AuthProvider>
    </QueryClientProvider>
  );
  return { ...render(ui, { wrapper }), client };
}
