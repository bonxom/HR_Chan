# Talent Pool Consent at Submission & HR Talent Pool Implementation Plan

## Goal and References

- **Approved Spec**: [2026-11-29-talent-pool-consent-at-submission-design.md](../specs/2026-11-29-talent-pool-consent-at-submission-design.md)
- **Conventions**: [general.md](../../engineering/conventions/general.md), [backend.md](../../engineering/conventions/backend.md), [frontend.md](../../engineering/conventions/frontend.md), [database.md](../../engineering/conventions/database.md), [testing.md](../../engineering/conventions/testing.md)
- **Outcome**: Merge talent-pool retention consent into the single mandatory `ApplyModal` checkbox, record `talent_pool_consents` atomically at OTP-verified submission, simplify rejection emails to plain thank-you messages, and deliver an HR-only Talent Pool API and UI (`/app/hr/talent-pool`) with search, filtering, CV preview, and CV download.

## Constraints and Dependencies

- Follow strict TDD (`Red → Green → Refactor`) per task; do not modify production files before observing a targeted failing test.
- Test database: `TEST_DATABASE_URL="postgresql+asyncpg://hr_chan:local_dev_only@localhost:55432/hr_chan_test"`.
- Must preserve `TalentPoolResponseHandler` (`/r/{token}`) backwards compatibility so existing response tests (`test_talent_pool_responses.py`, `test_response_http.py`) remain Green.
- Do not commit, push, or deploy without explicit user authorization.
- No new third-party dependencies.

## Task 1: Database Migration & `ConsentSource.SUBMISSION_FORM`

Supplies the `SUBMISSION_FORM` enum value and migrates existing default `REJECT_THANK_YOU` templates so Tasks 2 and 3 can persist submission consents and enqueue plain rejection emails.

- **Files to create**: `backend/alembic/versions/20261129_talent_pool_submission.py`
- **Files to modify**: `backend/src/app/modules/candidates/consent_models.py`, `backend/tests/integration/test_consent_migration.py`

Checklist:
- [x] Add migration integration test in `backend/tests/integration/test_consent_migration.py` verifying upgrade from `application_screening` to `talent_pool_submission`: allows inserting `source = 'SUBMISSION_FORM'` into `talent_pool_consents`, updates default `REJECT_THANK_YOU` template (`consent_url` removed, `required_vars = ['full_name', 'job_title']`), and preserves an admin-edited `REJECT_THANK_YOU` without `consent_url`.
- [x] Run targeted test (`cd backend && TEST_DATABASE_URL=... uv run pytest tests/integration/test_consent_migration.py`) and confirm Red.
- [x] Add `SUBMISSION_FORM = "SUBMISSION_FORM"` to `ConsentSource` in `backend/src/app/modules/candidates/consent_models.py` and create Alembic migration `backend/alembic/versions/20261129_talent_pool_submission.py` (`revision = "talent_pool_submission"`, `down_revision = "application_screening"`).
- [x] Run Alembic upgrade against the test database (`TEST_DATABASE_URL`) and rerun `test_consent_migration.py` to confirm Green.
- [x] Run Alembic upgrade against the local dev database (`cd backend && uv run alembic upgrade head`) so the running dev server stays in sync.

## Task 2: Automatic Talent Pool Consent on Application Submit

Supplies atomic consent recording in `ApplicationService.submit()` using `ConsentSource.SUBMISSION_FORM` from Task 1.

- **Files to create**: `backend/src/app/modules/candidates/consent_service.py`
- **Files to modify**: `backend/src/app/modules/applications/service.py`, `backend/tests/integration/test_applications_submit.py`

Checklist:
- [x] Update `test_valid_otp_creates_exactly_one_scoring_application` and add tests in `backend/tests/integration/test_applications_submit.py` covering:
  - Successful submit creates `talent_pool_consents` (`source='SUBMISSION_FORM'`, `application_id`, `policy_ver`, `expires_at` = +12 calendar months in `Asia/Ho_Chi_Minh`) and records `talent_pool.consent_granted` audit event with policy evidence.
  - Candidate applying to a second job updates the active `talent_pool_consents` row cleanly (new `application_id`, refreshed `expires_at`, no `IntegrityError`).
  - Missing `talent_pool_months` setting returns `503 configuration_error` and rolls back the application and OTP consumption.
  - Rollback on DB failure (e.g., failing trigger) leaves no `talent_pool_consents` row.
- [x] Run targeted test (`cd backend && TEST_DATABASE_URL=... uv run pytest tests/integration/test_applications_submit.py`) and confirm Red.
- [x] Implement `grant_submission_consent()` in `backend/src/app/modules/candidates/consent_service.py` and call it inside `ApplicationService.submit()` in `backend/src/app/modules/applications/service.py` within the same transaction.
- [x] Rerun `test_applications_submit.py` and `test_applications_concurrency.py` to confirm Green.

## Task 3: Plain Thank-You Rejection Flow

Simplifies rejection so `reject()` no longer issues `TALENT_POOL_CONSENT` links and `REJECT_THANK_YOU` only uses `{full_name}` and `{job_title}`.

- **Files to modify**:
  - `backend/src/app/modules/applications/review_service.py`
  - `backend/src/app/modules/notifications/seeds.py`
  - `backend/src/app/modules/notifications/schemas.py`
  - `backend/tests/integration/test_application_review.py`
  - `backend/tests/integration/test_notification_service.py`
  - `backend/tests/integration/test_response_links.py`

Checklist:
- [x] Update assertions in `test_notification_service.py` (`REJECT_THANK_YOU` required vars `{"full_name", "job_title"}`), `test_application_review.py` (rejection creates 0 `response_links`, sends plain thank-you email without `/r/` and without internal reason), and `test_response_links.py` (test secret URL encryption/masking via `INTERVIEW_INVITE` `confirm_url`).
- [x] Run targeted tests (`cd backend && TEST_DATABASE_URL=... uv run pytest tests/integration/test_application_review.py tests/integration/test_notification_service.py tests/integration/test_response_links.py`) and confirm Red.
- [x] Update `seeds.py`, `schemas.py` (`TEMPLATE_SECRET_VARS`), and `review_service.py` (`reject()`).
- [x] Rerun the 3 targeted test files plus `test_talent_pool_responses.py` and `test_response_http.py` to confirm Green.

## Task 4: Backend HR Talent Pool API & Audit Actions

Builds the `talent_pool` module and mounts `/api/v1/talent-pool` endpoints for HR.

- **Files to create**:
  - `backend/src/app/modules/talent_pool/__init__.py`
  - `backend/src/app/modules/talent_pool/schemas.py`
  - `backend/src/app/modules/talent_pool/repository.py`
  - `backend/src/app/modules/talent_pool/service.py`
  - `backend/src/app/modules/talent_pool/router.py`
  - `backend/tests/integration/test_talent_pool_api.py`
- **Files to modify**:
  - `backend/src/app/modules/audit/schemas.py`
  - `backend/src/app/api/v1/router.py`
  - `backend/tests/integration/test_api.py`

Checklist:
- [x] Add the 3 `/api/v1/talent-pool*` paths to `EXPECTED_PATHS` in `backend/tests/integration/test_api.py` and write integration tests in `backend/tests/integration/test_talent_pool_api.py` covering:
  - `GET /api/v1/talent-pool`: default `active` list + `counts` (`active`, `expiring_soon`, `expired`), status filters (`expiring_soon`, `expired`, `all`), search `q` (name/email/phone/job title), sorting, pagination, exclusion of `revoked_at` and `anonymized_at`, `Cache-Control: private, no-store`, audit `talent_pool.listed`.
  - `GET /api/v1/talent-pool/{candidate_id}/cv`: downloads decrypted CV for active consent, logs `talent_pool.cv_downloaded`, returns `404` for expired/revoked/missing consent and `503` on storage error.
  - `GET /api/v1/talent-pool/{candidate_id}/cv/preview`: extracts DOCX text for active consent, logs `talent_pool.cv_previewed`, returns `404` for expired/revoked/missing, `422 cv_unreadable`, `503 cv_unavailable`.
  - Authorization: `403` for Admin and Interviewer on all 3 routes; `401` when unauthenticated.
- [x] Run targeted tests (`cd backend && TEST_DATABASE_URL=... uv run pytest tests/integration/test_api.py tests/integration/test_talent_pool_api.py`) and confirm Red.
- [x] Add `TALENT_POOL_LISTED`, `TALENT_POOL_CV_DOWNLOADED`, `TALENT_POOL_CV_PREVIEWED` to `AuditAction`, implement `app/modules/talent_pool/*`, and mount `talent_pool_router` in `app/api/v1/router.py`.
- [x] Rerun `test_api.py` and `test_talent_pool_api.py` to confirm Green.

## Task 5: Frontend Combined Consent Checkbox (`ApplyModal`)

Updates candidate-facing submission form copy and validation.

- **Files to modify**:
  - `frontend/src/features/candidates/ApplyModal.tsx`
  - `frontend/src/features/candidates/validation.ts`
  - `frontend/src/features/candidates/ApplyModal.test.tsx`
  - `frontend/src/features/applications/RejectPanel.tsx` (update internal comment only)

Checklist:
- [x] Add test in `frontend/src/features/candidates/ApplyModal.test.tsx` asserting the mandatory consent checkbox copy includes 12-month talent pool retention and Nghị định 13/2023/NĐ-CP.
- [x] Run targeted test (`cd frontend && pnpm test src/features/candidates/ApplyModal.test.tsx`) and confirm Red.
- [x] Update checkbox label in `ApplyModal.tsx`, error message in `validation.ts`, and comment in `RejectPanel.tsx`.
- [x] Rerun `ApplyModal.test.tsx` to confirm Green.

## Task 6: Frontend HR Talent Pool Page, CV Preview Modal, Route & Sidebar

Builds the HR Talent Pool UI wired to Task 4's API endpoints.

- **Files to create**:
  - `frontend/src/features/talent-pool/types.ts`
  - `frontend/src/features/talent-pool/api.ts`
  - `frontend/src/features/talent-pool/api.test.ts`
  - `frontend/src/features/talent-pool/TalentPoolCvModal.tsx`
  - `frontend/src/features/talent-pool/TalentPoolPage.tsx`
  - `frontend/src/features/talent-pool/TalentPoolPage.test.tsx`
- **Files to modify**:
  - `frontend/src/routes/routes.tsx`
  - `frontend/src/shared/layouts/DashboardLayout.tsx`
  - `frontend/src/shared/layouts/DashboardLayout.test.tsx`

Checklist:
- [x] Write tests in `frontend/src/features/talent-pool/api.test.ts`, `TalentPoolPage.test.tsx`, and add HR sidebar assertion ("Kho ứng viên tiềm năng", no `MOCK` badge) in `DashboardLayout.test.tsx`.
- [x] Run targeted tests (`cd frontend && pnpm test src/features/talent-pool src/shared/layouts/DashboardLayout.test.tsx`) and confirm Red.
- [x] Implement `types.ts`, `api.ts`, `TalentPoolCvModal.tsx` (PDF iframe + Blob URL cleanup + DOCX text preview + download button), `TalentPoolPage.tsx` (count cards, debounced search, status filter, sort, table, pagination, disabled actions for expired rows), wire route `/app/hr/talent-pool` in `routes.tsx`, and add HR sidebar item in `DashboardLayout.tsx`.
- [x] Rerun targeted tests to confirm Green.

## Task 7: Documentation Updates & Full Verification

- **Files to modify**: `docs/TIEN_DO_DU_AN.md`, `docs/architecture/overview.md`

Checklist:
- [x] Inspect and update `docs/TIEN_DO_DU_AN.md` (UC1.10, UC2.13, and new HR Talent Pool page/API) and `docs/architecture/overview.md` (add `/api/v1/talent-pool` routes and `/app/hr/talent-pool`).
- [x] Verify all modified Markdown links resolve cleanly.

## Final Verification and Handoff

Run all checks and confirm clean pass before handoff:

1. **Backend** (`cd backend`):
   - `uv run ruff check .`
   - `uv run ruff format --check .`
   - `TEST_DATABASE_URL="postgresql+asyncpg://hr_chan:local_dev_only@localhost:55432/hr_chan_test" uv run pytest`
2. **Frontend** (`cd frontend`):
   - `pnpm run typecheck`
   - `pnpm test`
   - `pnpm run build`
3. **Repository & Live Smoke**:
   - `git diff --check`
   - Confirm running backend OpenAPI exposes `/api/v1/talent-pool`, `/api/v1/talent-pool/{candidate_id}/cv`, `/api/v1/talent-pool/{candidate_id}/cv/preview` and `/health` returns `{"status":"ok"}`.
