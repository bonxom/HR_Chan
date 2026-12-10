# HR Recruitment Reports (AI Screening Effectiveness, Funnel, and Export) Design

## Goal and Context

HR currently has no real reporting API. The `/app/hr/reports` screen
([ReportsPage.tsx](../../../frontend/src/features/reports/ReportsPage.tsx)) displays
hardcoded static numbers behind `MockDataBanner`, and its Excel/PDF buttons only
trigger a fake toast notification.

At the same time, the underlying operational data for recruitment, AI screening, HR
decisions, and interviews is already persisted in PostgreSQL:

- [applications/models.py](../../../backend/src/app/modules/applications/models.py):
  `applications` stores `submitted_at`, `job_id`, `criteria_set_id`, `status`,
  `ai_status`, `ai_total_score`, `ai_result` (validated JSONB snapshot containing
  `recommendation`, `scored_at`, `job_threshold`, `criteria_version_no`, `model`,
  `reason_codes`), `ai_failure_reason`, `decided_at`, `decided_by`, and
  `reject_reason_code`.
- [recruitment/models.py](../../../backend/src/app/modules/recruitment/models.py):
  `job_postings` (`department_id`, `title`, `status`) and immutable versioned
  `criteria_sets` (`version_no`, `auto_invite_threshold`).
- [interviews/models.py](../../../backend/src/app/modules/interviews/models.py) and
  [response_links.py](../../../backend/src/app/core/response_links.py):
  `interviews`, `interview_results` (`result` = `PASS`/`FAIL`, `no_show`), and
  `response_links` (`purpose`, `outcome` = `ACCEPTED`/`DECLINED`/`EXPIRED`).

Two real-system constraints shape the report definitions compared to older source drafts:

1. Automatic interview invitations (`UC2.09`) are not implemented; every terminal AI
   screening enters `PENDING_HR_REVIEW` and HR decides whether to invite or reject
   (`interviews.auto_scheduled` is always `false`). Therefore, AI screening effectiveness
   (`UC1.13`) must evaluate AI recommendation cohorts (`INVITE_RECOMMENDED`, `CONSIDER`,
   `LOW_SCORE`, `REVIEW_REQUIRED`, plus unscored failures) against HR decisions and real
   interview outcomes rather than contrasting automatic vs manual invitations.
2. Temporary CV uploads (`cv_submissions`) have no `job_id` and are purged by the worker
   after 24 hours when unused. Therefore, the recruitment funnel (`UC1.12`) starts at
   OTP-verified applications (`applications.submitted_at`) so all stages share one
   consistent cohort and support department/job filtering accurately. Probation
   onboarding (`UC1.14`) has no backend tables/flows yet and stays explicitly marked as
   mock/deferred.

Actor: authenticated employee accounts with the `HR` role (`HrPrincipal`). Administrators
and non-HR employees are denied (`403`), preserving the Admin business-data boundary.

This document specifies the design for review before planning and implementation.

## Scope

Included:

- New backend module `backend/src/app/modules/reports/` (`router.py`, `schemas.py`,
  `service.py`, `repository.py`, `exporters.py`, plus bundled Vietnamese TTF font assets
  under `assets/`).
- Four HR-only `GET` endpoints under `/api/v1/reports/`:
  - Filter options (`departments`, `jobs`, `criteria_versions`).
  - AI screening effectiveness report (`UC1.13`).
  - Recruitment funnel report (`UC1.12`, through interview outcome).
  - Synchronous Excel (`.xlsx`) and PDF (`.pdf`) report export (`UC1.15`) with audit
    logging (`AuditAction.REPORT_EXPORTED`).
- Additive Alembic migration `0013` adding read-performance indexes on `applications` and
  `interviews`.
- Adding `expose_headers=["Content-Disposition"]` to CORS in
  [main.py](../../../backend/src/app/main.py) so cross-origin downloads can read the
  server-supplied filename.
- Adding `openpyxl` and `reportlab` to `backend/pyproject.toml` and updating
  `backend/uv.lock`.
- Replacing the static mock implementation of `/app/hr/reports` with a three-tab HR
  reporting workspace:
  - Tab 1 (default): **Hiệu quả chấm điểm AI** (real API).
  - Tab 2: **Phễu tuyển dụng** (real API, with probation stages explicitly labeled as
    not yet implemented).
  - Tab 3: **Hiệu quả thử việc (`MOCK`)** (retains `MockDataBanner` and disables export).
- Removing `isMock: true` from the `/app/hr/reports` sidebar navigation item in
  [DashboardLayout.tsx](../../../frontend/src/shared/layouts/DashboardLayout.tsx).

Excluded:

- Real probation statistics (`UC1.14`, depends on Group 4).
- Automatic-invitation cohort metrics (`UC2.09` is not implemented).
- Temporary `cv_submissions` pre-OTP stage in the funnel.
- Candidate-level drilldown or any candidate PII in JSON responses, exports, or audit logs
  (`BR13`).
- Scheduled/emailed reports, background export jobs, or saved custom report presets.
- Changes to Admin AI Usage (`/app/admin/ai-usage`).

## Requirements and Expected Behavior

### Common Filtering and Time Cohort (`UC1.11`)

- All date filters operate in the company timezone `Asia/Ho_Chi_Minh` (`UTC+7`), matching
  `COMPANY_TZ` in `app/core/interview_scheduler.py`.
- Parameters `from_date` and `to_date` are inclusive `YYYY-MM-DD` calendar dates mapped
  to the half-open UTC timestamp interval:
  - `start_utc = datetime(from_date, 00:00:00, tzinfo=UTC+7).astimezone(UTC)`
  - `end_utc = datetime(to_date + 1 day, 00:00:00, tzinfo=UTC+7).astimezone(UTC)`
  - An application belongs to the cohort iff `start_utc <= applications.submitted_at < end_utc`.
- Defaults when omitted:
  - If both `from_date` and `to_date` are omitted: `to_date = today (UTC+7)`,
    `from_date = to_date - 29 days` (30 inclusive calendar days).
  - If only one of `from_date` or `to_date` is provided: reject with `422`
    (`invalid_date_range`).
- Validation:
  - `from_date > to_date` → `422` (`invalid_date_range`).
  - `(to_date - from_date).days + 1 > 366` → `422` (`date_range_too_long`).
  - `department_id` must reference an existing department → otherwise `404`
    (`department_not_found`).
  - `job_id` must reference an existing job posting → otherwise `404` (`job_not_found`).
  - If both `department_id` and `job_id` are provided and `job.department_id != department_id`
    → `422` (`filter_mismatch`).
  - `criteria_set_id` (AI screening report only): requires `job_id`; if `job_id` is
    omitted → `422` (`job_required_for_criteria_set`). Must belong to `job_id` →
    otherwise `404` (`criteria_set_not_found`) if nonexistent or `422`
    (`filter_mismatch`) if belonging to another job.
- Changing filters performs read-only queries and never mutates business records.

### Report Snapshot and Observation Time

- Each report request reads filter labels, cohort applications, AI results, interviews,
  response links, outcomes, and export metadata from one PostgreSQL snapshot. The service
  owns a dedicated `REPEATABLE READ, READ ONLY` transaction, configured before its first
  read; it must not reuse a transaction already started by authentication or change the
  application's default isolation level.
- The first read establishes the snapshot and obtains `statement_timestamp()` as
  `as_of` (a UTC timestamp). All summary, chart, and breakdown queries use that transaction.
  Build the complete immutable report DTO before closing it. No reporting transaction
  remains open during file rendering; export auditing uses a separate short read-write
  transaction.
- The date range selects applications by submission time. Their progress and outcomes
  are observed at `as_of`, including invitations/results after `to_date`; this is not a
  reconstruction of their status at the end of the selected period. Both real report
  responses expose `as_of`; UI and exports display it as `Dữ liệu tính đến` in UTC+7.
- An export makes a new snapshot with the requested filters, then renders all tables
  and charts from that single DTO. Its values may differ from an earlier screen request
  if recruitment data changed; its own `as_of` and export timestamp remain distinct.

### Rate Samples and Small-Sample Warnings

- Keep `is_small_sample = (0 < count < 10)` for the overall application cohort, each AI
  recommendation cohort, and each AI breakdown row. It describes that population only.
- Every DTO object containing percentages also returns `rate_samples`, a map keyed by
  each percentage field in that object. Each value is `RateSampleOut`:
  `{ sample_count: int, is_small_sample: bool }`. `sample_count` is the actual denominator
  before percentage multiplication; `is_small_sample = (0 < sample_count < 10)`.
  This applies to AI summary, score buckets, recommendation cohorts, AI breakdown rows,
  funnel stages, and funnel per-job rows, including derived/aliased summary rates.
- Denominators follow each metric's formula: processed applications for `unscored_rate`
  and `share_pct`; scored applications with a valid total for bucket `percentage`;
  decided applications for HR invite/override rates; the directional decision sample
  for AI/HR agreement; attended applications with PASS/FAIL outcomes for interview pass
  rates; and the relevant stage population for funnel conversions. Summary aliases use
  the denominator of their source recommendation cohort. A breakdown uses its own rows.
- UI and exports show `n = sample_count` beside every percentage and a warning beside
  each metric whose rate sample is small, even when its enclosing cohort has 10 or more
  applications. For example, 100 applications with one PASS and no FAIL show a 100.00%
  interview pass rate with `n = 1` and a small-sample warning.
- A zero denominator gives a `null` percentage, `sample_count = 0`, and
  `is_small_sample = false`; display `Chưa có dữ liệu`, never 0% or a small-sample warning.

### Application-Level Normalization (Preventing Multi-Interview Double Counting)

An application may have multiple rows in `interviews` (for example, if HR cancels an
interview and later re-invites, or if multiple records exist historically). Every report
aggregates **one logical record per application** in the cohort:

- **Current HR screening decision** (AI/HR alignment only; not historical funnel stages):
  - `hr_invited`: `application.status` is in
    `{INTERVIEW_INVITED, INTERVIEW_CONFIRMED, INTERVIEW_DECLINED, AWAITING_INTERVIEW_RESULT, INTERVIEW_PASSED, INTERVIEW_FAILED, AWAITING_ACCOUNT, ON_PROBATION, PROBATION_DECLINED, PROBATION_PASSED, PROBATION_FAILED}`.
  - `hr_rejected`: `application.status == REJECTED`.
  - `hr_pending`: `application.status in {SCORING, PENDING_HR_REVIEW}` (includes an
    application whose prior interview was cancelled by HR and returned to
    `PENDING_HR_REVIEW` without being re-invited yet).
- **Historical invitation milestone (`ever_invited`)**:
  - True when at least one `Interview` row exists for the application, including a
    cancelled interview. As a compatibility fallback when no interview row exists,
    any status in the `hr_invited` status set above also establishes this milestone.
  - Cancellation, return to HR review, rejection after cancellation, and re-invitation
    never erase this milestone. Count an application once, regardless of interview count.
  - Keep this distinct from `hr_invited`: AI/HR alignment describes the current decision,
    while funnel stages describe milestones reached by `as_of`. Label both explicitly.
- **First invitation time**: earliest `interviews.created_at` for that `application_id`
  among applications where `ever_invited` is true, including cancelled interviews.
  Used for `avg_submit_to_invite_hours` in both reports. If a compatibility fallback
  establishes the milestone but no interview timestamp exists, exclude that application
  from the duration average rather than inventing a time.
- **Latest interview and outcome**:
  - Latest `Interview` row ordered by `interviews.id DESC`, joined with its
    `InterviewResult` (if any) and latest `ResponseLink` for that interview
    (`purpose = CONFIRM_INTERVIEW`, `outcome IS NOT NULL`, ordered by
    `response_links.id DESC`).
  - Because `interviews/service.py` records at most one graded `InterviewResult` for an
    application (transitioning it to `INTERVIEW_PASSED` or `INTERVIEW_FAILED`), we resolve
    the application's interview result from the latest `InterviewResult` linked to any of
    its interviews (ordered by `interview_results.entered_at DESC, interview_id DESC`):
    - **Attended & Passed**: `InterviewResult.no_show is False` and `result == PASS` (or
      fallback if no `InterviewResult` row exists: `status in {INTERVIEW_PASSED, AWAITING_ACCOUNT, ON_PROBATION, PROBATION_DECLINED, PROBATION_PASSED, PROBATION_FAILED}`).
    - **Attended & Failed**: `InterviewResult.no_show is False` and `result == FAIL`.
    - **No-show**: `InterviewResult.no_show is True`.
    - **Unknown Interview Outcome**: no `InterviewResult` row exists and
      `status == INTERVIEW_FAILED`. This status can represent either FAIL or NO_SHOW;
      do not infer attendance, failure, or no-show from it alone. Count it once as
      `interview_outcome_unknown_count`, retain the invitation milestone, and exclude it
      from `ATTENDED`, `PASSED`, and all interview pass-rate denominators.
    - **Candidate Declined vs No-Response** (when `status == INTERVIEW_DECLINED` and no
      `InterviewResult`):
      - `candidate_no_response` if latest `CONFIRM_INTERVIEW` `ResponseLink.outcome == EXPIRED`
        (or fallback when no completed link row exists:
        `latest_interview_is_expiry_decline == true`). Compute this boolean in SQL as
        `COALESCE(latest_interview.decline_reason = 'Không phản hồi trong thời hạn', false)`;
        never select the underlying free-text note into report rows or DTOs.
      - Otherwise `candidate_declined`.
    - **Awaiting Interview / Result**: `hr_invited` is true, no `InterviewResult`, and
      `status in {INTERVIEW_INVITED, INTERVIEW_CONFIRMED, AWAITING_INTERVIEW_RESULT}`.

### AI Screening Effectiveness Report (`UC1.13`)

Calculated over the filtered cohort (`total_applications`):

- **Small-sample rule**: `is_small_sample = (0 < count < 10)` on the overall cohort, each
  recommendation cohort, and each breakdown row. When `count == 0`, `is_small_sample` is
  `false` and the UI displays an empty state. Percentage warnings additionally use
  `rate_samples` as defined above; total cohort size never suppresses a rate warning.
- **Rate rounding**: all percentages are `Decimal` in `[0.00, 100.00]` quantized to 2
  decimal places (`ROUND_HALF_UP`), serialized as two-decimal strings (consistent with
  `screening_contracts.py`) or `null` when the denominator is `0`. Durations (in hours)
  and scores (`avg_score`, `median_score`) use 2 decimal places (`null` when empty).
- **AI status counts**:
  - `scored_count`: `ai_status == SCORED` (AI completed scoring with a valid `ai_total_score`).
  - `needs_review_count`: `ai_status == NEEDS_REVIEW` (could not be scored automatically,
    e.g., `llm_not_configured` or `cv_unreadable`; `ai_total_score` is `null`).
  - `failed_count`: `ai_status == FAILED` (provider/validation failure after retries;
    `ai_total_score` is `null`).
  - `pending_count`: `ai_status == PENDING` (awaiting screening worker).
  - `processed_count = total_applications - pending_count`.
  - `unscored_rate = (needs_review_count + failed_count) / processed_count * 100` (if
    `processed_count > 0`, else `null`).
- **Score summary & distribution** (computed over applications where
  `ai_status == SCORED` and `ai_total_score IS NOT NULL`):
  - `scored_with_total_count`, `avg_score`, `median_score`.
  - Five fixed score buckets:
    - `0-19`: `0 <= score < 20`
    - `20-39`: `20 <= score < 40`
    - `40-59`: `40 <= score < 60`
    - `60-79`: `60 <= score < 80`
    - `80-100`: `80 <= score <= 100`
    - Each bucket returns `label`, `min_score`, `max_score`, `count`, `percentage` (of
      `scored_with_total_count`).
- **Recommendation cohorts (`recommendation_cohorts`)**:
  - Always returned in fixed order:
    1. `INVITE_RECOMMENDED` (`ai_status == SCORED` and `ai_result.recommendation == INVITE_RECOMMENDED`)
    2. `CONSIDER` (`ai_status == SCORED` and `ai_result.recommendation == CONSIDER`)
    3. `LOW_SCORE` (`ai_status == SCORED` and `ai_result.recommendation == LOW_SCORE`)
    4. `REVIEW_REQUIRED` (`ai_status == SCORED` and `ai_result.recommendation == REVIEW_REQUIRED`,
       e.g., scored with valid total but a mandatory criterion lacks `min_score`)
    5. `UNSCORED` (processed applications where `ai_status in {FAILED, NEEDS_REVIEW}`, or
       `ai_status == SCORED` without a valid `ai_result.recommendation`)
  - `PENDING` applications are excluded from `recommendation_cohorts` and reported in
    `summary.pending_count`.
  - For each cohort:
    - `recommendation`, `total_count`, `share_pct` (`total_count / processed_count * 100`),
      `is_small_sample` (`0 < total_count < 10`).
    - `hr_invited_count`, `hr_rejected_count`, `hr_pending_count`, `hr_decided_count`
      (`hr_invited_count + hr_rejected_count`), `hr_invite_rate`
      (`hr_invited_count / hr_decided_count * 100`).
    - `interview_attended_count` (`passed + failed`), `interview_passed_count`,
      `interview_failed_count`, `interview_no_show_count`, `interview_outcome_unknown_count`,
      `interview_pass_rate`
      (`interview_passed_count / (interview_passed_count + interview_failed_count) * 100`).
      Unknown outcomes are shown separately as `Chưa xác định kết quả PV`; they do not
      increase attended, failed, or no-show counts.
- **AI ↔ HR Alignment Summary**:
  - `ai_hr_agreement_sample_count`: sum of `hr_decided_count` in `INVITE_RECOMMENDED` and
    `LOW_SCORE` (the two directional AI recommendations; `CONSIDER` and `REVIEW_REQUIRED`
    explicitly delegate judgment to HR).
  - `ai_hr_agreement_count`: `INVITE_RECOMMENDED.hr_invited_count + LOW_SCORE.hr_rejected_count`.
  - `ai_hr_agreement_rate`: `ai_hr_agreement_count / ai_hr_agreement_sample_count * 100`
    (or `null` if denominator is `0`).
  - `low_score_hr_override_rate`: `LOW_SCORE.hr_invite_rate` (share of decided low-score
    applications that HR still invited to interview).
  - `invite_recommended_hr_invite_rate`: `INVITE_RECOMMENDED.hr_invite_rate`.
  - `invite_recommended_interview_pass_rate`: `INVITE_RECOMMENDED.interview_pass_rate`.
- **Turnaround timing**:
  - `avg_submit_to_scored_hours`: average `(ai_result.scored_at - submitted_at)` in hours
    across `ai_status == SCORED` applications with a valid `scored_at >= submitted_at`.
  - `avg_submit_to_invite_hours`: average `(first_interview.created_at - submitted_at)` in
    hours across `ever_invited` applications with
    `first_interview.created_at >= submitted_at`, including applications later cancelled
    or rejected. Re-invitation does not reset the first invitation time.
- **Breakdown (`breakdown`)**:
  - Controlled by `group_by` query param (`job` | `criteria_version`).
  - Default: `criteria_version` when `job_id` is supplied, otherwise `job`. If
    `group_by=criteria_version` is requested without `job_id`, return `422`
    (`job_required_for_criteria_breakdown`).
  - Ordered by `total_applications DESC`, then `job_id ASC` (for `job`) or `version_no DESC`
    (for `criteria_version`).
  - Each row includes: identifier/labels (`job_id`, `job_title`, `department_name`, and
    for `criteria_version`: `criteria_set_id`, `criteria_version_no`, `job_threshold`),
    `total_applications`, `scored_count`, `unscored_rate`, `avg_score`,
    `ai_hr_agreement_rate`, `low_score_hr_override_rate`, `interview_pass_rate`,
    `is_small_sample`.

### Recruitment Funnel Report (`UC1.12`)

Calculated over the same `applications.submitted_at` cohort. Stages count historical
milestones reached by `as_of`; drop-offs describe the current disposition, with explicit
separation of applications that have already reached the invitation milestone:

- **Ordered main stages (`stages`)**:
  1. `SUBMITTED` — all cohort applications (`count = total_applications`).
  2. `INVITED` — applications where `ever_invited` is true.
  3. `ATTENDED` — applications with `attended` outcome (`passed + failed`, excluding
     `no_show`).
  4. `PASSED` — applications with `passed` outcome.
  - Each stage returns `key`, `count`, `conversion_from_previous_pct` (`100.00` for
    `SUBMITTED` when `total_applications > 0`, else `stage.count / prev.count * 100` or
    `null` if `prev.count == 0`), and `conversion_from_submitted_pct`
    (`stage.count / submitted.count * 100` or `null`), plus `rate_samples` for both
    percentages. For `SUBMITTED`, both denominators are `total_applications`.
- **Drop-off & in-progress breakdown (`dropoffs`)**:
  - `pending_review_count`: `SCORING` + `PENDING_HR_REVIEW` with `ever_invited == false`.
  - `rejected_at_screening_count`: `REJECTED` with `ever_invited == false`.
  - `returned_to_review_count`: `SCORING` + `PENDING_HR_REVIEW` with `ever_invited == true`
    (including HR cancellation followed by a screening retry).
  - `rejected_after_invitation_count`: `REJECTED` with `ever_invited == true`.
  - `awaiting_interview_or_result_count`: `INTERVIEW_INVITED` + `INTERVIEW_CONFIRMED` +
    `AWAITING_INTERVIEW_RESULT` (without `InterviewResult`).
  - `candidate_declined_count`: declined by candidate.
  - `candidate_no_response_count`: response link expired without reply.
  - `interview_no_show_count`: `InterviewResult.no_show is True`.
  - `interview_failed_count`: `InterviewResult.result == FAIL` (`no_show is False`).
  - `interview_outcome_unknown_count`: `INTERVIEW_FAILED` without an `InterviewResult`,
    as defined above; display `Chưa xác định kết quả PV` separately from FAIL and no-show.
  - These ten categories are mutually exclusive. Their sum plus `passed_count` equals
    `total_applications`; classify an application once using its resolved outcome or
    current disposition. A known result takes precedence over state-based fallbacks.
  - A cancellation followed by review or rejection belongs to the corresponding
    post-invitation category, never to candidate decline, no-response, or rejection at
    screening. Re-invitation moves its current disposition to awaiting interview/result
    while leaving `INVITED` at one and retaining the original invitation timestamp.
- **Additional funnel fields**:
  - `avg_submit_to_invite_hours`: same definition as above.
  - `is_small_sample`: `0 < total_applications < 10`.
  - `probation_stage_available`: `false` (explicit indicator for deferred Group 4 stages).
  - `by_job`: per-job breakdown rows (`job_id`, `job_title`, `department_name`,
    `submitted_count`, `invited_count`, `attended_count`, `passed_count`,
    `invite_rate`, `interview_pass_rate`, `overall_pass_rate`, `rate_samples`).
    `invite_rate = invited_count / submitted_count * 100`,
    `interview_pass_rate = passed_count / attended_count * 100`, and
    `overall_pass_rate = passed_count / submitted_count * 100`, with `null` for a zero
    denominator. Per-job milestone definitions are identical to the overall stages.

### Report Export (`UC1.15`) and Audit Logging

- Endpoint `GET /api/v1/reports/{report_type}/export` accepts:
  - `report_type`: `ai-screening` | `funnel`
  - `format`: `xlsx` | `pdf`
  - All filter parameters valid for that `report_type`.
- Empty cohort handling: when `total_applications == 0`, return `409` (`report_empty`)
  and do not emit a file or write a success audit event.
- Metadata included in both `.xlsx` and `.pdf`:
  - Report title in Vietnamese (e.g., *Báo cáo hiệu quả chấm điểm AI* / *Báo cáo phễu tuyển dụng*).
  - Date range (`DD/MM/YYYY – DD/MM/YYYY`, `UTC+7`), active filter labels (*Phòng ban*,
    *Tin tuyển dụng*, *Phiên bản tiêu chí* — `"Tất cả"` when unfiltered).
  - Exporter display name (`Account.full_name` loaded by `principal.account_id`) and export
    timestamp formatted in `UTC+7`.
  - Data observation timestamp `as_of` formatted in `UTC+7` and labeled separately from
    the export timestamp.
  - Cohort warning when `is_small_sample` is true, plus actual sample sizes and per-rate
    warnings from `rate_samples`, including small samples within a large cohort.
  - Aggregate tables only — **zero candidate PII**.
- Excel (`.xlsx`) via `openpyxl`:
  - `ai-screening`: Sheet 1 *"Tổng quan & Phân bố điểm"*, Sheet 2 *"Hiệu quả theo khuyến nghị AI"*,
    Sheet 3 *"Phân rã chi tiết"*.
  - `funnel`: Sheet 1 *"Phễu tuyển dụng"*, Sheet 2 *"Phân rã theo tin tuyển dụng"*.
  - All textual values, including job titles, department names, filter labels, and exporter
    display names, must be written as literal string cells. Never let `openpyxl` infer a
    formula from user-controlled text, including strings beginning with `=`, `+`, `-`,
    `@`, or spaces/tabs/CR/LF followed by these prefixes. Preserve their
    visible text; keep actual numeric aggregates as numeric cells.
  - Reopen generated workbooks with `data_only=False` and verify that user-controlled
    text cells retain their original text, are not formula cells (`data_type != "f"`),
    and introduce no external-link relationships. No report metric requires formulas.
- PDF (`.pdf`) via `reportlab`:
  - Uses a bundled Unicode TTF font (open-license Liberation Sans Regular & Bold copied
    into `backend/src/app/modules/reports/assets/`) registered with `TTFont` so Vietnamese
    diacritics render reliably on `python:3.12-slim`, Linux, and Windows without OS font
    dependencies.
  - Includes vector charts built with `reportlab.graphics.charts.barcharts`:
    - `ai-screening`: Score Distribution vertical bar chart + Recommendation Cohort
      comparison bar chart (HR invite rate vs Interview pass rate).
    - `funnel`: Horizontal funnel bar chart across the 4 implemented stages.
  - Includes clean formatted summary and breakdown tables below the charts.
- Response headers:
  - `.xlsx`: `Content-Type: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`
  - `.pdf`: `Content-Type: application/pdf`
  - `Content-Disposition` includes both an ASCII fallback and UTF-8 extended filename:
    `attachment; filename="bao-cao-{report_type}-{from_date}-den-{to_date}.{ext}"; filename*=UTF-8''bao-cao-{report_type}-{from_date}-den-{to_date}.{ext}`.
    This matches the existing `apiBlob` parser, which reads `filename*`. A future
    non-ASCII filename must percent-encode the extended value; the current ASCII value
    needs no additional encoding. Expose `Content-Disposition` through CORS as scoped above.
  - `Cache-Control: private, no-store`
- File generation runs inside `asyncio.to_thread(...)` so CPU-bound workbook/PDF creation
  does not block the FastAPI event loop.
- Audit logging:
  - Add `AuditAction.REPORT_EXPORTED = "report.exported"` to
    [audit/schemas.py](../../../backend/src/app/modules/audit/schemas.py).
  - Add `"report_type"`, `"export_format"`, `"from_date"`, `"to_date"`, `"department_id"`,
    `"job_id"`, `"criteria_set_id"` to `METADATA_ALLOWLIST` in `audit/schemas.py` (all
    non-PII operational metadata; note we use `"export_format"` rather than `"format"` for
    clarity and avoid any fragment in `SENSITIVE_KEY_FRAGMENTS`).
  - Record `AuditEventInput(action=AuditAction.REPORT_EXPORTED, outcome=AuditOutcome.SUCCESS, actor_id=principal.account_id, target_type="report", target_id=report_type, metadata={...})`
    and commit **after** export bytes are successfully built (so a generation failure does
    not log a false export and leaves the user free to retry).

### Frontend UI (`/app/hr/reports`)

- Structure `frontend/src/features/reports/`:
  - `types.ts`, `api.ts`, `queries.ts`, `format.ts`
  - `ReportFiltersBar.tsx` (quick range presets: 7/30/90/365 days; date inputs; department
    select; cascading job select filtered by department; cascading criteria version select
    on the AI tab when a job is chosen; client-side validation for reversed/too-long ranges).
  - `AiScreeningReportView.tsx` (KPI cards, small-sample amber banner when `is_small_sample`,
    score distribution horizontal/vertical bar chart in Tailwind/SVG, AI recommendation
    effectiveness matrix table with HR invite % and Interview PASS %, breakdown toggle
    between Job and Criteria Version when a job is selected, empty state, explicit labels
    for current HR decisions, and `n`/small-sample indicators from `rate_samples`).
  - `RecruitmentFunnelReportView.tsx` (KPI cards including avg submit-to-invite hours,
    small-sample banner, 4-stage visual funnel bars with stage-to-stage and cumulative
    conversion rates with `n`/small-sample indicators, drop-off breakdown cards for
    screening rejection / return to review / rejection after invitation / candidate
    decline / no-response / no-show / interview fail / unknown interview outcome,
    explicit deferred note for Probation
    stages, per-job funnel table, empty state). Explain that invitation counts represent
    applications ever invited, including cancelled invitations.
  - `ProbationMockView.tsx` (retains the existing UC1.14 mock metrics inside an explicit
    `MockDataBanner` warning).
  - `ReportsPage.tsx` (tab navigation, shared filter state, real `Xuất Excel (.xlsx)` and
    `Xuất PDF` buttons via `apiBlob`, loading/error/retry states, export disabled on empty
    data or on the MOCK tab). Display `Dữ liệu tính đến` from the active report's `as_of`.
- Update [DashboardLayout.tsx](../../../frontend/src/shared/layouts/DashboardLayout.tsx) to
  remove `isMock: true` from `/app/hr/reports`.
- Update [MockDataIndicator.test.tsx](../../../frontend/src/shared/components/ui/MockDataIndicator.test.tsx)
  so it tests a remaining mock screen (e.g. `/app/manager`) or the MOCK probation tab,
  matching the updated page behavior.

## Design and Alternatives

Chosen architecture: **Dedicated `reports` module with direct PostgreSQL aggregation**
(`router -> service -> repository` + pure `exporters.py` consuming the same service DTO).

- **Layer responsibilities** (following
  [backend conventions](../../engineering/conventions/backend.md) and
  [frontend conventions](../../engineering/conventions/frontend.md)):
  - `router.py`: HTTP parsing, `HrPrincipal` auth, `StreamingResponse` / `Response`
    headers for binary exports, delegating everything to `ReportService`.
  - `service.py`: Filter validation, timezone window conversion, cohort aggregation rules,
    report snapshot transaction ownership, exact `Decimal` calculations and rate samples,
    exporter account lookup within that snapshot, `asyncio.to_thread` invocation of
    exporters after closing the snapshot, and a separate audit transaction commit on export.
  - `repository.py`: Read-only SQLAlchemy queries returning lightweight typed row tuples
    (never selecting candidate name/email/phone/CV columns, free-text decline notes, or
    full `ai_result` JSONB;
    extract only `ai_result->>'recommendation'` and `ai_result->>'scored_at'` in SQL so
    `evidence_quote` CV excerpts are never loaded and 10,000-row queries stay fast) and
    filter option lookups. Derive `latest_interview_is_expiry_decline` as a boolean SQL
    expression without loading `decline_reason`; normalize one row per application before
    aggregation to prevent join multiplication.
  - `exporters.py`: Pure, stateless functions `render_ai_screening_xlsx`,
    `render_funnel_xlsx`, `render_ai_screening_pdf`, `render_funnel_pdf` accepting validated
    report DTOs and export metadata, returning `bytes`.
- **Alternatives considered and rejected**:
  1. *Worker-maintained daily snapshot tables / materialized views*: rejected as YAGNI.
     Because applications submitted in month N can be interviewed and graded in month N+1,
     incremental snapshots require retroactive recomputation and introduce staleness.
     Direct indexed PostgreSQL queries are the initial approach; compliance with NFR02
     must be demonstrated by the workload and timing checks below, not assumed from indexes.
  2. *Embedding endpoints inside `modules/applications` and `modules/interviews`*: rejected
     because `applications` already has 15 files, and shared filter validation, export
     rendering, and audit logging belong in one cohesive module ready for future `UC1.14`.
  3. *Browser `window.print()` for PDF*: rejected because `UC1.15` requires downloadable
     Excel/PDF files with server-side export audit logging and deterministic formatting.

## API Contract and Errors

All endpoints require `Authorization: Bearer <access_token>` for an active `EMPLOYEE`
account with role `HR` (`HrPrincipal`).

Shared response schemas:

- `RateSampleOut`: `{ sample_count: int (ge=0), is_small_sample: bool }`, with the boolean
  derived from the count rather than independently supplied.
- `rate_samples: dict[str, RateSampleOut]`: required on every object containing a
  percentage, keyed by the exact percentage field names. Each entry's count must match
  the denominator used for that field. Durations, counts, and score values are not rates.
- `as_of: datetime`: required at the top level of both real report responses, serialized
  as an ISO 8601 UTC timestamp. It identifies the request's observation snapshot and is
  not a query parameter for historical reconstruction.

### `GET /api/v1/reports/filters`

Query params: none.

Response `200` (`ReportFiltersOut`):
```json
{
  "default_from_date": "2026-11-11",
  "default_to_date": "2026-12-10",
  "departments": [
    { "id": 1, "name": "Engineering" }
  ],
  "jobs": [
    {
      "id": 10,
      "title": "Backend Engineer",
      "department_id": 1,
      "department_name": "Engineering",
      "status": "OPEN",
      "criteria_versions": [
        { "id": 21, "version_no": 2, "job_threshold": "75.00" },
        { "id": 18, "version_no": 1, "job_threshold": "70.00" }
      ]
    }
  ]
}
```

### `GET /api/v1/reports/ai-screening`

Query params:
- `from_date: date | None`
- `to_date: date | None`
- `department_id: int | None` (gt=0)
- `job_id: int | None` (gt=0)
- `criteria_set_id: int | None` (gt=0)
- `group_by: Literal["job", "criteria_version"] | None`

Response `200` (`AiScreeningReportOut`):
- `as_of: datetime`
- `filters`: `{ from_date, to_date, department_id, department_name, job_id, job_title, criteria_set_id, criteria_version_no, group_by }`
- `summary`:
  - `total_applications: int`
  - `processed_count: int`
  - `scored_count: int`
  - `needs_review_count: int`
  - `failed_count: int`
  - `pending_count: int`
  - `unscored_rate: DecimalStr | None`
  - `scored_with_total_count: int`
  - `avg_score: DecimalStr | None`
  - `median_score: DecimalStr | None`
  - `ai_hr_agreement_count: int`
  - `ai_hr_agreement_sample_count: int`
  - `ai_hr_agreement_rate: DecimalStr | None`
  - `invite_recommended_hr_invite_rate: DecimalStr | None`
  - `low_score_hr_override_rate: DecimalStr | None`
  - `invite_recommended_interview_pass_rate: DecimalStr | None`
  - `avg_submit_to_scored_hours: DecimalStr | None`
  - `avg_submit_to_invite_hours: DecimalStr | None`
  - `is_small_sample: bool`
  - `rate_samples: dict[str, RateSampleOut]` for all summary percentages
- `score_distribution: list[ScoreBucketOut]` (`label`, `min_score`, `max_score`, `count`,
  `percentage`, `rate_samples`)
- `recommendation_cohorts: list[RecommendationCohortOut]` (`recommendation`, `total_count`,
  `share_pct`, `is_small_sample`, `hr_invited_count`, `hr_rejected_count`,
  `hr_pending_count`, `hr_decided_count`, `hr_invite_rate`, `interview_attended_count`,
  `interview_passed_count`, `interview_failed_count`, `interview_no_show_count`,
  `interview_outcome_unknown_count`,
  `interview_pass_rate`, `rate_samples`)
- `breakdown: list[AiScreeningBreakdownRowOut]` (`job_id`, `job_title`, `department_name`,
  `criteria_set_id`, `criteria_version_no`, `job_threshold`, `total_applications`,
  `scored_count`, `unscored_rate`, `avg_score`, `ai_hr_agreement_rate`,
  `low_score_hr_override_rate`, `interview_pass_rate`, `is_small_sample`, `rate_samples`)

### `GET /api/v1/reports/funnel`

Query params:
- `from_date: date | None`
- `to_date: date | None`
- `department_id: int | None` (gt=0)
- `job_id: int | None` (gt=0)

Response `200` (`FunnelReportOut`):
- `as_of: datetime`
- `filters`: `{ from_date, to_date, department_id, department_name, job_id, job_title }`
- `summary`:
  - `total_applications: int`
  - `invited_count: int`
  - `attended_count: int`
  - `passed_count: int`
  - `avg_submit_to_invite_hours: DecimalStr | None`
  - `is_small_sample: bool`
  - `probation_stage_available: bool` (always `false`)
- `stages: list[FunnelStageOut]` (`key`, `count`, `conversion_from_previous_pct`,
  `conversion_from_submitted_pct`, `rate_samples`)
- `dropoffs: FunnelDropoffsOut` (`pending_review_count`, `rejected_at_screening_count`,
  `returned_to_review_count`, `rejected_after_invitation_count`,
  `awaiting_interview_or_result_count`, `candidate_declined_count`,
  `candidate_no_response_count`, `interview_no_show_count`, `interview_failed_count`,
  `interview_outcome_unknown_count`)
- `by_job: list[FunnelJobBreakdownRowOut]` (`job_id`, `job_title`, `department_name`,
  `submitted_count`, `invited_count`, `attended_count`, `passed_count`, `invite_rate`,
  `interview_pass_rate`, `overall_pass_rate`, `rate_samples`)

### `GET /api/v1/reports/{report_type}/export`

Path param: `report_type: Literal["ai-screening", "funnel"]`
Query params: `format: Literal["xlsx", "pdf"]` + the filter query params of the chosen
`report_type`. Passing `criteria_set_id` or `group_by` when `report_type == "funnel"`
returns `422` (`invalid_filter_for_report`).

Response `200`: binary file with `Content-Type`, `Content-Disposition`, and
`Cache-Control: private, no-store`.

### Error Table

| HTTP Status | `error.code` | Condition |
| --- | --- | --- |
| `401` | `invalid_session` | Missing, expired, or revoked access token |
| `403` | `forbidden` | Authenticated user without `HR` role (including `ADMIN`) |
| `404` | `department_not_found` | `department_id` does not exist |
| `404` | `job_not_found` | `job_id` does not exist |
| `404` | `criteria_set_not_found` | `criteria_set_id` does not exist |
| `409` | `report_empty` | Export requested when filtered cohort has `0` applications |
| `422` | `invalid_date_range` | `from_date > to_date`, or only one date bound provided |
| `422` | `date_range_too_long` | Inclusive date range exceeds 366 days |
| `422` | `filter_mismatch` | `job_id` does not belong to `department_id`, or `criteria_set_id` does not belong to `job_id` |
| `422` | `job_required_for_criteria_set` | `criteria_set_id` supplied without `job_id` |
| `422` | `job_required_for_criteria_breakdown` | `group_by=criteria_version` without `job_id` |
| `422` | `invalid_filter_for_report` | `criteria_set_id` or `group_by` passed to `funnel` export |
| `422` | FastAPI validation error | Malformed date string, non-positive ID, invalid `report_type`/`format`/`group_by` |
| `500` | `internal_error` | Unexpected export/database failure (generic message, no audit event written) |

## Storage and Migration

No new business tables or columns are required; all data is read from existing tables.

Additive Alembic migration `backend/alembic/versions/0013_report_indexes.py`
(`revision = "0013"`, `down_revision = "0012"`):

- `CREATE INDEX ix_applications_submitted_job ON applications (submitted_at, job_id)` —
  supports date-cohort filtering with optional job/department joins.
- `CREATE INDEX ix_interviews_application_id_id ON interviews (application_id, id)` —
  supports resolving first/latest interview per cohort application without full table scan.
- `CREATE INDEX ix_response_links_interview_outcome ON response_links (interview_id, id) WHERE purpose = 'CONFIRM_INTERVIEW' AND outcome IS NOT NULL` —
  supports resolving candidate decline vs expiry per interview without full table scan.
- `downgrade()` drops all three indexes cleanly.
- Existing rows are untouched; read endpoints never write to the database; only successful
  exports insert one append-only `audit_events` row in a short transaction, after the
  read-only snapshot transaction has closed and file generation has succeeded.

## Acceptance Criteria and Verification

Observable acceptance criteria:

1. **Authorization & Privacy**: Only `HR` receives `200` on all 4 `/api/v1/reports/*`
   endpoints; `ADMIN`, `INTERVIEWER`, `DEPT_MANAGER`, `PROBATION` receive `403`; anonymous
   requests receive `401`. No JSON payload, `.xlsx` cell, `.pdf` text, or `audit_events`
   metadata contains candidate name, email, phone, or CV text.
   Report SQL projections also exclude free-text candidate decline notes. Seed a synthetic
   decline note with distinctive contact details and verify only the derived expiry
   boolean enters normalized rows; none of the note reaches reports, exports, or logs.
2. **Filter Validation**: Default range covers the last 30 days in `UTC+7`; reversed
   ranges, partial ranges, ranges > 366 days, and mismatched department/job/criteria-set
   filters return `422` with documented error codes; nonexistent IDs return `404`.
3. **AI Screening Accuracy (`UC1.13`)**:
   - Correctly classifies `SCORED`, `NEEDS_REVIEW`, `FAILED`, `PENDING` and computes
     `unscored_rate`, `avg_score`, `median_score`, 5-bucket `score_distribution`,
     `recommendation_cohorts`, `ai_hr_agreement_rate`, `low_score_hr_override_rate`,
     `interview_pass_rate`, turnaround hours, and `job` / `criteria_version` breakdowns.
   - Multi-interview applications (cancelled then re-invited, or cancelled back to
     `PENDING_HR_REVIEW`) are counted once. Current HR decision metrics follow the current
     state; invitation turnaround uses the historical first invitation independently.
   - Population flags follow cohort size, while every percentage's `rate_samples` uses its
     actual denominator. Test a 100-application cohort with one PASS and no FAIL: the pass
     rate is `"100.00"`, its sample count is 1, and its rate warning is true even though
     the cohort flag is false. Also test agreement/HR-invite rates with fewer than ten
     decisions inside a large cohort, and zero denominators producing `null`, `n = 0`,
     and no small-sample warning.
4. **Recruitment Funnel Accuracy (`UC1.12`)**:
   - Nested stage counts (`SUBMITTED >= INVITED >= ATTENDED >= PASSED`), conversion rates
     in `[0.00, 100.00]`, exact drop-off separation (`rejected_at_screening`,
     `returned_to_review`, `rejected_after_invitation`, `candidate_declined`,
     `candidate_no_response`, `interview_no_show`, `interview_failed`,
     `interview_outcome_unknown`),
     `avg_submit_to_invite_hours`, `by_job` breakdown with rate sample sizes, and
     `probation_stage_available = false`.
   - For one application, verify the sequence invite -> HR cancellation -> HR rejection:
     `INVITED` stays 1 throughout; the current disposition moves from awaiting interview
     to `returned_to_review_count = 1`, then to `rejected_after_invitation_count = 1`;
     `rejected_at_screening_count` stays 0. Its first invitation time remains in the average.
     In a separate invite -> cancel -> re-invite sequence, stage count stays 1 and timing
     uses the first interview. Never-invited rejection counts only at screening.
   - An `INTERVIEW_FAILED` application without a result row has `invited_count = 1`,
     `interview_outcome_unknown_count = 1`, `attended_count = 0`, `passed_count = 0`,
     `interview_failed_count = 0`, and `interview_no_show_count = 0`. Its recommendation
     cohort also reports one unknown outcome and does not use it in the interview pass-rate
     denominator. Test this alongside recorded FAIL and recorded NO_SHOW cases; all ten
     drop-off categories plus passed applications must partition the submitted cohort.
   - UI and both export formats show the unknown-outcome count with the dedicated label;
     neither presents it as attended, failed, or absent.
5. **Exports & Audit (`UC1.15`)**:
   - Exporting `ai-screening` and `funnel` in both `xlsx` and `pdf` returns valid binary
     files readable by `openpyxl` / `pypdf` with Vietnamese text, report metadata
     (title, date range, filters, exporter name, timestamp), aggregate tables, PDF charts,
     `as_of`, sample sizes and warnings, and matching numbers within the export's DTO.
   - Text values such as `=1+1`, `+SUM(1,1)`, `-1+1`, `@SUM(1,1)`, and spaces/tabs/CR/LF
     followed by `=` remain literal strings when the workbook is reopened with
     `data_only=False`. Check cell types and absence of external-link relationships;
     numeric aggregate cells remain numeric.
   - `apiBlob` extracts the exact server-supplied filename for both formats. Verify the
     extended `filename*` header and its visibility to an allowed cross-origin frontend.
   - Exporting an empty cohort returns `409 report_empty` and writes no audit event.
   - Successful export writes `audit_events` with `action = "report.exported"` and safe
     metadata only.
6. **Frontend UX**:
   - `/app/hr/reports` opens on the real AI Screening tab, switches cleanly between AI
     Screening, Funnel, and Probation (`MOCK`), updates data on filter changes, displays
     population and per-rate small-sample warnings, `n` values, observation time, and empty
     states, downloads real `.xlsx`/`.pdf` files with the server-provided filename (showing
     errors with retry on failure), and disables export on empty data or on the `MOCK` tab.
   - Sidebar menu item no longer shows the `MOCK` badge.
7. **Snapshot Consistency**:
   - Use independent committed database sessions to interleave a scoring completion,
     submission, or interview result between report queries. The in-flight report stays
     on its original snapshot; a subsequent request sees the change. Summary counts equal
     the sums of their corresponding breakdown counts, score bucket counts sum to
     `scored_with_total_count`, recommendation counts sum to `processed_count`, and funnel
     stages remain nested. Test an export through the same snapshot path.
   - Report snapshot transactions close before exporters run. Export success audit commits
     in a separate read-write transaction; rendering failure writes no success event.
8. **Performance (`NFR01–NFR02`)**:
   - On a dedicated migrated PostgreSQL test database, use a deterministic synthetic
     workload of 10,000 applications spanning a 366-day submission window, multiple
     departments/jobs/criteria versions, all AI statuses, pending and completed interview
     outcomes, and cancelled/re-invited histories with up to three interviews per relevant
     application and their response links. Fixture generation is outside measured time.
   - Measure both report endpoints without a job filter and with a job filter; additionally
     measure the AI report with a criteria-set filter. Also measure all four report/format
     export combinations for the full window. Each request
     must complete in < 5 seconds for JSON reports and < 10 seconds for exports, including
     authorization, validation, SQL, serialization/rendering, full response body, and export
     audit commit. Login, fixture setup, and browser save-to-disk are outside the measurement.
   - Run one warm-up and three measured requests per case, recording every duration and
     the maximum. All measured requests must meet the limits. Record machine resources,
     PostgreSQL/Python versions, application configuration, and workload counts with the
     results. Run these checks in isolation from concurrent test suites; report missing
     infrastructure as an unverified NFR, never as a passing performance check.

Verification commands (per [testing conventions](../../engineering/conventions/testing.md)):

- Backend:
  - `cd backend && uv run ruff check .`
  - `cd backend && uv run ruff format --check .`
  - `cd backend && uv run pytest tests/unit/test_reports_service.py tests/unit/test_reports_exporters.py -q`
  - `cd backend && TEST_DATABASE_URL=... uv run pytest tests/integration/test_reports_api.py -q` (and full `uv run pytest`)
  - `cd backend && TEST_DATABASE_URL=... uv run pytest tests/integration/test_reports_performance.py -q`
    (dedicated synthetic workload and timing prerequisites above; inspect recorded timings)
- Frontend:
  - `cd frontend && pnpm run typecheck`
  - `cd frontend && pnpm test`
  - `cd frontend && pnpm run build`
