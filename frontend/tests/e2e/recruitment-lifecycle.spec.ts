import { randomUUID } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import { apiBaseUrl, createOpenJob, loginViaApi, psql, latestTokenFor, completePassword } from "./support";

test.use({ trace: "off", screenshot: "off", video: "off" });
test.skip(process.env.E2E_LIVE_CALENDAR !== "1", "Requires explicit live Calendar opt-in");
test.setTimeout(180_000);

const origin = process.env.E2E_BASE_URL ?? "http://localhost:5173";
async function api(token: string, path: string, body?: unknown) {
  const r = await fetch(`${apiBaseUrl}/api/v1${path}`, {
    method: body === undefined ? "GET" : "POST",
    headers: { Authorization: `Bearer ${token}`, Origin: origin, "Content-Type": "application/json" },
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  expect(r.status, `${path}: HTTP ${r.status}`).toBeLessThan(300);
  return r.status === 204 ? null : r.json();
}

async function setup() {
  const stamp = randomUUID().replaceAll("-", "");
  const email = `lifecycle.${stamp}@example.test`;
  expect(process.env.E2E_RUN_ID).toMatch(/^[a-f0-9]{24}$/);
  const title = `LIVE CHECK ${process.env.E2E_RUN_ID} ${stamp.slice(0, 8)}`;
  const job = await createOpenJob(title);
  const id = Number.parseInt(psql(`
    WITH c AS (INSERT INTO candidates(email,full_name,phone)
      VALUES ('${email}','Lifecycle ${stamp.slice(0, 8)}','0912345678') RETURNING id),
    s AS (INSERT INTO cv_submissions(candidate_id,cv_storage_key,cv_original_name,cv_mime_type,
      cv_size_bytes,cv_sha256,cv_scan_status,consent_at,consent_policy_ver,parse_status,created_at,expires_at)
      SELECT id,'lifecycle-${stamp}','cv.pdf','application/pdf',20,repeat('0',64),'CLEAN',now(),
        'e2e','PENDING',now(),now()+interval '1 day' FROM c RETURNING id,candidate_id)
    INSERT INTO applications(candidate_id,job_id,submission_id,status,submitted_at,criteria_set_id,ai_status,updated_at)
    SELECT candidate_id,${job},id,'PENDING_HR_REVIEW',now(),
      (SELECT current_criteria_set_id FROM job_postings WHERE id=${job}),'NEEDS_REVIEW',now() FROM s RETURNING id;
  `));
  expect(Number.isSafeInteger(id)).toBe(true);
  const token = await loginViaApi("dev.hr@sis.hust.edu.vn", "dev-only-password");
  return { id, email, title, job, token };
}

async function responseUrl(email: string, subject: string): Promise<string> {
  const base = process.env.E2E_MAILPIT_URL!;
  for (let n = 0; n < 60; n++) {
    const list = await (await fetch(`${base}/api/v1/search?query=${encodeURIComponent(`to:${email}`)}`)).json();
    for (const item of list.messages ?? []) {
      if (!item.Subject.includes(subject)) continue;
      const mail = await (await fetch(`${base}/api/v1/message/${item.ID}`)).json();
      const link = mail.Text?.match(/https?:\/\/[^\s"<>]+\/r\/[A-Za-z0-9_-]+/)?.[0];
      if (link) return link;
    }
    await new Promise(resolve => setTimeout(resolve, 500));
  }
  throw new Error("Expected response email was not delivered");
}

async function quickLogin(page: Page, role: string) {
  await page.goto("/login");
  await page.getByRole("button", { name: `Đăng nhập nhanh ${role}`, exact: true }).click();
  await expect(page).toHaveURL(/\/app\//);
}

async function invite(w: Awaited<ReturnType<typeof setup>>) {
  const from = new Date().toISOString().slice(0, 10);
  const to = new Date(Date.now() + 25 * 86400000).toISOString().slice(0, 10);
  const slots = await api(w.token, `/applications/${w.id}/interview-slots?date_from=${from}&date_to=${to}`);
  expect(slots.length).toBeGreaterThan(1);
  await api(w.token, `/applications/${w.id}/invite`, { start_at: slots[0].start_at, version: 1 });
  const interview = Number(psql(`SELECT id FROM interviews WHERE application_id=${w.id}`));
  expect(psql(`SELECT calendar_provider FROM interviews WHERE id=${interview}`)).toBe("google");
  expect(psql(`SELECT meet_link LIKE 'https://meet.google.com/%' FROM interviews WHERE id=${interview}`)).toBe("t");
  return { interview, slots };
}

test("real Calendar invitation, browser confirmation, reschedule and cancellation persist", async ({ page }) => {
  const w = await setup();
  const { interview } = await invite(w);
  await page.goto(await responseUrl(w.email, "Lời mời phỏng vấn"));
  await page.getByRole("button", { name: "Xác nhận tham dự" }).click();
  await expect(page.getByRole("heading", { name: "Đã ghi nhận phản hồi" })).toBeVisible();
  expect(psql(`SELECT status FROM applications WHERE id=${w.id}`)).toBe("INTERVIEW_CONFIRMED");
  let version = Number(psql(`SELECT version FROM applications WHERE id=${w.id}`));
  const rescheduleSlots = await api(w.token, `/interviews/${interview}/slots?date_from=${new Date().toISOString().slice(0,10)}&date_to=${new Date(Date.now()+25*86400000).toISOString().slice(0,10)}`);
  expect(rescheduleSlots.length).toBeGreaterThan(0);
  await api(w.token, `/interviews/${interview}/reschedule`, { start_at: rescheduleSlots[0].start_at, version });
  version = Number(psql(`SELECT version FROM applications WHERE id=${w.id}`));
  await api(w.token, `/interviews/${interview}/cancel`, { reason: "Live verification complete", version });
  expect(psql(`SELECT status FROM interviews WHERE id=${interview}`)).toBe("CANCELLED");
  await quickLogin(page, "HR");
  await page.goto("/app/hr/applications");
  await page.getByPlaceholder("Tìm theo tên hoặc email ứng viên").fill(w.email);
  await expect(page.getByText(w.email).first()).toBeVisible();
  await page.reload();
  await expect(page.getByRole("heading").first()).toBeVisible();
});

test("interview result, offer acceptance, Admin provisioning and trainee login", async ({ page }) => {
  const w = await setup();
  const { interview } = await invite(w);
  await page.goto(await responseUrl(w.email, "Lời mời phỏng vấn"));
  await page.getByRole("button", { name: "Xác nhận tham dự" }).click();
  await expect(page.getByRole("heading", { name: "Đã ghi nhận phản hồi" })).toBeVisible();
  // Test clock setup only: simulate elapsed interview time in the isolated DB.
  psql(`UPDATE interviews SET start_at=now()-interval '2 hours',end_at=now()-interval '1 hour' WHERE id=${interview}`);
  const interviewer = await loginViaApi("dev.interviewer@sis.hust.edu.vn", "dev-only-password");
  const ids = psql(`SELECT id FROM criteria WHERE criteria_set_id=(SELECT criteria_set_id FROM applications WHERE id=${w.id}) ORDER BY id`).split(/\s+/);
  await api(interviewer, `/interviews/${interview}/result`, { outcome: "PASS", evaluation: Object.fromEntries(ids.map(id => [id, 4])), comment: "Controlled lifecycle verification" });
  const options = await api(w.token, `/applications/${w.id}/probation-offer/options`);
  expect(options.managers.length).toBeGreaterThan(0);
  await api(w.token, `/applications/${w.id}/probation-offer`, {
    start_date: options.earliest_start_date, duration_days: 30, location: "Verification",
    manager_id: options.managers[0].id, version: Number(psql(`SELECT version FROM applications WHERE id=${w.id}`)),
  });
  await page.goto(await responseUrl(w.email, "Lời mời thử việc"));
  await page.getByRole("button", { name: "Đồng ý thử việc" }).click();
  await expect(page.getByRole("heading", { name: "Đã ghi nhận phản hồi" })).toBeVisible();
  expect(psql(`SELECT status FROM applications WHERE id=${w.id}`)).toBe("AWAITING_ACCOUNT");
  await quickLogin(page, "Admin");
  await page.goto("/app/admin/trainee-provisioning");
  const row = page.getByRole("row").filter({ hasText: `Lifecycle ${w.title.slice(-8)}` });
  await row.getByRole("button", { name: /Cấp tài khoản/ }).click();
  const companyEmail = `live.${randomUUID().slice(0,8)}@sis.hust.edu.vn`;
  await row.getByLabel("Email công ty").fill(companyEmail);
  await row.getByRole("button", { name: "Tạo tài khoản" }).click();
  await expect(row).toHaveCount(0);
  await completePassword(await latestTokenFor(companyEmail), "verified-trainee-password");
  const trainee = await loginViaApi(companyEmail, "verified-trainee-password");
  const me = await api(trainee, "/trainee/probation");
  expect(me).toBeTruthy();
  expect(psql(`SELECT status FROM applications WHERE id=${w.id}`)).toBe("ON_PROBATION");
});
