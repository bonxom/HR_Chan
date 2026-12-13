# HR Recruitment Reports (AI Screening Effectiveness, Funnel, and Export) Implementation Plan

> **For agentic workers:** Use `executing-plans` (or `subagent-driven-development` if
> authorized) to implement this plan task by task after the user approves the plan.
> Steps use checkbox (`- [ ]`) syntax for tracking. Do not commit, push, or apply
> migrations to an existing application database without explicit user authorization.

**Goal:** Deliver real HR recruitment reports on `/app/hr/reports` — AI screening
effectiveness (`UC1.13`), recruitment funnel through interview outcome (`UC1.12`),
common filters (`UC1.11`), and Excel/PDF exports with audit logging (`UC1.15`) — while
retaining the deferred Probation report (`UC1.14`) on an explicitly marked `MOCK` tab.

**Architecture:** Add a dedicated `backend/src/app/modules/reports/` module following
`router -> service -> repository` plus pure stateless `exporters.py`. `ReportService`
owns a dedicated `REPEATABLE READ, READ ONLY` PostgreSQL snapshot transaction via
`session_factory`, captures `as_of = statement_timestamp()`, builds an immutable DTO
with per-metric `rate_samples`, closes the snapshot before rendering `.xlsx`/`.pdf` in
`asyncio.to_thread(...)`, and commits `AuditAction.REPORT_EXPORTED` in a separate short
read-write transaction. The React frontend replaces the static mock screen with a
three-tab workspace backed by TanStack Query and `apiBlob`.

**Tech Stack:** Python 3.12+, FastAPI, Pydantic v2, async SQLAlchemy 2.x, PostgreSQL,
Alembic, `openpyxl`, `reportlab` (with bundled Liberation Sans TTF fonts), pytest,
HTTPX, Ruff; React 19, TypeScript, TanStack Query, Tailwind CSS, Vitest, Testing Library.

**Spec:** [HR Recruitment Reports Design](../specs/2026-12-10-hr-reports-ai-funnel-design.md).

## Goal and References

Read the approved [spec](../specs/2026-12-10-hr-reports-ai-funnel-design.md) and the
[workflow](../../engineering/workflow.md),
[general](../../engineering/conventions/general.md),
[backend](../../engineering/conventions/backend.md),
[database](../../engineering/conventions/database.md),
[frontend](../../engineering/conventions/frontend.md), and
[testing](../../engineering/conventions/testing.md) conventions before execution.

## Global Constraints

- **Authorization & Privacy**: All `/api/v1/reports/*` endpoints require `HrPrincipal`
  (`401 invalid_session` unauthenticated, `403 forbidden` for Admin or non-HR roles).
  Zero candidate PII (name, email, phone, CV text, or `evidence_quote`) may appear in
  SQL selections, JSON responses, `.xlsx`/`.pdf` exports, or `audit_events` metadata.
  Do not load free-text `Interview.decline_reason`; select only the SQL-derived boolean
  `latest_interview_is_expiry_decline` needed for the historical expiry fallback.
- **Timezone & Cohort**: Date filters use `Asia/Ho_Chi_Minh` (`UTC+7`) inclusive dates
  mapped to half-open UTC bounds on `applications.submitted_at`. Default is the last 30
  inclusive days; max range is 366 days. Single-sided date bounds and reversed ranges
  return `422 invalid_date_range`.
- **Snapshot Consistency**: Every report read and export opens its own dedicated
  `REPEATABLE READ, READ ONLY` transaction via `session_factory` (never reusing the
  session touched by authentication), establishes `as_of = statement_timestamp()` on the
  first read, closes the snapshot before rendering export bytes, and commits export audit
  events in a separate short read-write transaction only after rendering succeeds.
- **Per-Metric `rate_samples`**: Every DTO containing percentage fields includes
  `rate_samples: dict[str, RateSampleOut]` (`sample_count: int`, `is_small_sample: bool`
  where `0 < sample_count < 10`). Zero denominators yield `null` percentage,
  `sample_count = 0`, `is_small_sample = false`, rendered as `Chưa có dữ liệu`.
- **Milestone vs Current Decision**: AI/HR alignment uses current decision (`hr_invited`,
  `hr_rejected`, `hr_pending`); funnel stages and `avg_submit_to_invite_hours` use the
  historical invitation milestone (`ever_invited`) and earliest `interviews.created_at`.
  Each application is counted once regardless of interview count.
- **Unknown Interview Outcomes**: `INTERVIEW_FAILED` without an `InterviewResult` is
  `interview_outcome_unknown_count`, not proof of attendance, FAIL, or NO_SHOW. Exclude it
  from attended counts and interview pass-rate denominators; expose it in recommendation
  cohorts and funnel drop-offs with the label `Chưa xác định kết quả PV`.
- **Export Safety & Headers**: `.xlsx` writes all text cells as literal strings
  (`data_type == "s"`, `quotePrefix = True` for formula-like prefixes `=`, `+`, `-`, `@`,
  or leading whitespace/tabs/CR/LF followed by those prefixes) and numeric aggregates as
  numeric cells; zero external-link relationships. `Content-Disposition` includes both
  `filename="..."` and `filename*=UTF-8''...` so `apiBlob` parses the exact filename,
  and CORS exposes `Content-Disposition`.
- **No Unapproved Side Effects**: Do not commit, push, deploy, or migrate any existing
  application database without authorization. Work exclusively on branch
  `feat/hr-reports-ai-funnel`.

## Constraints and Dependencies

- Execute Tasks 1–5 (Backend) in order; Tasks 6–8 (Frontend) consume the Task 2/4 API
  contracts; Task 9 updates docs and runs full verification.
- Tooling prerequisites:
  - Backend commands run from `backend/` using `uv run ...`.
  - Integration and performance tests require `TEST_DATABASE_URL` pointing to a
    dedicated, migrated PostgreSQL test database (never the application database).
    Before running integration tests, verify whether `TEST_DATABASE_URL` is configured
    and migrated to revision `0013`. If unavailable, report database/performance checks as
    skipped/unverified rather than claiming they passed.
  - Frontend commands run from `frontend/` using `pnpm ...`.
- Files that must remain unchanged: `backend/src/app/modules/ai_usage/*`,
  `backend/src/app/modules/applications/screening_service.py`,
  `backend/src/app/modules/interviews/*`, and existing migrations `0001`–`0012`.

---

## Task 1: Dependencies, Bundled Font Assets, Audit Allowlist, CORS Header, and Migration `0013`

**Files:**
- Modify: `backend/pyproject.toml`
- Modify: `backend/uv.lock`
- Create: `backend/src/app/modules/reports/__init__.py`
- Create: `backend/src/app/modules/reports/assets/LiberationSans-Regular.ttf`
- Create: `backend/src/app/modules/reports/assets/LiberationSans-Bold.ttf`
- Create: `backend/src/app/modules/reports/assets/LICENSE.Liberation`
- Modify: `backend/src/app/modules/audit/schemas.py`
- Modify: `backend/src/app/main.py`
- Create: `backend/alembic/versions/0013_report_indexes.py`
- Test: `backend/tests/unit/test_audit_visibility.py` (append audit allowlist test) and `backend/tests/integration/test_api.py` (verify CORS exposes `Content-Disposition`)

**Interfaces:**
- Produces:
  - `openpyxl` and `reportlab` installed in `backend/.venv` and locked in `backend/uv.lock`.
  - Bundled font files at `backend/src/app/modules/reports/assets/LiberationSans-{Regular,Bold}.ttf`.
  - `AuditAction.REPORT_EXPORTED = "report.exported"` and allowlisted keys `report_type`,
    `export_format`, `from_date`, `to_date`, `department_id`, `job_id`, `criteria_set_id`
    in `app.modules.audit.schemas`.
  - `CORSMiddleware(..., expose_headers=["Content-Disposition"])` in `app.main`.
  - Alembic revision `0013` (`down_revision = "0012"`) with `ix_applications_submitted_job`,
    `ix_interviews_application_id_id`, and `ix_response_links_interview_outcome`.

- [ ] **Step 1: Write failing tests for `AuditAction.REPORT_EXPORTED` metadata sanitization and CORS `Access-Control-Expose-Headers`**
  - Add a unit test in `backend/tests/unit/test_audit_visibility.py` asserting `AuditAction.REPORT_EXPORTED == "report.exported"` and `sanitize_metadata({"report_type": "ai-screening", "export_format": "xlsx", "from_date": "2026-11-11", "to_date": "2026-12-10", "department_id": 1, "job_id": 10, "criteria_set_id": 21})` succeeds while candidate PII keys (e.g. `email`, `cv_name`) are rejected.
  - Add a test in `backend/tests/integration/test_api.py` sending `GET /health` with `Origin: http://localhost:5173` and asserting `Content-Disposition` appears in `Access-Control-Expose-Headers`. Check exposure on the actual GET response; an OPTIONS preflight does not return this header even when CORS is configured correctly.
- [ ] **Step 2: Run targeted tests and observe Red**
  - Run: `cd backend && uv run pytest tests/unit/test_audit_visibility.py tests/integration/test_api.py -q`
  - Expected: FAIL (`AttributeError: REPORT_EXPORTED` and missing `Content-Disposition` in `Access-Control-Expose-Headers`).
- [ ] **Step 3: Install dependencies, copy font assets, update `audit/schemas.py`, `main.py`, and write migration `0013`**
  - Run: `cd backend && uv add "openpyxl>=3.1,<4" "reportlab>=4.2,<5"`
  - Copy `/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf`, `/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf`, and `/usr/share/doc/fonts-liberation/copyright` (as `LICENSE.Liberation`) into `backend/src/app/modules/reports/assets/`.
  - Create empty `backend/src/app/modules/reports/__init__.py`.
  - Add `AuditAction.REPORT_EXPORTED = "report.exported"` and the 7 metadata keys to `METADATA_ALLOWLIST` in `backend/src/app/modules/audit/schemas.py`.
  - Add `expose_headers=["Content-Disposition"]` to `CORSMiddleware` in `backend/src/app/main.py`.
  - Create `backend/alembic/versions/0013_report_indexes.py` (`revision = "0013"`, `down_revision = "0012"`) creating and cleanly dropping:
    - `ix_applications_submitted_job` on `applications (submitted_at, job_id)`
    - `ix_interviews_application_id_id` on `interviews (application_id, id)`
    - `ix_response_links_interview_outcome` on `response_links (interview_id, id) WHERE purpose = 'CONFIRM_INTERVIEW' AND outcome IS NOT NULL`
- [ ] **Step 4: Re-run targeted tests and verify Green**
  - Run: `cd backend && uv run pytest tests/unit/test_audit_visibility.py tests/integration/test_api.py -q`
  - Expected: PASS.

---

## Task 2: Report Schemas and Pure Calculation Engine (`schemas.py`, `calculations.py`)

**Files:**
- Create: `backend/src/app/modules/reports/schemas.py`
- Create: `backend/src/app/modules/reports/calculations.py`
- Test: `backend/tests/unit/test_reports_service.py`

**Interfaces:**
- Consumes: `ApplicationStatus`, `AiScoreStatus` from `app.modules.applications.models`; `Recommendation` from `app.modules.applications.screening_contracts`; `PassFail` from `app.modules.interviews.models`; `LinkOutcome` from `app.core.response_links`; `COMPANY_TZ` from `app.core.interview_scheduler`; `AppError` from `app.core.exceptions`.
- Produces:
  - Schemas in `app.modules.reports.schemas`:
    - `ReportType` (`"ai-screening"`, `"funnel"`), `ExportFormat` (`"xlsx"`, `"pdf"`), `BreakdownGroupBy` (`"job"`, `"criteria_version"`), `RecommendationCohortKey` (`"INVITE_RECOMMENDED"`, `"CONSIDER"`, `"LOW_SCORE"`, `"REVIEW_REQUIRED"`, `"UNSCORED"`), `FunnelStageKey` (`"SUBMITTED"`, `"INVITED"`, `"ATTENDED"`, `"PASSED"`).
    - `RateSampleOut(sample_count: int, is_small_sample: bool)` (derived helper `rate_sample(count: int) -> RateSampleOut`).
    - `ReportFiltersOut`, `AiScreeningReportOut`, `FunnelReportOut`, and all nested models matching the exact field names and `Decimal` 2-decimal string serialization in the spec.
  - Pure data structures & functions in `app.modules.reports.calculations`:
    - `NormalizedApplicationRow` (frozen dataclass with non-PII fields: `application_id`, `job_id`, `job_title`, `department_id`, `department_name`, `criteria_set_id`, `criteria_version_no`, `job_threshold`, `submitted_at`, `status`, `ai_status`, `ai_total_score`, `ai_recommendation`, `ai_scored_at`, `has_any_interview`, `first_interview_created_at`, `latest_interview_is_expiry_decline: bool`, `latest_confirm_link_outcome`, `latest_result`, `latest_result_no_show: bool | None`). Preserve `None` when no result row exists, `True` for a recorded NO_SHOW, and `False` for a recorded PASS/FAIL; a null `latest_result` alone does not distinguish missing results from NO_SHOW.
    - `resolve_date_window(from_date: date | None, to_date: date | None, now_utc: datetime) -> tuple[date, date, datetime, datetime]`
    - `build_ai_screening_report(rows: list[NormalizedApplicationRow], *, filters: AiScreeningFiltersOut, as_of: datetime) -> AiScreeningReportOut`
    - `build_funnel_report(rows: list[NormalizedApplicationRow], *, filters: FunnelFiltersOut, as_of: datetime) -> FunnelReportOut`

- [ ] **Step 1: Write comprehensive failing unit tests in `backend/tests/unit/test_reports_service.py`**
  - Date window tests: default 30 inclusive days in `UTC+7`, half-open UTC boundaries (`00:00+07` → `17:00Z` previous day), single-sided bound raises `AppError(422, "invalid_date_range")`, reversed range raises `AppError(422, "invalid_date_range")`, 366 days passes, 367 days raises `AppError(422, "date_range_too_long")`.
  - AI screening tests:
    - All AI statuses (`SCORED`, `NEEDS_REVIEW`, `FAILED`, `PENDING`), verifying `NEEDS_REVIEW`/`FAILED` map to `UNSCORED` even if `ai_recommendation` was stored as `REVIEW_REQUIRED`, and `avg_submit_to_scored_hours` only averages `SCORED` rows.
    - Score buckets (`0-19`, `20-39`, `40-59`, `60-79`, `80-100` including boundary scores `0`, `19.99`, `20.00`, `80.00`, `100.00`), `avg_score`, even/odd `median_score`.
    - `ai_hr_agreement_rate`, `low_score_hr_override_rate`, `invite_recommended_hr_invite_rate`, `invite_recommended_interview_pass_rate`, and `rate_samples` on every percentage object.
    - 100-application cohort with 1 PASS and 0 FAIL: `summary.is_small_sample == False`, `interview_pass_rate == Decimal("100.00")`, `rate_samples["interview_pass_rate"] == RateSampleOut(sample_count=1, is_small_sample=True)`.
    - Zero-denominator rates return `None`, `sample_count == 0`, `is_small_sample == False`.
    - `breakdown` for `group_by="job"` and `group_by="criteria_version"`, verifying ordering and `rate_samples`.
  - Funnel tests:
    - Sequence `invite -> HR cancel -> HR reject`: `INVITED` remains 1, current disposition moves from `awaiting_interview_or_result_count` → `returned_to_review_count` → `rejected_after_invitation_count`, `rejected_at_screening_count == 0`, `avg_submit_to_invite_hours` keeps first interview time.
    - Sequence `invite -> HR cancel -> re-invite`: `INVITED` remains 1, disposition returns to `awaiting_interview_or_result_count`, timing uses first interview.
    - Never-invited rejection counts only in `rejected_at_screening_count`.
    - Distinction between `candidate_declined_count` (`LinkOutcome.DECLINED`), `candidate_no_response_count` (`LinkOutcome.EXPIRED` and the boolean expiry fallback only when no completed confirm link exists), recorded `interview_no_show_count`, recorded `interview_failed_count`, and `PASSED`.
    - An `INTERVIEW_FAILED` application with no result row increments only `interview_outcome_unknown_count` among outcome categories. It remains invited but is excluded from `ATTENDED`, `PASSED`, failed/no-show counts, and interview pass-rate denominators. Assert the unknown count in both its recommendation cohort and funnel drop-offs; test a cohort mixing unknown, recorded FAIL, recorded NO_SHOW, and PASS.
    - Partition invariant: sum of all 10 `dropoffs` fields + `PASSED` == `SUBMITTED`, and `SUBMITTED >= INVITED >= ATTENDED >= PASSED`. Known results take precedence over status fallbacks; each application has exactly one current disposition.
    - `by_job` breakdown with `rate_samples` and `probation_stage_available is False`.
- [ ] **Step 2: Run unit tests and observe Red**
  - Run: `cd backend && uv run pytest tests/unit/test_reports_service.py -q`
  - Expected: FAIL (`ModuleNotFoundError: No module named 'app.modules.reports.calculations'`).
- [ ] **Step 3: Implement `schemas.py` and `calculations.py`**
  - Implement all Pydantic schemas with `PlainSerializer` for 2-decimal `Decimal` strings (`ROUND_HALF_UP`).
  - Implement `resolve_date_window`, row classification helpers (`_hr_decision`, `_ever_invited`, `_interview_outcome`, `_dropoff_bucket`), `build_ai_screening_report`, and `build_funnel_report`.
- [ ] **Step 4: Run unit tests and verify Green**
  - Run: `cd backend && uv run pytest tests/unit/test_reports_service.py -q`
  - Expected: PASS.

---

## Task 3: Excel (`.xlsx`) and PDF (`.pdf`) Exporters (`exporters.py`)

**Files:**
- Create: `backend/src/app/modules/reports/exporters.py`
- Test: `backend/tests/unit/test_reports_exporters.py`

**Interfaces:**
- Consumes: `AiScreeningReportOut`, `FunnelReportOut` from `app.modules.reports.schemas`; `COMPANY_TZ` from `app.core.interview_scheduler`; font files in `app/modules/reports/assets/`.
- Produces:
  - `ExportMetadata(exporter_name: str, exported_at: datetime)`
  - `render_ai_screening_xlsx(report: AiScreeningReportOut, meta: ExportMetadata) -> bytes`
  - `render_funnel_xlsx(report: FunnelReportOut, meta: ExportMetadata) -> bytes`
  - `render_ai_screening_pdf(report: AiScreeningReportOut, meta: ExportMetadata) -> bytes`
  - `render_funnel_pdf(report: FunnelReportOut, meta: ExportMetadata) -> bytes`

- [ ] **Step 1: Write failing exporter unit tests in `backend/tests/unit/test_reports_exporters.py`**
  - Test `render_ai_screening_xlsx` and `render_funnel_xlsx`:
    - Reopen bytes with `openpyxl.load_workbook(BytesIO(data), data_only=False)`.
    - Verify sheet names match spec (`Tổng quan & Phân bố điểm`, `Hiệu quả theo khuyến nghị AI`, `Phân rã chi tiết`; `Phễu tuyển dụng`, `Phân rã theo tin tuyển dụng`).
    - Verify report title, date range, filter labels, exporter name, export timestamp (`UTC+7`), observation timestamp (`Dữ liệu tính đến`), `n = ...` sample counts, small-sample warnings (including a small rate sample inside a 100-app cohort), unknown-outcome count labeled `Chưa xác định kết quả PV`, and zero candidate PII.
    - Formula-injection safety test: pass job title `=1+1`, department name `+SUM(1,1)`, exporter name `-1+1`, and additional titles `@SUM(1,1)`, ` =HYPERLINK("http://x")`, `\t=1+1`, `\n=1+1`, `\r=1+1`. Reopen with `data_only=False` and assert every text cell retains its exact original text, has `cell.data_type != "f"`, actual numeric aggregate cells are numeric (`isinstance(cell.value, (int, float))`), and the `.xlsx` zip archive contains no `externalLinks` entries.
  - Test `render_ai_screening_pdf` and `render_funnel_pdf`:
    - Parse bytes with `pypdf.PdfReader(BytesIO(data))`.
    - Assert valid PDF (`len(reader.pages) >= 1`), extracted text contains Vietnamese titles/labels (with diacritics intact), `Dữ liệu tính đến`, exporter name, filter labels, `n = ...`, small-sample warning, unknown-outcome label/count, and numeric aggregates matching the input DTO.
    - Assert PDF streams include vector drawing commands (charts present) and zero PII.
- [ ] **Step 2: Run exporter tests and observe Red**
  - Run: `cd backend && uv run pytest tests/unit/test_reports_exporters.py -q`
  - Expected: FAIL (`ModuleNotFoundError: No module named 'app.modules.reports.exporters'`).
- [ ] **Step 3: Implement `exporters.py`**
  - Implement `_write_text_cell(ws, row, col, value)` that sets `cell.value = str(value)`, forces `cell.data_type = "s"`, and sets `cell.quotePrefix = True` when `value.lstrip(" \t\r\n")` starts with `("=", "+", "-", "@")` so both `openpyxl` and Excel treat it strictly as a literal string while preserving exact visible text.
  - Implement `_write_number_cell(ws, row, col, value, number_format=...)` for real numeric aggregates.
  - Register `LiberationSans` and `LiberationSans-Bold` once from `Path(__file__).resolve().parent / "assets"` for ReportLab.
  - Build ReportLab vector bar charts (`VerticalBarChart` for AI score distribution & recommendation cohort comparison; `HorizontalBarChart` for 4-stage recruitment funnel) and clean wrapped Paragraph tables.
- [ ] **Step 4: Run exporter tests and verify Green**
  - Run: `cd backend && uv run pytest tests/unit/test_reports_exporters.py -q`
  - Expected: PASS.

---

## Task 4: Read-Only Repository, Snapshot Service, and HTTP Router (`repository.py`, `service.py`, `router.py`)

**Files:**
- Create: `backend/src/app/modules/reports/repository.py`
- Create: `backend/src/app/modules/reports/service.py`
- Create: `backend/src/app/modules/reports/router.py`
- Modify: `backend/src/app/api/v1/router.py`
- Modify/Test: `backend/tests/integration/test_api.py` (`EXPECTED_PATHS` OpenAPI inventory)
- Test: `backend/tests/integration/test_reports_api.py`

**Interfaces:**
- Consumes: `HrPrincipal` from `app.core.security`; `AuditAction`, `AuditEventInput` from `app.modules.audit.schemas`; `AuditOutcome` from `app.modules.audit.models`; `record_event` from `app.modules.audit.service`; `calculations.*`, `exporters.*`, `schemas.*`.
- Produces:
  - `router` registered under `/api/v1` in `backend/src/app/api/v1/router.py`:
    - `GET /api/v1/reports/filters`
    - `GET /api/v1/reports/ai-screening`
    - `GET /api/v1/reports/funnel`
    - `GET /api/v1/reports/{report_type}/export`
  - `ReportService(session_factory)` opening dedicated `REPEATABLE READ, READ ONLY` transactions and returning DTOs or `(bytes, content_type, filename)`.

- [ ] **Step 1: Write failing integration tests in `backend/tests/integration/test_reports_api.py`**
  - Add the four report paths listed above to `EXPECTED_PATHS` in `backend/tests/integration/test_api.py` before mounting the new router, so the existing exact OpenAPI inventory check establishes Red as well.
  - Auth & RBAC: anonymous → `401 invalid_session`; `ADMIN`, `INTERVIEWER`, `DEPT_MANAGER`, `PROBATION` → `403 forbidden`; `HR` → `200`.
  - Filter options `GET /api/v1/reports/filters`: returns departments, jobs, criteria versions, default 30-day UTC+7 dates.
  - Filter validation: reversed dates (`422 invalid_date_range`), single bound (`422 invalid_date_range`), 367 days (`422 date_range_too_long`), unknown department/job/criteria_set (`404`), mismatched job/department or criteria_set/job (`422 filter_mismatch`), `criteria_set_id` without `job_id` (`422 job_required_for_criteria_set`), `group_by=criteria_version` without `job_id` (`422 job_required_for_criteria_breakdown`), `criteria_set_id` or `group_by` on `funnel` export (`422 invalid_filter_for_report`).
  - End-to-end AI screening & funnel reports over seeded real PostgreSQL records covering:
    - Multiple jobs/departments/criteria versions, all AI statuses (`SCORED`, `NEEDS_REVIEW`, `FAILED`, `PENDING`), recommendations (`INVITE_RECOMMENDED`, `CONSIDER`, `LOW_SCORE`, `REVIEW_REQUIRED`), HR overrides, candidate decline vs expired link, no-show, PASS, FAIL.
    - Invite → HR cancel → HR reject sequence and invite → HR cancel → re-invite sequence.
    - Large-cohort (10+) with small-sample rate (`n = 1` PASS) returning `rate_samples` warning.
    - `INTERVIEW_FAILED` without a result row reported as unknown, alongside recorded FAIL and NO_SHOW, verifying the ten-way drop-off partition and exclusion of unknowns from attendance/pass-rate samples.
    - Strict absence of candidate name, email, phone, and CV text across JSON, `.xlsx`, `.pdf`, and `audit_events`.
    - Seed a synthetic decline note containing distinctive contact details; inspect the normalized query result and SQL projection to verify only `latest_interview_is_expiry_decline` is selected, never the note itself. The note must be absent from JSON, both exports, audit metadata, and captured application logs.
  - Snapshot consistency test: monkeypatch a synchronization barrier between two repository queries inside `ReportService` while an independent committed session inserts/updates an application + interview result mid-request; assert the in-flight response stays on its original snapshot (consistent `as_of`, summary sums == breakdown sums) and a subsequent request sees the new data.
  - Export tests:
    - `ai-screening` & `funnel` in both `xlsx` & `pdf`: GET requests with `Origin: http://localhost:5173` return status `200`, `Content-Type`, `Content-Disposition` with both `filename="..."` and `filename*=UTF-8''...`, `Cache-Control: private, no-store`, `Access-Control-Expose-Headers` including `Content-Disposition`, and valid readable files with matching numbers and formula-injection-safe cells.
    - Empty cohort export → `409 report_empty` and zero `report.exported` audit rows.
    - Successful export writes exactly one `audit_events` row (`action = "report.exported"`, `target_type = "report"`, `target_id = report_type`, safe metadata only).
    - Simulated exporter exception → `500`, snapshot already closed before render, zero `report.exported` audit rows written.
- [ ] **Step 2: Run integration test and observe Red**
  - Run: `cd backend && uv run pytest tests/integration/test_api.py tests/integration/test_reports_api.py -q` (with `TEST_DATABASE_URL` when DB is available).
  - Expected: FAIL (the OpenAPI inventory expects four missing paths; report calls return `404 Not Found` or their module is missing). `test_api.py` does not require a database; database tests may skip when infrastructure is unavailable, but a skip is not Red evidence.
- [ ] **Step 3: Implement `repository.py`, `service.py`, `router.py`, and mount in `api/v1/router.py`**
  - In `repository.py`:
    - `snapshot_timestamp(session) -> datetime`: `SELECT statement_timestamp()`.
    - `fetch_filter_options(session)` returning departments, jobs, and criteria versions.
    - `fetch_department`, `fetch_job`, `fetch_criteria_set`, `fetch_account_full_name`.
    - `fetch_cohort_applications(session, start_utc, end_utc, *, department_id, job_id, criteria_set_id) -> list[NormalizedApplicationRow]`: single normalized query using CTEs / `DISTINCT ON` or `LATERAL` subqueries for `first_interview_created_at`, `latest_interview`, `latest_confirm_link_outcome`, and `latest_result`, selecting `Application.ai_result["recommendation"].astext` and `Application.ai_result["scored_at"].astext` (never selecting candidate PII or full `ai_result`).
    - Project `COALESCE(latest_interview.decline_reason = 'Không phản hồi trong thời hạn', false)` as `latest_interview_is_expiry_decline`. Do not select the raw `decline_reason` in outer or intermediate result projections; use only the boolean for the no-completed-link fallback.
  - In `service.py`:
    - Context manager `_snapshot_session()` opening `async with self.session_factory() as session:`, configuring `isolation_level="REPEATABLE READ"` on the connection and executing `SET TRANSACTION READ ONLY` before the first read, yielding `(session, as_of)` where `as_of = await repository.snapshot_timestamp(session)`.
    - `get_filters()`, `get_ai_screening(...)`, `get_funnel(...)`, and `export_report(principal_id, report_type, export_format, ...)` — closes snapshot before calling `asyncio.to_thread(renderer, report, meta)`, then opens a short `async with self.session_factory.begin() as audit_session:` to record `AuditAction.REPORT_EXPORTED`.
  - In `router.py`:
    - Mount 4 `GET` routes with `HrPrincipal`, construct `ReportService(request.app.state.session_factory)`, format `Content-Disposition: attachment; filename="..."; filename*=UTF-8''...` and `Cache-Control: private, no-store`.
  - Register `reports_router` in `backend/src/app/api/v1/router.py`; verify the four paths match the updated OpenAPI inventory exactly.
- [ ] **Step 4: Run backend unit + integration tests and verify Green**
  - Run: `cd backend && uv run pytest tests/unit/test_reports_service.py tests/unit/test_reports_exporters.py tests/integration/test_api.py tests/integration/test_reports_api.py -q`
  - Expected: PASS.

---

## Task 5: NFR02 Performance Benchmark Test (`test_reports_performance.py`)

**Files:**
- Create: `backend/tests/integration/test_reports_performance.py`

**Interfaces:**
- Consumes: Task 4 `/api/v1/reports/*` API and Task 1 migration `0013` indexes on a dedicated migrated `TEST_DATABASE_URL`.
- Produces: Repeatable synthetic 10,000-application / 366-day performance verification suite asserting JSON `< 5.0s` and Export `< 10.0s` across warm-up + 3 measured runs per case.

- [ ] **Step 1: Write `backend/tests/integration/test_reports_performance.py`**
  - Seed deterministic synthetic dataset (outside measured timing) via bulk SQL `INSERT`s:
    - 4 departments, 12 job postings, 2 criteria versions per job (24 criteria sets).
    - 10,000 applications evenly spread over 366 days (`2025-12-10` to `2026-12-10`, UTC+7), covering all `AiScoreStatus` values, all 4 scored recommendations, pending/rejected/invited/declined/expired/no-show/passed/failed outcomes, and multi-interview histories (up to 3 interviews + response links for cancelled/re-invited rows).
  - Run 1 warm-up + 3 timed requests (using `time.perf_counter()`, measuring full HTTP roundtrip including auth, validation, SQL, serialization/rendering, response body read, and export audit commit) for all 9 required cases:
    1. `GET /api/v1/reports/ai-screening` (full 366 days, unfiltered) — `< 5.0s`
    2. `GET /api/v1/reports/ai-screening` (full 366 days, filtered by `job_id`) — `< 5.0s`
    3. `GET /api/v1/reports/ai-screening` (full 366 days, filtered by `job_id` + `criteria_set_id`) — `< 5.0s`
    4. `GET /api/v1/reports/funnel` (full 366 days, unfiltered) — `< 5.0s`
    5. `GET /api/v1/reports/funnel` (full 366 days, filtered by `job_id`) — `< 5.0s`
    6. `GET /api/v1/reports/ai-screening/export?format=xlsx` (full 366 days) — `< 10.0s`
    7. `GET /api/v1/reports/ai-screening/export?format=pdf` (full 366 days) — `< 10.0s`
    8. `GET /api/v1/reports/funnel/export?format=xlsx` (full 366 days) — `< 10.0s`
    9. `GET /api/v1/reports/funnel/export?format=pdf` (full 366 days) — `< 10.0s`
  - Print recorded durations (each run + max), workload counts, CPU/memory info, Python version, and PostgreSQL `SELECT version()`.
- [ ] **Step 2: Run the performance suite in isolation (when `TEST_DATABASE_URL` is configured)**
  - Run: `cd backend && TEST_DATABASE_URL=... uv run pytest tests/integration/test_reports_performance.py -s -v`
  - Expected: All 9 cases PASS within `< 5s` / `< 10s`. If any case exceeds the limit, inspect `EXPLAIN ANALYZE` and optimize SQL/exporter before continuing. If `TEST_DATABASE_URL` is absent, record NFR02 as unverified due to missing infrastructure.

---

## Task 6: Frontend Types, Formatting Helpers, API Client, and Queries

**Files:**
- Create: `frontend/src/features/reports/types.ts`
- Create: `frontend/src/features/reports/format.ts`
- Create: `frontend/src/features/reports/api.ts`
- Create: `frontend/src/features/reports/queries.ts`
- Test: `frontend/src/features/reports/format.test.ts`
- Test: `frontend/src/features/reports/api.test.ts`

**Interfaces:**
- Consumes: `apiRequest`, `apiBlob` from `@/shared/services/client`; `useAuth` from `@/features/auth/AuthProvider`.
- Produces:
  - Exact TypeScript interfaces matching Task 2 JSON schemas (`RateSample`, `ReportFiltersResponse`, `AiScreeningReport`, `FunnelReport`, `ReportFilterParams`, `ReportTab`, `ExportFormat`).
  - Formatting helpers in `format.ts`: `formatPercent`, `formatRateSample`, `formatHours`, `formatScore`, `formatAsOfVietnam`, `validateDateRange`, `fallbackExportFilename`, `recommendationLabel`, `funnelStageLabel`.
  - API functions in `api.ts`: `getReportFilters`, `getAiScreeningReport`, `getFunnelReport`, `exportReport`.
  - Query hooks in `queries.ts`: `useReportFilters`, `useAiScreeningReport`, `useFunnelReport`.

- [ ] **Step 1: Write failing tests in `format.test.ts` and `api.test.ts`**
  - `format.test.ts`: test `null` rate → `"Chưa có dữ liệu"`, non-null rate formatting (`"88.50%"`), `n = sample_count` text, `validateDateRange` (reversed range, > 366 days, valid 366 days), `formatAsOfVietnam` (`UTC+7` output).
  - `api.test.ts`: stub `fetch` via `@/test/apiStub`, test query-string serialization for `getAiScreeningReport`, `getFunnelReport`, and `exportReport` asserting `apiBlob` returns the exact filename decoded from `Content-Disposition: attachment; filename="..."; filename*=UTF-8''bao-cao-ai-screening-2026-11-11-den-2026-12-10.xlsx`.
- [ ] **Step 2: Run Vitest on new tests and observe Red**
  - Run: `cd frontend && pnpm test src/features/reports/format.test.ts src/features/reports/api.test.ts`
  - Expected: FAIL (missing modules).
- [ ] **Step 3: Implement `types.ts`, `format.ts`, `api.ts`, and `queries.ts`**
- [ ] **Step 4: Re-run Vitest and verify Green**
  - Run: `cd frontend && pnpm test src/features/reports/format.test.ts src/features/reports/api.test.ts`
  - Expected: PASS.

---

## Task 7: Frontend Filters Bar and AI Screening Report View

**Files:**
- Create: `frontend/src/features/reports/ReportFiltersBar.tsx`
- Create: `frontend/src/features/reports/AiScreeningReportView.tsx`
- Create/Test: `frontend/src/features/reports/ReportFiltersBar.test.tsx`
- Create/Test: `frontend/src/features/reports/AiScreeningReportView.test.tsx`

**Interfaces:**
- Consumes: `types.ts`, `format.ts`, UI primitives (`Card`, `Button`, `Badge`).
- Produces:
  - `ReportFiltersBar` component supporting quick presets (`7 ngày`, `30 ngày`, `90 ngày`, `12 tháng`), `from_date`/`to_date` inputs with client validation errors, cascading `Phòng ban` → `Tin tuyển dụng` → `Phiên bản tiêu chí` (AI tab only), and reset button.
  - `AiScreeningReportView` component displaying:
    - Observation timestamp (`Dữ liệu tính đến ...`).
    - Small-sample amber banner when `summary.is_small_sample` is true.
    - KPI cards (Tổng hồ sơ & trạng thái chấm AI, Độ tương đồng AI ↔ HR, Tỷ lệ HR override điểm thấp, Tỷ lệ Đạt PV nhóm AI đề xuất mời, Thời gian TB nộp → chấm / mời) — every percentage shows `n = sample_count` and an inline small-sample badge whenever `rate_samples[field].is_small_sample` is true.
    - Score distribution bar chart (5 buckets `0–19` .. `80–100`, Tailwind/SVG bars with count, `%`, `n`).
    - AI Recommendation Effectiveness matrix table (`INVITE_RECOMMENDED`, `CONSIDER`, `LOW_SCORE`, `REVIEW_REQUIRED`, `UNSCORED`) clearly labeling current HR decisions (`Quyết định HR hiện tại`) vs interview results (`Kết quả PV`), each rate accompanied by `n` and small-sample indicator.
    - `interview_outcome_unknown_count` displayed separately with `Chưa xác định kết quả PV`, without adding it to attended/failed/no-show counts or pass-rate samples.
    - Breakdown table with toggle between `Theo tin tuyển dụng` and `Theo phiên bản tiêu chí` (enabled when a job is selected).
    - Clear empty state when `total_applications === 0`, plus loading and error/retry states.

- [ ] **Step 1: Write failing component tests without depending on `ReportsPage.tsx` wiring**
  - `ReportFiltersBar.test.tsx`: render the controlled component with a small test harness; verify quick presets, date validation, department/job/criteria cascading, and reset through its change callbacks. Use filter-option props rather than report API requests.
  - `AiScreeningReportView.test.tsx`: render the view directly with report DTO/state props; verify KPI cards, recommendation and breakdown tables, observation time, empty/loading/error states, and retry/grouping callbacks.
  - Include a test with a 100-application cohort (`summary.is_small_sample: false`) where `invite_recommended_interview_pass_rate` is `"100.00"` with `sample_count: 1`, `is_small_sample: true`, asserting `n = 1` and the small-sample warning render beside that rate.
  - Include a test with zero denominator (`null` rate, `sample_count: 0`, `is_small_sample: false`), asserting `"Chưa có dữ liệu"` renders without `"0%"` or a small-sample warning.
  - Include an unknown-outcome fixture verifying its dedicated label/count and that the displayed attendance and pass-rate samples match the DTO.
- [ ] **Step 2: Run test and observe Red**
  - Run: `cd frontend && pnpm test src/features/reports/ReportFiltersBar.test.tsx src/features/reports/AiScreeningReportView.test.tsx`
  - Expected: FAIL for the missing components or their intended behavior; no missing page-shell wiring is needed to establish Red.
- [ ] **Step 3: Implement `ReportFiltersBar.tsx` and `AiScreeningReportView.tsx`**
  - Keep both components controlled by their props/callbacks so they can be verified independently of Task 8's page shell and API wiring.
- [ ] **Step 4: Re-run component tests and verify Green before Task 8**
  - Run: `cd frontend && pnpm test src/features/reports/ReportFiltersBar.test.tsx src/features/reports/AiScreeningReportView.test.tsx`
  - Expected: PASS for both suites. Task 7 is complete only when these tests pass; Task 8 adds page-level integration coverage on top of this Green baseline.

---

## Task 8: Frontend Funnel View, Probation Mock View, Reports Page Shell, and Sidebar Cleanup

**Files:**
- Create: `frontend/src/features/reports/RecruitmentFunnelReportView.tsx`
- Create: `frontend/src/features/reports/ProbationMockView.tsx`
- Modify: `frontend/src/features/reports/ReportsPage.tsx`
- Modify: `frontend/src/shared/layouts/DashboardLayout.tsx`
- Modify: `frontend/src/shared/layouts/DashboardLayout.test.tsx`
- Modify: `frontend/src/shared/components/ui/MockDataIndicator.test.tsx`
- Test: `frontend/src/features/reports/ReportsPage.test.tsx` (complete test coverage for all 3 tabs + exports)

**Interfaces:**
- Consumes: `ReportFiltersBar`, `AiScreeningReportView`, `queries.ts`, `api.ts`, `format.ts`, `MockDataBanner`, `showToast`.
- Produces:
  - Complete `/app/hr/reports` page with 3 tabs (`Hiệu quả chấm điểm AI` | `Phễu tuyển dụng` | `Hiệu quả thử việc (MOCK)`), real `.xlsx`/`.pdf` download buttons using `exportReport` + anchor download with server filename, error toast/banner with retry on export failure, disabled export on empty data or MOCK tab.
  - `DashboardLayout` sidebar entry `/app/hr/reports` with `isMock` removed.

- [ ] **Step 1: Expand failing tests in `ReportsPage.test.tsx`, `DashboardLayout.test.tsx`, and `MockDataIndicator.test.tsx`**
  - `ReportsPage.test.tsx`:
    - Default tab is **Hiệu quả chấm điểm AI** (real API, no `mock-data-banner`, displays `Dữ liệu tính đến`).
    - Integrate Task 7's components with the query hooks: filter/grouping changes issue requests with the expected parameters and update the displayed report; loading and error/retry states flow through the page shell.
    - Switching to **Phễu tuyển dụng** fetches `/api/v1/reports/funnel`, displays 4 stages with `rate_samples`, explains that `Được mời phỏng vấn` counts applications ever invited (including cancelled invitations), displays all ten drop-off categories (including `returned_to_review`, `rejected_after_invitation`, and `interview_outcome_unknown` labeled `Chưa xác định kết quả PV`), shows deferred Probation stage note, and renders per-job funnel table.
    - Switching to **Hiệu quả thử việc (MOCK)** displays `MockDataBanner` and disables both Excel and PDF export buttons.
    - Export button downloads `.xlsx` / `.pdf` using the server filename returned by `apiBlob`; disabled when `total_applications === 0`; displays error feedback allowing retry on failure.
  - `DashboardLayout.test.tsx`: assert `/app/hr/reports` sidebar link has NO `MOCK` badge.
  - `MockDataIndicator.test.tsx`: update navigation test to check a remaining mocked screen (e.g. `ManagerProbationDashboard` on `/app/manager` with role `DEPT_MANAGER`) and verify `/app/hr/reports` does NOT show `MOCK` in sidebar or `mock-data-banner` on the real AI tab.
- [ ] **Step 2: Run targeted Vitest suite and observe Red**
  - Run: `cd frontend && pnpm test src/features/reports/ReportsPage.test.tsx src/shared/layouts/DashboardLayout.test.tsx src/shared/components/ui/MockDataIndicator.test.tsx`
  - Expected: FAIL.
- [ ] **Step 3: Implement `RecruitmentFunnelReportView.tsx`, `ProbationMockView.tsx`, updated `ReportsPage.tsx`, and remove `isMock: true` in `DashboardLayout.tsx`**
- [ ] **Step 4: Re-run targeted Vitest suite and verify Green**
  - Run: `cd frontend && pnpm test src/features/reports/ src/shared/layouts/DashboardLayout.test.tsx src/shared/components/ui/MockDataIndicator.test.tsx`
  - Expected: PASS.

---

## Task 9: Documentation Updates and Final Verification

**Files:**
- Modify: `README.md`
- Modify: `docs/architecture/overview.md`
- Modify: `docs/TIEN_DO_DU_AN.md`

- [ ] **Step 1: Update documentation to reflect implemented HR reports**
  - Update the status table in `README.md` (`HR reports (/app/hr/reports): Real API for AI screening effectiveness, recruitment funnel, and Excel/PDF export; probation tab remains MOCK`).
  - Update `docs/architecture/overview.md` to add `/api/v1/reports` endpoints, `src/app/modules/reports/`, migration `0013`, CORS `Content-Disposition` exposure, and `features/reports/` real API status.
  - Update `docs/TIEN_DO_DU_AN.md` (`UC1.11`, `UC1.12`, `UC1.13`, `UC1.15` → Hoàn thành Real API; `UC1.14` → Mock UI; note `Content-Disposition` CORS fix).
- [ ] **Step 2: Run full backend verification**
  - `cd backend && uv run ruff check .`
  - `cd backend && uv run ruff format --check .`
  - `cd backend && uv run pytest tests/unit/test_reports_service.py tests/unit/test_reports_exporters.py -q`
  - `cd backend && uv run pytest` (and with `TEST_DATABASE_URL` run `tests/integration/test_reports_api.py` and isolated `tests/integration/test_reports_performance.py` if test DB is available)
- [ ] **Step 3: Run full frontend verification**
  - `cd frontend && pnpm run typecheck`
  - `cd frontend && pnpm test`
  - `cd frontend && pnpm run build`
- [ ] **Step 4: Review diff and whitespace**
  - Run: `git status -s && git diff --check`
  - Verify no unintended files, no PII in tests/fixtures/logs, and all Markdown links resolve.

---

## Final Verification and Handoff

At handoff, report:
- Exact commands executed and their observed pass/fail/skip outputs (including whether
  `TEST_DATABASE_URL` was available for integration tests and NFR02 performance checks,
  plus recorded timings and environment info if run).
- Any remaining limitations (such as deferred Group 4 probation statistics `UC1.14`).
- Remember: do not commit or push until the user explicitly asks to commit.
