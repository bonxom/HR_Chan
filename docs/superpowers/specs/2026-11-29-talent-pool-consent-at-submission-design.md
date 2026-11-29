# Talent Pool Consent at Submission & HR Talent Pool Management

## Goal and Context

### Problem & Current Behavior

Currently, HR_Chan collects personal-data consent in two separate steps:

1. **At CV submission (`ApplyModal` → `POST /api/v1/candidates/submissions` → `POST /api/v1/applications`)**: the candidate must check a mandatory consent box that only covers collecting and processing personal data for the current recruitment round under Decree 13/2023/NĐ-CP. No `talent_pool_consents` row is written.
2. **After HR rejection (`POST /api/v1/applications/{id}/reject`)**: `ApplicationReviewService.reject()` issues a one-time `ResponseLink` (`purpose = "TALENT_POOL_CONSENT"`) and queues the `REJECT_THANK_YOU` email containing `{consent_url}` and `{response_deadline}` so the rejected candidate can opt into 12-month retention via `/r/{token}` (`TalentPoolResponseHandler`).
3. **No HR Talent Pool view**: although the `talent_pool_consents` table (migration `0008`) and `system_settings.talent_pool_months = 12` already exist, HR has no API or UI to browse, search, preview, or download CVs from the talent pool.

### Desired Outcome

Based on approved product decisions:

1. **Single mandatory consent checkbox at application submission**: merge the PDPA processing consent and 12-month talent pool retention consent into one mandatory checkbox on `ApplyModal`.
2. **Automatic talent pool recording on verified submission**: when an application is successfully committed after OTP verification (`ApplicationService.submit()`), atomically create or refresh the candidate's active `talent_pool_consents` record (`source = SUBMISSION_FORM`) and write the corresponding `talent_pool.consent_granted` audit event.
3. **Plain thank-you rejection email**: simplify `ApplicationReviewService.reject()` and `REJECT_THANK_YOU` so rejecting a candidate sends a polite thank-you email only—without issuing a `TALENT_POOL_CONSENT` response link or exposing `{consent_url}` / `{response_deadline}`.
4. **HR Talent Pool API & UI (`/app/hr/talent-pool`)**: provide HR-only endpoints and a dedicated page to list, search, filter by expiry status, preview CVs (PDF iframe / DOCX extracted text), and download CVs for candidates with active talent pool consent.

### Actors

- **Candidate (Public)**: submits CV, ticks the combined mandatory consent checkbox, verifies OTP, and receives a plain thank-you email if rejected.
- **HR (`HrPrincipal`, role `HR`)**: rejects applications and manages/views candidates in `/app/hr/talent-pool`.
- **Non-HR / Admin / Anonymous**: strictly forbidden (`403` / `401`) from accessing Talent Pool endpoints and UI routes.

## Scope

### In Scope

- Frontend `ApplyModal` combined consent checkbox copy & validation message.
- Backend `ConsentSource.SUBMISSION_FORM` enum value + Alembic migration (`talent_pool_submission`) adding the enum value and updating default `REJECT_THANK_YOU` template rows that still reference `consent_url`.
- Backend atomic `TalentPoolConsent` creation/refresh + `talent_pool.consent_granted` audit recording inside `ApplicationService.submit()`.
- Backend rejection simplification in `ApplicationReviewService.reject()`, `notifications/seeds.py`, and `notifications/schemas.py`.
- Backend new `talent_pool` module (`router.py`, `service.py`, `repository.py`, `schemas.py`) mounted under `/api/v1/talent-pool`:
  - `GET /api/v1/talent-pool` (paginated list, search, expiry-status filter, sorting, summary counts)
  - `GET /api/v1/talent-pool/{candidate_id}/cv` (CV download, active consent only)
  - `GET /api/v1/talent-pool/{candidate_id}/cv/preview` (CV text preview, active consent only)
- Backend audit actions: `TALENT_POOL_LISTED`, `TALENT_POOL_CV_DOWNLOADED`, `TALENT_POOL_CV_PREVIEWED`.
- Frontend `features/talent-pool/` page (`/app/hr/talent-pool`), sidebar entry under HR ("Kho ứng viên tiềm năng", no `MOCK` badge), search/filter/sort/pagination, inline CV preview modal (PDF iframe + DOCX text), and CV download.
- Updating affected tests and adding comprehensive unit/integration/component tests.
- Documentation updates (`docs/TIEN_DO_DU_AN.md`, `docs/architecture/overview.md`).

### Out of Scope

- Candidate self-service consent revocation UI/API (`revoked_at` column remains supported in schema and honored in queries).
- Scheduled automatic anonymization/deletion worker for expired `talent_pool_consents` (existing `cv_submissions` 24h cleanup already skips submissions referenced by applications).
- AI semantic matching / "Invite from Talent Pool to another Job" workflow (future enhancement).
- Removing legacy `TalentPoolResponseHandler` (`/r/{token}`): kept intact for backwards compatibility with any links already sent before deployment.

## Requirements and Expected Behavior

### 1. Combined Consent Checkbox (`ApplyModal`)

- The existing mandatory checkbox (`id="apply-consent"`) label changes to:
  > Tôi đồng ý cho công ty thu thập, xử lý dữ liệu cá nhân trong hồ sơ để phục vụ tuyển dụng và lưu hồ sơ trong 12 tháng vào kho ứng viên tiềm năng theo Nghị định 13/2023/NĐ-CP.
- Checkbox remains mandatory on both client (`validateApply`) and server (`SubmissionService._validate`).
- Validation messages remain clear Vietnamese (e.g., `"Bạn cần đồng ý xử lý dữ liệu cá nhân và lưu hồ sơ để tiếp tục."`).

### 2. Recording Talent Pool Consent on Verified Submission

- **Why at `submit()` rather than upload**: CV upload (`POST /api/v1/candidates/submissions`) is unverified; OTP verification in `ApplicationService.submit()` proves email ownership and creates the `Application` row.
- Inside the same database transaction as `ApplicationService.submit()` (where `candidate` is already locked `FOR UPDATE`):
  1. Read `talent_pool_months` from `system_settings`. If missing or `NULL`, rollback and raise `AppError("Thiếu cấu hình thời hạn lưu hồ sơ", status_code=503, code="configuration_error")`.
  2. Calculate `expires_at` using calendar months in `Asia/Ho_Chi_Minh` timezone:
     `((CAST(:at AS timestamptz) AT TIME ZONE 'Asia/Ho_Chi_Minh') + make_interval(months => :months)) AT TIME ZONE 'Asia/Ho_Chi_Minh'`.
  3. Query existing non-revoked consent for `candidate.id` (`revoked_at IS NULL`):
     - If none exists (first application or previous consent was revoked): insert a new `TalentPoolConsent` row with `candidate_id=candidate.id`, `application_id=application_id`, `source=ConsentSource.SUBMISSION_FORM`, `policy_ver=settings.talent_pool_policy_version`, `consented_at=now`, `expires_at=expires`.
     - If a non-revoked row already exists (whether still active or expired): update `application_id=application_id`, `source=ConsentSource.SUBMISSION_FORM`, `policy_ver=settings.talent_pool_policy_version`, `consented_at=now`, `expires_at=expires`. This respects the `talent_pool_one_active` unique partial index and refreshes the retention period when the candidate explicitly re-consents on a new application.
  4. Flush and record an `AuditEvent` (`action=AuditAction.TALENT_POOL_CONSENT_GRANTED`, `outcome=AuditOutcome.SUCCESS`, `target_type="application"`, `target_id=str(application_id)`, `metadata={"changes": {"consent_id": grant.id, "before": before, "after": after}}`) where `after` includes `policy_text=policy_text(version, months)` and `retention_months=months` (preserving full compatibility with `TalentPoolResponseHandler._evidence()`).
  5. If anything fails before commit, the entire transaction rolls back cleanly (no orphan application, no orphan consent, OTP remains usable).

### 3. Plain Thank-You Rejection Email

- `ApplicationReviewService.reject()` no longer queries `response_deadline_days` and no longer calls `ResponseLinkService.issue(purpose="TALENT_POOL_CONSENT", ...)`.
- `NotificationService.enqueue()` is called for `template_code="REJECT_THANK_YOU"` with `vars={"full_name": candidate.full_name, "job_title": job.title}` and no `secret_vars`.
- `REJECT_THANK_YOU` default template in `seeds.py`:
  - Subject: `"Cảm ơn bạn đã ứng tuyển – {job_title}"`
  - Body:
    ```
    Xin chào {full_name},
    Cảm ơn bạn đã quan tâm và ứng tuyển vào vị trí {job_title}.
    Rất tiếc hồ sơ của bạn chưa phù hợp ở đợt tuyển dụng lần này. Chúng tôi mong được đồng hành cùng bạn ở những cơ hội phù hợp trong tương lai.
    ```
  - `required_vars`: `("full_name", "job_title")`
- `TEMPLATE_SECRET_VARS` in `notifications/schemas.py` removes `REJECT_THANK_YOU`.
- Internal `reject_reason_code`, `reject_reason_text`, and AI scores are still never included in the email.
- Existing `TalentPoolResponseHandler` and `/api/v1/responses/*` remain operational for any legacy links already issued.

### 4. HR Talent Pool API & UI

- **Data source**: `talent_pool_consents` joined with `candidates` (excluding `candidates.anonymized_at IS NOT NULL` and `talent_pool_consents.revoked_at IS NOT NULL`), outer-joined with `applications` (`application_id`), `job_postings` (`job_id`), and `cv_submissions` (`submission_id`).
- **Expiry status semantics** (evaluated against `clock.utcnow()`):
  - `active`: `expires_at > now` (default filter)
  - `expiring_soon`: `expires_at > now AND expires_at <= now + 30 days`
  - `expired`: `expires_at <= now`
  - `all`: all non-revoked, non-anonymized consents
- **Search (`q`)**: case-insensitive escaped `ILIKE` match on `candidate.full_name`, `candidate.email`, `candidate.phone`, or `job_postings.title`.
- **Sorting**: `consented_at` (default `desc`), `expires_at`, or `full_name`; secondary tie-breaker `talent_pool_consents.id DESC`.
- **PDPA guard on CV access**: `GET /api/v1/talent-pool/{candidate_id}/cv` and `/cv/preview` ONLY allow access when the candidate has an **active, non-revoked, non-expired** consent (`revoked_at IS NULL AND expires_at > now`) and is not anonymized. Expired or revoked consents return `404 talent_pool_candidate_not_found`.
- **CV resolution for download/preview**: uses the `CvSubmission` referenced by `consent.application_id` if present; if `consent.application_id` is `NULL` (legacy `NO_MATCH_SCREEN`), falls back to the candidate's latest `CvSubmission` (`created_at DESC, id DESC`). Returns `404 cv_not_found` if no CV submission exists.
- **UI (`/app/hr/talent-pool`)**:
  - Accessible only to `HR` role; appears in sidebar under "Tuyển dụng" right after "Pipeline Hồ sơ ứng tuyển" without a `MOCK` badge.
  - Displays 3 summary count cards ("Còn hạn lưu trữ", "Sắp hết hạn (30 ngày)", "Đã hết hạn"), search input (debounced 400ms), status filter dropdown, sort dropdown, paginated table, and action buttons (**Xem CV** and **Tải CV**).
  - For expired rows or rows without a CV, **Xem CV** and **Tải CV** buttons are disabled with clear visual indication.
  - Clicking **Xem CV** opens a modal showing candidate metadata and inline CV preview: PDF via Blob URL `<iframe title="Xem trước CV">` + "Mở tab mới" link (revoking Blob URL on close/unmount), or DOCX via extracted `<pre>` text with truncation notice.

## Design and Alternatives

### Layer Architecture

- **Backend**:
  - `app/modules/candidates/consent_service.py`: shared helper `grant_submission_consent(session, settings, *, candidate_id, application_id, now)` called by `ApplicationService.submit()` (reuses `policy_text` and `grant_values` format for audit consistency).
  - `app/modules/talent_pool/`:
    - `schemas.py`: Pydantic request filters (`TalentPoolFilters`) and response models (`TalentPoolItemOut`, `TalentPoolCountsOut`, `TalentPoolListOut`), reusing `CvPreviewOut` from `applications/review_schemas.py`.
    - `repository.py`: SQLAlchemy queries for counts, filtered paginated listing, and active-consent CV lookup.
    - `service.py`: `TalentPoolService` orchestrating repository queries, encrypted CV loading/unpacking, thread-offloaded `extract_cv_text`, and audit logging (`TALENT_POOL_LISTED`, `TALENT_POOL_CV_DOWNLOADED`, `TALENT_POOL_CV_PREVIEWED`).
    - `router.py`: `APIRouter(prefix="/talent-pool", tags=["talent-pool"])` mounted on `api_router` (`/api/v1`), enforcing `HrPrincipal` and `Cache-Control: private, no-store`.
- **Frontend**:
  - `frontend/src/features/talent-pool/`: `types.ts`, `api.ts`, `TalentPoolCvModal.tsx`, `TalentPoolPage.tsx`, plus unit/component tests.
  - `frontend/src/features/candidates/`: updated copy in `ApplyModal.tsx` and `validation.ts`.

### Alternatives Considered

1. **Separate optional checkbox for Talent Pool vs. Single merged mandatory checkbox**:
   - *Chosen*: Single mandatory checkbox (explicit user decision). Simplifies UX, removes post-rejection drop-off, and keeps `SubmissionService` contract unchanged.
2. **Record consent at CV upload vs. OTP-verified application submit**:
   - *Chosen*: Record at `ApplicationService.submit()` (after OTP verification). Prevents unverified uploads from creating or overwriting consent records for an arbitrary email address, and guarantees `application_id` is linked.
3. **Delete `TalentPoolResponseHandler` vs. Keep for legacy links**:
   - *Chosen*: Keep handler intact while stopping `reject()` from issuing new links. Zero breakage for any already-sent rejection emails and preserves existing response-link test coverage.
4. **Separate `/counts` endpoint vs. Embedded `counts` in `GET /api/v1/talent-pool`**:
   - *Chosen*: Embed `counts` in `TalentPoolListOut`. One atomic snapshot, fewer HTTP requests, simpler frontend query management.

## API Contract and Errors

### New Endpoints (all require `HrPrincipal`, return `Cache-Control: private, no-store`)

#### `GET /api/v1/talent-pool`

- **Query parameters (`TalentPoolFilters`)**:
  - `page`: `int = 1` (`1..1_000_000`)
  - `page_size`: `int = 20` (`1..100`)
  - `q`: `str | None = None` (`max_length=200`)
  - `status`: `"active" | "expiring_soon" | "expired" | "all"` (default `"active"`)
  - `sort`: `"consented_at" | "expires_at" | "full_name"` (default `"consented_at"`)
  - `order`: `"asc" | "desc"` (default `"desc"`)
- **200 OK (`TalentPoolListOut`)**:
  ```json
  {
    "items": [
      {
        "consent_id": 1,
        "candidate_id": 42,
        "full_name": "Nguyễn Văn A",
        "email": "ung.vien@example.test",
        "phone": "0912345678",
        "application_id": 100,
        "job_id": 11,
        "job_title": "Kỹ sư dữ liệu",
        "application_status": "REJECTED",
        "ai_total_score": "72.50",
        "source": "SUBMISSION_FORM",
        "policy_ver": "talent-pool-v1",
        "consented_at": "2026-11-29T10:00:00Z",
        "expires_at": "2027-11-29T10:00:00Z",
        "is_expired": false,
        "cv_original_name": "cv.pdf",
        "cv_mime_type": "application/pdf"
      }
    ],
    "total": 1,
    "page": 1,
    "page_size": 20,
    "counts": {
      "active": 1,
      "expiring_soon": 0,
      "expired": 0
    }
  }
  ```
- **Errors**: `401` unauthenticated, `403` non-HR, `422` invalid query parameters.

#### `GET /api/v1/talent-pool/{candidate_id}/cv`

- **Path parameter**: `candidate_id: int` (`1..9_223_372_036_854_775_807`)
- **200 OK**: raw CV bytes with `Content-Type: <cv_mime_type>`, `Content-Disposition: attachment; filename*=UTF-8''<encoded>`, `Cache-Control: private, no-store`.
- **Errors**:
  - `401` / `403` unauthorized / non-HR
  - `404 talent_pool_candidate_not_found` (candidate missing, anonymized, revoked, or consent expired)
  - `404 cv_not_found` (no CV submission attached)
  - `503 cv_unavailable` (storage unconfigured or read/decrypt failure)

#### `GET /api/v1/talent-pool/{candidate_id}/cv/preview`

- **Path parameter**: `candidate_id: int` (`1..9_223_372_036_854_775_807`)
- **200 OK (`CvPreviewOut`)**: `{ "filename": "...", "mime_type": "...", "text": "...", "is_truncated": false }` with `Cache-Control: private, no-store`.
- **Errors**:
  - `401` / `403` unauthorized / non-HR
  - `404 talent_pool_candidate_not_found` / `404 cv_not_found`
  - `422 cv_unreadable` (`CvRejected` during extraction)
  - `503 cv_unavailable` (storage unconfigured or read/decrypt failure)

### Modified Existing Endpoints

- `POST /api/v1/applications`: same request/response contract (`201 Created`). Side effect: atomically grants/refreshes `talent_pool_consents` (`SUBMISSION_FORM`) and records `talent_pool.consent_granted`. Returns `503 configuration_error` if `system_settings.talent_pool_months` is missing.
- `POST /api/v1/applications/{application_id}/reject`: same request/response contract (`200 OK`). Side effect: queues plain thank-you `REJECT_THANK_YOU` email and creates **0** `response_links` rows.

## Storage and Migration

- **New Alembic migration**: `backend/alembic/versions/20261129_talent_pool_submission.py`
  - `revision = "talent_pool_submission"`, `down_revision = "application_screening"`
  - `upgrade()`:
    1. `ALTER TYPE consent_source ADD VALUE IF NOT EXISTS 'SUBMISSION_FORM'` (safe inside transaction in PostgreSQL 12+ when not referenced in the same transaction; verified via migration integration test).
    2. Update existing `email_templates` row for `code = 'REJECT_THANK_YOU'` when `'consent_url' = ANY(required_vars)` to set the new plain thank-you `body` and `required_vars = ARRAY['full_name', 'job_title']` in a single `UPDATE` (passes `trg_template_required_vars` trigger). Any admin-edited template without `consent_url` is preserved untouched.
  - `downgrade()`:
    - Restores the previous `REJECT_THANK_YOU` body and `required_vars` if it matches the migration's plain thank-you template. Note: PostgreSQL does not support removing individual enum values cleanly in-place without recreating the type, so `SUBMISSION_FORM` value remains in `consent_source` on downgrade (documented in migration docstring).
- **Existing data**:
  - Existing `talent_pool_consents` rows with `source = 'THANK_YOU_LINK'` or `'NO_MATCH_SCREEN'` remain valid and appear in `/api/v1/talent-pool`.
  - No backfill is invented for past applications whose candidates did not consent to talent pool retention.

## Acceptance Criteria and Verification

1. **Combined consent checkbox**: `ApplyModal` displays the 12-month talent pool retention text inside the mandatory consent checkbox; unchecked submission is blocked with a Vietnamese validation message.
2. **Automatic consent on submit**: submitting an application via `POST /api/v1/applications` creates a `talent_pool_consents` row (`source='SUBMISSION_FORM'`, `expires_at` = +12 calendar months in `Asia/Ho_Chi_Minh`) and records `talent_pool.consent_granted`; re-applying to a second job updates the active consent cleanly without `IntegrityError`; rolling back submit rolls back the consent too.
3. **Plain rejection email**: rejecting an application via `POST /api/v1/applications/{id}/reject` creates zero `response_links` rows and delivers a thank-you email containing candidate name and job title, without `/r/` links and without internal rejection reasons.
4. **HR Talent Pool API**:
   - `GET /api/v1/talent-pool` returns paginated items + counts, filters by `active` / `expiring_soon` / `expired` / `all`, searches across name/email/phone/job title, excludes revoked & anonymized candidates, sets `Cache-Control: private, no-store`, and logs `talent_pool.listed`.
   - `GET /api/v1/talent-pool/{candidate_id}/cv` and `/cv/preview` work for active consents, log audit events, and return `404` for expired/revoked/missing candidates, `422` for unreadable CV, `503` for storage failures.
   - Non-HR roles (Admin, Interviewer) receive `403` on all 3 endpoints.
5. **HR Talent Pool UI**: `/app/hr/talent-pool` renders in HR sidebar (no `MOCK` badge), shows count cards, search/filter/sort/pagination, inline PDF/DOCX CV preview modal with Blob URL cleanup, CV download, and disabled actions for expired entries.
6. **Verification commands**:
   - Backend: Alembic upgrade on test DB & dev DB, `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest`
   - Frontend: `pnpm run typecheck`, `pnpm test`, `pnpm run build`
   - General: `git diff --check`
