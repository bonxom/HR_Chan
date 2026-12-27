import { randomUUID } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { createOpenJob, psql } from "./support";

let jobId = 0;
let jobTitle = "";

async function quickLogin(page: Page, label: string): Promise<void> {
  await page.goto("/login");
  await page.getByRole("button", { name: `Đăng nhập nhanh ${label}` }).click();
}

test.beforeAll(async () => {
  const stamp = randomUUID().replaceAll("-", "").slice(0, 12);
  jobTitle = `E2E reports ${stamp}`;
  jobId = await createOpenJob(jobTitle);
  // One application in the current reporting window feeds all three report tabs; the
  // probation ends today so it also appears in the probation report cohort.
  psql(`
    WITH candidate AS (
      INSERT INTO candidates(email, full_name, phone)
      VALUES ('reports.${stamp}@example.test', 'Reports Candidate', '0912345678')
      RETURNING id
    ), submission AS (
      INSERT INTO cv_submissions(candidate_id, cv_storage_key, cv_original_name, cv_mime_type,
        cv_size_bytes, cv_sha256, cv_scan_status, consent_at, consent_policy_ver, parse_status,
        created_at, expires_at)
      SELECT id, 'reports-${stamp}', 'cv.pdf', 'application/pdf', 20, repeat('0', 64),
        'CLEAN', now(), 'e2e', 'PENDING', now(), now() + interval '1 day'
      FROM candidate
      RETURNING id, candidate_id
    ), application AS (
      INSERT INTO applications(candidate_id, job_id, submission_id, status, submitted_at,
        criteria_set_id, ai_status, ai_total_score, ai_result, updated_at)
      SELECT candidate_id, ${jobId}, id, 'ON_PROBATION', now(),
        (SELECT current_criteria_set_id FROM job_postings WHERE id = ${jobId}),
        'SCORED', 85.00, '{"recommendation":"INVITE_RECOMMENDED"}'::jsonb, now()
      FROM submission
      RETURNING id
    ), probation AS (
      INSERT INTO probations(application_id, trainee_id, manager_id, department_id, start_date, end_date)
      SELECT application.id,
        (SELECT id FROM accounts WHERE email = 'dev.trainee@sis.hust.edu.vn'),
        (SELECT id FROM accounts WHERE email = 'dev.manager@sis.hust.edu.vn'),
        (SELECT department_id FROM job_postings WHERE id = ${jobId}),
        (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date - 7,
        (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date
      FROM application
      RETURNING id
    )
    SELECT id FROM probation;
  `);
});

test("HR switches every report tab, filters, and exports without page errors", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));

  await quickLogin(page, "HR");
  await expect(page).toHaveURL(/\/app\/hr/);
  await page.getByRole("link", { name: "Báo cáo & Phễu tuyển dụng" }).click();
  await expect(page).toHaveURL(/\/app\/hr\/reports$/);
  await expect(page.getByRole("heading", { name: /Báo cáo & Phân tích Tuyển dụng/ })).toBeVisible();

  const tabs = page.getByRole("tab");
  await expect(tabs).toHaveCount(3);
  await expect(page.getByRole("tab", { name: /Hiệu quả chấm điểm AI/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.getByTestId("recommendation-cohorts-table")).toBeVisible();

  // Quick-range preset changes the date window and refreshes the report.
  const fromInput = page.getByLabel("Từ ngày");
  const initialFrom = await fromInput.inputValue();
  await Promise.all([
    page.waitForResponse(
      (response) => response.url().includes("/api/v1/reports/ai-screening") && response.ok(),
    ),
    page.getByRole("button", { name: "7 ngày" }).click(),
  ]);
  await expect(fromInput).not.toHaveValue(initialFrom);

  // Job filter selects the seeded job and asks the API for that job only.
  const jobSelect = page.getByLabel("Tin tuyển dụng");
  await expect(jobSelect).toBeEnabled();
  await expect(jobSelect.locator(`option[value="${jobId}"]`)).toHaveCount(1);
  await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url().includes("/api/v1/reports/ai-screening") &&
        response.url().includes(`job_id=${jobId}`) &&
        response.ok(),
    ),
    jobSelect.selectOption(String(jobId)),
  ]);
  await expect(page.getByTestId("recommendation-cohorts-table")).toBeVisible();

  // Reset clears the job filter and returns to the default date window; TanStack
  // Query may serve the initial key from cache, so assert UI state, not network.
  await page.getByRole("button", { name: "Đặt lại" }).click();
  await expect(fromInput).toHaveValue(initialFrom);
  await expect(jobSelect).toHaveValue("");
  await expect(page.getByTestId("recommendation-cohorts-table")).toBeVisible();

  // Export the AI screening report as Excel.
  const excelExport = page.waitForResponse(
    (response) =>
      response.url().includes("/api/v1/reports/ai-screening/export") &&
      response.url().includes("format=xlsx") &&
      response.request().method() === "GET",
  );
  const excelButton = page.getByRole("button", { name: /Xuất Excel/ });
  await expect(excelButton).toBeEnabled();
  await excelButton.click();
  expect((await excelExport).status()).toBe(200);
  await expect(page.getByText("Xuất báo cáo thành công").first()).toBeVisible();

  // Recruitment funnel tab.
  await page.getByRole("tab", { name: /Phễu tuyển dụng/ }).click();
  await expect(page.getByRole("tab", { name: /Phễu tuyển dụng/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.getByTestId("funnel-stages-card")).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);

  // Probation report tab and its PDF export.
  await page.getByRole("tab", { name: /Hiệu quả thử việc/ }).click();
  await expect(page.getByRole("tab", { name: /Hiệu quả thử việc/ })).toHaveAttribute(
    "aria-selected",
    "true",
  );
  await expect(page.getByRole("heading", { name: "Đợt thử việc", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Task thử việc", exact: true })).toBeVisible();

  const pdfExport = page.waitForResponse(
    (response) =>
      response.url().includes("/api/v1/reports/probation/export") &&
      response.url().includes("format=pdf") &&
      response.request().method() === "GET",
  );
  const pdfButton = page.getByRole("button", { name: /Xuất PDF/ });
  await expect(pdfButton).toBeEnabled();
  await pdfButton.click();
  expect((await pdfExport).status()).toBe(200);
  await expect(page.getByText("Xuất báo cáo thành công").first()).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);

  expect(pageErrors).toEqual([]);
});
