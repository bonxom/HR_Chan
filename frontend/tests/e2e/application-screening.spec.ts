import { expect, test } from '@playwright/test';

// Request-stub regression only. The default playwright.config.ts still runs the
// database-resetting global setup; use a setup-free config to run this in isolation.
const account = {
  id: '11111111-1111-4111-8111-111111111111',
  full_name: 'HR Screening Test',
  email: 'hr.screening@example.test',
  account_type: 'EMPLOYEE',
  roles: ['HR'],
  status: 'ACTIVE',
  created_at: '2026-11-01T08:00:00Z',
  last_login_at: null,
};
const application = {
  id: 42,
  candidate_id: 7,
  candidate_name: 'Ứng viên Screening Test',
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
const detail = {
  ...application,
  criteria_set_id: 5,
  criteria_version_no: 3,
  review_due_at: null,
  ai_result: {
    schema_version: 1,
    prompt_version: 'cv-scorer-v1',
    model: 'scripted-test',
    scored_at: '2026-11-25T03:01:00Z',
    criteria_set_id: 5,
    criteria_version_no: 3,
    job_threshold: '80.00',
    recommendation: 'INVITE_RECOMMENDED',
    reason_codes: ['threshold_met'],
    criteria: [
      {
        criterion_id: 11,
        name: 'Python',
        description: 'Phát triển API',
        weight: '100.00',
        is_mandatory: true,
        threshold: '80.00',
        score: '85.50',
        contribution: '85.50',
        explanation: 'Có kinh nghiệm API.',
        evidence_quote: 'Built Python APIs for a synthetic project.',
        meets_mandatory: true,
      },
    ],
  },
};

test('HR reviews saved screening evidence with server filters and disabled decisions', async ({
  page,
}) => {
  const queries: URLSearchParams[] = [];
  const writes: string[] = [];
  let detailRequests = 0;
  await page.route('**/api/v1/**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    const reply = (json: unknown, status = 200) => route.fulfill({ status, json });
    if (url.pathname === '/api/v1/auth/csrf') return reply({ csrf_token: 'fixture.csrf' });
    if (url.pathname === '/api/v1/auth/refresh')
      return reply({
        access_token: 'fixture-hr-token',
        token_type: 'bearer',
        expires_in: 300,
        account,
      });
    if (url.pathname === '/api/v1/auth/me') return reply(account);
    if (url.pathname === '/api/v1/auth/activity') return route.fulfill({ status: 204 });
    if (url.pathname.startsWith('/api/v1/applications')) {
      if (request.method() !== 'GET') {
        writes.push(request.method() + ' ' + url.pathname);
        return reply({ error: { code: 'unexpected_mutation', message: 'Read only' } }, 405);
      }
      expect(request.headers().authorization).toBe('Bearer fixture-hr-token');
      if (url.pathname === '/api/v1/applications/42') {
        detailRequests++;
        return reply(detail);
      }
      if (url.pathname === '/api/v1/applications') {
        queries.push(url.searchParams);
        return reply({
          items: [application],
          total: 1,
          page: Number(url.searchParams.get('page') ?? 1),
          page_size: 20,
          counts: { all: 3, pending_hr_review: 1, interviews: 1, probation: 1 },
        });
      }
    }
    return reply(
      { error: { code: 'unexpected_request', message: 'No fixture for this request' } },
      404,
    );
  });
  await page.goto('/app/hr/applications');
  await expect(page.getByText('Ứng viên Screening Test', { exact: true })).toBeVisible();
  expect(detailRequests).toBe(0);
  await page.getByRole('searchbox', { name: 'Tìm hồ sơ' }).fill('screening@example.test');
  await page.getByRole('button', { name: 'Chờ HR duyệt (1)' }).click();
  await expect
    .poll(() =>
      queries.some(
        (q) =>
          q.get('q') === 'screening@example.test' &&
          q.get('status_group') === 'PENDING_HR_REVIEW' &&
          q.get('page') === '1',
      ),
    )
    .toBe(true);
  await expect(page.getByText('✨ Gợi ý: Mời phỏng vấn')).toBeVisible();
  await expect(page.getByText('85.5 / 100')).toBeVisible();
  await expect(page.getByText('Ngưỡng 80', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Xét duyệt & Giải trình' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByText('Built Python APIs for a synthetic project.')).toBeVisible();
  await expect(dialog.getByText('Phiên bản tiêu chí: 3')).toBeVisible();
  await expect(dialog.getByText('Đạt tiêu chí bắt buộc')).toBeVisible();
  await expect(dialog.getByRole('progressbar', { name: 'Điểm Python' })).toHaveAttribute(
    'aria-valuenow',
    '85.5',
  );
  await expect(dialog.getByRole('button', { name: 'Từ chối hồ sơ' })).toBeDisabled();
  await expect(dialog.getByRole('button', { name: 'Duyệt Đạt & Mời Phỏng vấn' })).toBeDisabled();
  await expect(
    dialog.getByText('Chức năng quyết định hồ sơ sẽ được triển khai ở giai đoạn tiếp theo.'),
  ).toBeVisible();
  expect(writes).toEqual([]);
  expect(detailRequests).toBeGreaterThan(0);
  await dialog.getByRole('button', { name: 'Đóng', exact: true }).click();
  await expect(dialog).not.toBeVisible();
});
