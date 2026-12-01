# Job recommendations implementation plan

## Goal and References

Implement the approved [job recommendations design](../specs/2026-11-30-job-recommendations-design.md)
following the [backend](../../engineering/conventions/backend.md),
[frontend](../../engineering/conventions/frontend.md) and
[testing](../../engineering/conventions/testing.md) conventions.

## Constraints and Dependencies

- Branch `feat/job-recommendations-main` from `main`; no migration.
- Database tests run once, alone, against `hr_chan_test`.

## Task 1: Matcher

- [x] `backend/tests/unit/test_job_matching.py`; Red (module missing).
- [x] `modules/recommendations/matching.py`; Green.

## Task 2: CV text

- [x] Reuse `extract_cv_text` from `modules/candidates/documents.py` (already on `main`).

## Task 3: API

- [x] `backend/tests/integration/test_recommendations.py`; Red (404).
- [x] `modules/recommendations/{schemas,repository,service,router}.py`,
  `ApplicationService.verified_submission`; Green.
- [x] Add the route to `EXPECTED_PATHS` in `tests/integration/test_api.py`.

## Task 4: Frontend

- [x] `features/recommendations/api.test.ts` and new cases in
  `features/candidates/ApplyModal.test.tsx`; Red.
- [x] `features/recommendations/{types,api}.ts`, `RecommendedJobs.tsx`; wire the
  recommendation step into `ApplyModal.tsx`; Green.

## Task 5: Documentation

- [x] README status row.

## Final Verification and Handoff

From `backend/`: `uv run ruff check .`, `uv run ruff format --check .`,
`TEST_DATABASE_URL=…/hr_chan_test uv run pytest`.
From `frontend/`: `pnpm run typecheck`, `pnpm run build`, `pnpm test`.
