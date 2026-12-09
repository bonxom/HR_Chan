import { expect, test, type Page } from '@playwright/test';
import { ADMIN_EMAIL, ADMIN_PASSWORD, apiBaseUrl, loginViaApi } from './support';

async function login(page: Page, email: string, password: string) {
  await page.goto('/login');
  await page.getByLabel('Email công việc').fill(email);
  await page.getByLabel('Mật khẩu', { exact: true }).fill(password);
  await page.getByRole('button', { name: 'Đăng nhập', exact: true }).click();
  await expect(page).toHaveURL(/\/app\//);
}

test('admin tracks a real synthetic AI call and blocks the next call at the shared limit', async ({ page, browser, request }) => {
  await login(page, ADMIN_EMAIL, ADMIN_PASSWORD);
  await page.goto('/app/admin/ai-usage');
  await expect(page.getByTestId('ai-budget-limit')).toContainText('$100.00');
  const capabilities = page.getByRole('region', {name:'Thông số model AI'});
  await expect(capabilities).toContainText('1.048.576');
  await expect(capabilities).toContainText('16.384');
  await expect(capabilities.locator('input,select,textarea')).toHaveCount(0);
  await page.getByLabel('Ngân sách tháng (USD)').fill('150');
  await page.getByRole('button', { name: 'Lưu ngân sách', exact: true }).click();
  await expect(page.getByTestId('ai-budget-limit')).toContainText('$150.00');
  const hrContext = await browser.newContext();
  const hr = await hrContext.newPage();
  try {
    await login(hr, 'dev.hr@sis.hust.edu.vn', 'dev-only-password');
    await hr.goto('/app/hr/jobs');
    await hr.getByRole('button', { name: 'Tạo tin tuyển dụng', exact: true }).click();
    await hr.getByRole('button', { name: 'Sinh nháp bằng AI' }).click();
    await hr.getByLabel('Vị trí cần tuyển').fill('Backend Engineer');
    await hr.getByLabel('Cấp bậc', { exact: true }).fill('Senior');
    await hr.getByLabel('Phòng ban cần tuyển').selectOption({ label: 'Phòng Kỹ thuật' });
    await hr.getByLabel('Hình thức', { exact: true }).fill('Hybrid');
    await hr.getByLabel('Kỹ năng chính').fill('Python, SQL');
    const first = hr.waitForResponse(response => response.url().endsWith('/api/v1/jobs/draft'));
    await hr.getByRole('button', { name: 'Tạo nháp', exact: true }).click();
    expect((await first).status()).toBe(200);
    await page.getByRole('button', { name: 'Làm mới', exact: true }).click();
    await expect(page.getByRole('cell', { name: 'Input: 2.000 Output: 500', exact: true })).toBeVisible();
    const metricsUrl = `${process.env.E2E_AI_PROVIDER_URL}/metrics`;
    expect((await (await request.get(metricsUrl)).json()).requests).toBe(1);
    const adminToken = await loginViaApi(ADMIN_EMAIL, ADMIN_PASSWORD);
    const headers = { Authorization: `Bearer ${adminToken}`, Origin: process.env.E2E_BASE_URL! };
    const budget = await (await request.get(`${apiBaseUrl}/api/v1/admin/ai-usage/budget`, { headers })).json();
    const settings = await (await request.get(`${apiBaseUrl}/api/v1/admin/ai-usage/settings`, { headers })).json();
    const limitResponse = await request.put(`${apiBaseUrl}/api/v1/admin/ai-usage/budget`, { headers,
      data: { monthly_limit_usd: budget.usage_charged_usd, expected_version: settings.version } });
    expect(limitResponse.status()).toBe(200);
    const second = hr.waitForResponse(response => response.url().endsWith('/api/v1/jobs/draft'));
    await hr.getByRole('button', { name: 'Tạo nháp', exact: true }).click();
    expect((await second).status()).toBe(409);
    await expect(hr.getByRole('alert')).toContainText('Ngân sách AI hiện không đủ');
    expect((await (await request.get(metricsUrl)).json()).requests).toBe(1);
    const hrToken = await loginViaApi('dev.hr@sis.hust.edu.vn', 'dev-only-password');
    expect((await request.get(`${apiBaseUrl}/api/v1/admin/ai-usage/calls`, { headers: { Authorization: `Bearer ${hrToken}` } })).status()).toBe(403);
    await page.getByRole('button', { name: 'Làm mới', exact: true }).click();
    await expect(page.getByRole('cell', { name: /^Đã chặn/ })).toBeVisible();
    await page.screenshot({ path: 'test-results/ai-usage-desktop.png' });
    await page.setViewportSize({ width: 390, height: 844 });
    await page.screenshot({ path: 'test-results/ai-usage-mobile.png' });
    await page.getByRole('heading', { name: 'Lịch sử từng lượt gọi', exact: true }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: 'test-results/ai-usage-mobile-history.png' });
  } finally {
    const token = await loginViaApi(ADMIN_EMAIL, ADMIN_PASSWORD);
    const headers = { Authorization: `Bearer ${token}`, Origin: process.env.E2E_BASE_URL! };
    const settings = await (await request.get(`${apiBaseUrl}/api/v1/admin/ai-usage/settings`, { headers })).json();
    await request.put(`${apiBaseUrl}/api/v1/admin/ai-usage/budget`, { headers, data: { monthly_limit_usd: '100', expected_version: settings.version } });
    await hrContext.close();
  }
});
