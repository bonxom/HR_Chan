# HR interview schedule implementation plan

## Goal and References

Implement the approved [HR interview schedule design](../specs/2026-11-29-hr-interview-schedule-design.md)
following the [backend](../../engineering/conventions/backend.md),
[frontend](../../engineering/conventions/frontend.md) and
[testing](../../engineering/conventions/testing.md) conventions.

## Constraints and Dependencies

- Branch from `vinh-integration`; no schema change or migration.
- Database tests run only against the dedicated `hr_chan_test` database.
- Interview mutations and Interviewer screens stay unchanged.

## Task 1: Listing API

- [x] Write `backend/tests/integration/test_interview_schedule.py`.
- [x] Run it; Red: every request answers 404 because the route does not exist.
- [x] Add `modules/interviews/{schemas,repository,service,router}.py`, register the
  router in `api/v1/router.py`, add `AuditAction.INTERVIEW_LISTED`.
- [x] Rerun; Green (11 passed).
- [x] Add `/api/v1/interviews` to `EXPECTED_PATHS` in `tests/integration/test_api.py`
  (the OpenAPI path inventory).

## Task 2: Frontend API client

- [x] Write `features/interviews/api.test.ts`; add `types.ts`, `api.ts`
  (`listInterviews`, `useInterviews`, `describeInterviewError`), `testFixtures.ts`.
- [x] Run Vitest; Green.

## Task 3: HR schedule screen

- [x] Write `features/interviews/InterviewCalendar.test.tsx`; Red against the
  `mockStore` page.
- [x] Rewrite `InterviewCalendar.tsx` on the API; extract `display.tsx`.
- [x] Rerun; Green.

## Task 4: HR overview panel and navigation

- [x] Update `features/hr/HrDashboardOverview.test.tsx` (stub `/api/v1/interviews`,
  panel data/empty/error); Red.
- [x] Add the panel to `HrDashboardOverview.tsx`; Green.
- [x] Drop `isMock` from the HR schedule item in `DashboardLayout.tsx`; move the
  mock example in `MockDataIndicator.test.tsx` to the reports page.

## Task 5: Documentation

- [x] Update the README status table.

## Final Verification and Handoff

From `backend/`: `uv run ruff check .`, `uv run ruff format --check .`,
`TEST_DATABASE_URL=…/hr_chan_test uv run pytest`.
From `frontend/`: `pnpm run typecheck`, `pnpm run build`, `pnpm test`.
Review `git diff` and new files with `git status`.
