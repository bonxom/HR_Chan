import { randomUUID } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { createOpenJob, psql } from "./support";

let stamp = "";

async function quickLogin(page: Page, label: string): Promise<void> {
  await page.goto("/login");
  await page.getByRole("button", { name: `Đăng nhập nhanh ${label}` }).click();
}

test.beforeAll(() => {
  stamp = randomUUID().replaceAll("-", "").slice(0, 12);
});

/** One ongoing probation for the dev trainee/manager pair with one open task. */
async function seedProbation(taskTitle: string, suffix: string): Promise<string> {
  const jobTitle = `E2E probation ${suffix} ${stamp}`;
  const jobId = await createOpenJob(jobTitle);
  psql(`
    WITH candidate AS (
      INSERT INTO candidates(email, full_name, phone)
      VALUES ('probation.${stamp}.${suffix}@example.test', 'Probation Candidate', '0912345678')
      RETURNING id
    ), submission AS (
      INSERT INTO cv_submissions(candidate_id, cv_storage_key, cv_original_name, cv_mime_type,
        cv_size_bytes, cv_sha256, cv_scan_status, consent_at, consent_policy_ver, parse_status,
        created_at, expires_at)
      SELECT id, 'probation-${stamp}-${suffix}', 'cv.pdf', 'application/pdf', 20, repeat('0', 64),
        'CLEAN', now(), 'e2e', 'PENDING', now(), now() + interval '1 day'
      FROM candidate
      RETURNING id, candidate_id
    ), application AS (
      INSERT INTO applications(candidate_id, job_id, submission_id, status, submitted_at,
        criteria_set_id, ai_status, updated_at)
      SELECT candidate_id, ${jobId}, id, 'ON_PROBATION', now(),
        (SELECT current_criteria_set_id FROM job_postings WHERE id = ${jobId}),
        'NEEDS_REVIEW', now()
      FROM submission
      RETURNING id
    ), probation AS (
      INSERT INTO probations(application_id, trainee_id, manager_id, department_id, start_date, end_date)
      SELECT application.id,
        (SELECT id FROM accounts WHERE email = 'dev.trainee@sis.hust.edu.vn'),
        (SELECT id FROM accounts WHERE email = 'dev.manager@sis.hust.edu.vn'),
        (SELECT department_id FROM job_postings WHERE id = ${jobId}),
        (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date - 7,
        (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date + 7
      FROM application
      RETURNING id
    )
    INSERT INTO probation_tasks(probation_id, title, description, due_at, starts_on, created_by)
    SELECT probation.id, '${taskTitle}', 'Mô tả task thử việc', now() + interval '2 days',
      (now() AT TIME ZONE 'Asia/Ho_Chi_Minh')::date - 1,
      (SELECT id FROM accounts WHERE email = 'dev.manager@sis.hust.edu.vn')
    FROM probation
    RETURNING id;
  `);
  return jobTitle;
}

test("manager sees the probation dashboard and task list", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  const taskTitle = `E2E manager task ${stamp}`;
  const jobTitle = await seedProbation(taskTitle, "manager");

  await quickLogin(page, "Manager");
  await expect(page).toHaveURL(/\/app\/manager/);
  await expect(
    page.getByRole("heading", { name: "Quản lý đợt thử việc", exact: true }),
  ).toBeVisible();

  const probationList = page.getByRole("navigation", { name: "Đợt thử việc" });
  const probationButton = probationList
    .getByRole("button")
    .filter({ hasText: jobTitle })
    .first();
  await expect(probationButton).toBeVisible();
  await probationButton.click();

  await expect(page.getByRole("heading", { name: taskTitle, exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Giao task", exact: true })).toBeVisible();

  await page.getByRole("link", { name: "Giao task & Đánh giá bài" }).click();
  await expect(page).toHaveURL(/\/app\/manager\/tasks$/);
  await expect(
    page.getByRole("heading", { name: "Quản lý đợt thử việc", exact: true }),
  ).toBeVisible();
  const tasksProbationButton = page
    .getByRole("navigation", { name: "Đợt thử việc" })
    .getByRole("button")
    .filter({ hasText: jobTitle })
    .first();
  await tasksProbationButton.click();
  await expect(page.getByRole("heading", { name: taskTitle, exact: true })).toBeVisible();

  expect(pageErrors).toEqual([]);
});

test("trainee sees the probation calendar and assigned tasks", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));
  const taskTitle = `E2E trainee task ${stamp}`;
  await seedProbation(taskTitle, "trainee");

  await quickLogin(page, "Trainee");
  await expect(page).toHaveURL(/\/app\/trainee/);
  await expect(
    page.getByRole("heading", { name: "Nhiệm vụ thử việc của tôi", exact: true }),
  ).toBeVisible();

  const calendar = page.getByRole("region", { name: "Lịch task" });
  await expect(calendar).toBeVisible();
  await expect(calendar.getByRole("button", { name: /hôm nay/ })).toBeVisible();

  const allTasks = page.getByRole("region", { name: "Tất cả task" });
  await expect(allTasks).toBeVisible();
  await expect(
    allTasks.getByRole("heading", { name: "Tất cả task (1)", exact: true }),
  ).toBeVisible();
  await expect(allTasks.getByRole("heading", { name: taskTitle, exact: true })).toBeVisible();
  await expect(allTasks.getByRole("button", { name: "Nộp bài", exact: true })).toBeVisible();

  expect(pageErrors).toEqual([]);
});
