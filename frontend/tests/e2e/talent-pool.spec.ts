import { expect, test, type Page } from "@playwright/test";

async function quickLogin(page: Page, label: string): Promise<void> {
  await page.goto("/login");
  await page.getByRole("button", { name: `Đăng nhập nhanh ${label}` }).click();
}

async function openTalentPool(page: Page): Promise<void> {
  await quickLogin(page, "HR");
  await expect(page).toHaveURL(/\/app\/hr/);
  await page.getByRole("link", { name: "Kho ứng viên tiềm năng" }).click();
  await expect(page).toHaveURL(/\/app\/hr\/talent-pool$/);
  await expect(
    page.getByRole("heading", { name: "Kho ứng viên tiềm năng", exact: true }),
  ).toBeVisible();
  await expect(page.getByTestId("talent-count-active")).toBeVisible();
}

const SEARCH_QUERY = "Lập trình viên backend Python có kinh nghiệm PostgreSQL";

test("HR submits an AI search and sees matching candidates", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));

  let submitted: unknown;
  await page.route("**/api/v1/talent-pool/search", async (route) => {
    submitted = route.request().postDataJSON();
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        indexed: true,
        criteria: { roles: ["Backend Engineer"], skills: ["Python", "PostgreSQL"], experience_years: 2 },
        items: [
          {
            candidate_id: 101,
            full_name: "Nguyễn Văn E2E",
            email: "e2e.talent@example.test",
            phone: "0912345678",
            last_job_title: "Backend Engineer",
            last_applied_at: "2026-12-01T10:00:00Z",
            expires_at: "2027-12-01T10:00:00Z",
            cv_original_name: "cv.pdf",
            cv_mime_type: "application/pdf",
            fit_level: "HIGH",
            matched_skills: ["Python", "PostgreSQL"],
            reasons: ["Có kinh nghiệm Python và PostgreSQL"],
            gaps: [],
          },
        ],
      }),
    });
  });

  await openTalentPool(page);
  await page.getByLabel("Yêu cầu tìm ứng viên").fill(SEARCH_QUERY);
  await page.getByRole("button", { name: "Tìm ứng viên phù hợp", exact: true }).click();

  await expect(page.getByTestId("talent-search-results")).toBeVisible();
  expect(submitted).toEqual({ query: SEARCH_QUERY });
  const match = page.getByTestId("talent-match");
  await expect(match).toHaveCount(1);
  await expect(match).toContainText("Nguyễn Văn E2E");
  await expect(match).toContainText("Rất phù hợp");
  await expect(match).toContainText("Python");
  await expect(match).toContainText("Có kinh nghiệm Python và PostgreSQL");
  await expect(page.getByRole("alert")).toHaveCount(0);

  expect(pageErrors).toEqual([]);
});

test("HR search renders a clean empty state when no candidate matches", async ({ page }) => {
  const pageErrors: string[] = [];
  page.on("pageerror", (error) => pageErrors.push(error.message));

  await page.route("**/api/v1/talent-pool/search", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        indexed: true,
        criteria: { roles: ["Backend Engineer"], skills: ["Python"], experience_years: null },
        items: [],
      }),
    });
  });

  await openTalentPool(page);
  await page.getByLabel("Yêu cầu tìm ứng viên").fill(SEARCH_QUERY);
  await page.getByRole("button", { name: "Tìm ứng viên phù hợp", exact: true }).click();

  const results = page.getByTestId("talent-search-results");
  await expect(results).toBeVisible();
  await expect(results).toContainText("AI hiểu yêu cầu");
  await expect(results).toContainText("Chưa tìm thấy ứng viên phù hợp trong kho");
  await expect(page.getByTestId("talent-match")).toHaveCount(0);
  await expect(page.getByRole("alert")).toHaveCount(0);

  expect(pageErrors).toEqual([]);
});
