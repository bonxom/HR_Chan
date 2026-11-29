# CV Parsing and HR Screening Recommendations Implementation Plan

## Goal and References

Implement the [screening spec](../specs/2026-11-25-cv-screening-design.md) so that
submitted applications receive explainable AI scores and enter HR review, with
saved results available in the two existing HR screens.

Use [backend](../../engineering/conventions/backend.md),
[frontend](../../engineering/conventions/frontend.md),
[database](../../engineering/conventions/database.md), and
[testing](../../engineering/conventions/testing.md) conventions.
The user requested this plan together with the spec, then approved implementation
of both documents and their defaults on the current branch.

## Constraints and Dependencies

- Use Python 3.12+, existing FastAPI/Pydantic/SQLAlchemy/HTTPX, and React/TypeScript/
  TanStack Query/Tailwind. Dependencies already support the selected design.
- Backend environment names are exactly `BASE_URL`, `API_KEY`, `MODEL`.
- Every terminal screening enters `PENDING_HR_REVIEW`.
- Read the application's saved criteria version. HR owns decisions and scheduling.
- Implement `Criterion.threshold` on this branch during Task 4. Include its nullable
  Numeric(5,2) column, range check, API/ORM mapping and criteria editor. Existing
  rows retain null and future threshold changes create new immutable versions.
- Use the approved badge distance of 10 points, ROUND_HALF_UP precision,
  missing-threshold fallback, and retry/time/size limits.
- A separate implementation pass applies migrations only to a verified dedicated
  test database. Preserve unrelated user changes and existing migration history.
- Delivery for real HR records is read-only review with explicitly disabled decision
  controls. Existing demonstration callers retain their mode.
- Commit, push, deployment and destructive data operations require user authorization.

The dependency sequence is tasks 1–3 for typed parsing and provider transport,
task 4 for criterion threshold configuration and persistence, task 5 for durable processing, task 6 for scheduler
integration, task 7 for HR reads, and tasks 8–9 for UI integration and final checks.
Pure contracts and adapter work precede the Task 4 migration.

## File Responsibilities

| Path | Action and responsibility |
| --- | --- |
| `backend/src/app/modules/applications/screening_contracts.py` | Create typed parsed profile, assessments, result snapshots and recommendation/reason enums |
| `backend/src/app/modules/applications/screening_rules.py` | Create evidence checks, numeric validation, aggregation and recommendation selection |
| `backend/src/app/modules/candidates/documents.py` | Share safe reading between upload inspection and explicit text extraction |
| `backend/src/app/integrations/llm/screening.py` | Create structured LLM Protocol and typed provider failures |
| `backend/src/app/integrations/llm/openai_compatible.py` | Create HTTPX transport, prompts and response parsing |
| `backend/src/app/core/config.py`, `backend/.env.example` | Add backend LLM settings and worker polling settings |
| `backend/src/app/integrations/factories.py` | Build configured screening adapter without network calls |
| `backend/src/app/modules/applications/models.py` | Add result and claim columns |
| `backend/alembic/versions/20261125_application_screening.py` | Add criterion threshold and screening columns after current reviewed head |
| `backend/src/app/modules/recruitment/models.py` | Add nullable Decimal threshold to Criterion |
| `backend/src/app/modules/recruitment/schemas.py` | Accept and return nullable threshold using the existing Decimal bounds |
| `backend/src/app/modules/recruitment/service.py` | Copy threshold into each newly saved criteria version |
| `backend/src/app/modules/recruitment/router.py` | Map saved criterion thresholds into API responses |
| `frontend/src/features/jobs/types.ts`, `frontend/src/features/jobs/api.ts` | Carry nullable threshold through request/response mapping |
| `frontend/src/features/jobs/CriteriaEditor.tsx`, `frontend/src/features/jobs/validation.ts` | Configure and validate per-criterion thresholds in the existing editor |
| `backend/src/app/modules/applications/screening_repository.py` | Create queue, guarded completion, profile-cache and snapshot-input queries |
| `backend/src/app/modules/applications/screening_service.py` | Create one-application processing and attempt persistence orchestration |
| `backend/src/app/modules/applications/worker.py` | Create bounded due-batch processing |
| `backend/src/app/worker.py` | Schedule and drain screening alongside existing jobs |
| `backend/src/app/modules/applications/review_schemas.py` | Create HR list/detail DTOs and query enums |
| `backend/src/app/modules/applications/review_repository.py` | Create HR list/count/detail SQL |
| `backend/src/app/modules/applications/review_service.py` | Create consistent HR read transactions and DTO mapping |
| `backend/src/app/modules/applications/router.py` | Add protected HR GET routes beside existing public POST routes |
| `frontend/src/features/applications/types.ts` | Create API JSON and UI view types |
| `frontend/src/features/applications/api.ts` | Create protected read calls and snake_case/Decimal mapping |
| `frontend/src/features/applications/RecommendationBadge.tsx` | Create shared recommendation rendering for both screens |
| `frontend/src/features/applications/ScreeningSummary.tsx` | Share score, threshold and safe reason rendering |
| `frontend/src/features/applications/QueryFeedback.tsx` | Share loading and error/retry states |
| `frontend/src/features/applications/queries.ts` | Own protected polling query hooks and cache keys |
| `frontend/src/features/applications/testFixtures.tsx` | Keep synthetic API data and auth/query harnesses in tests |
| `frontend/src/features/applications/ApplicationPipeline.tsx` | Replace pipeline data source with paginated real queries |
| `frontend/src/features/applications/ApplicationReviewModal.tsx` | Dispatch explicit real/demo modes and render real saved detail |
| `frontend/src/features/applications/DemoApplicationReviewModal.tsx` | Preserve existing simulated review for demonstration callers |
| `frontend/src/features/interviews/InterviewerDashboard.tsx` | Select the explicit demonstration review mode at its existing modal call |
| `frontend/src/shared/layouts/DashboardLayout.tsx` | Mark the API-backed applications navigation entry as real |
| `frontend/src/shared/components/ui/MockDataIndicator.test.tsx` | Protect the real applications navigation marker |
| `backend/tests/integration/test_api.py`, `backend/tests/integration/test_applications_schema.py` | Update exact API/schema compatibility expectations for the additive feature |

Public submission/OTP contracts, candidate identity rules, storage encryption and
existing `LLMClient.rewrite_query` are compatibility requirements for every task.

## Task 1 — Typed Results and Deterministic Scoring Rules

Create `screening_contracts.py`, `screening_rules.py`, and
`backend/tests/unit/test_screening_rules.py`.

The contracts define `ParsedCv`, `CriterionAssessment`, `CriterionSnapshot`,
`ScoringContext`, `CriterionResult`, `AiResult`, `Recommendation`, and `ReasonCode`.
`ScoringContext` contains job ID/title/description/requirements, criteria set ID,
version number, aggregate threshold and criterion snapshots. Use the spec's exact
field shapes, limits, null semantics and version markers.

Expose these rule interfaces.

```python
def canonical_cv_text(text: str) -> str: ...

def build_ai_result(
    context: ScoringContext,
    assessments: list[CriterionAssessment],
    cv_text: str,
    *,
    model: str,
    scored_at: datetime,
) -> tuple[Decimal, AiResult]: ...
```

The ellipses in these signatures document interfaces. Implementation steps below
define the required behavior and regression cases.

- [x] Write parameterized behavior tests covering threshold equality, exact
  `T-10`, just below that boundary, a high total with failed mandatory criteria,
  low total with failed mandatory criteria, no mandatory criteria, null mandatory
  threshold, legitimate zero, threshold below 10, Decimal rounding and weights.
  Use scores 80/60 with weights 75/25 to assert total `75.00`, then use a
  fractional weighted total ending in `.005` to assert HALF_UP.
- [x] Add malformed-output cases for bool/NaN/out-of-range/too-precise scores,
  missing/duplicate/foreign criterion IDs, invalid weight sum, unknown keys,
  fabricated quotes, whitespace-normalized verified quotes, null quote at zero,
  and null quote above zero. Assert the allowlisted failure code.
- [x] From `backend/`, run
  `uv run pytest tests/unit/test_screening_rules.py -q` and record Red caused by
  missing screening behavior.
- [x] Implement strict schemas and pure rules, computing mandatory status and
  recommendation in backend code. Compute unrounded weighted contributions for
  the total, round total and display contributions independently to two decimals.
  Build immutable criterion/provenance snapshots and enforce spec rule ordering.
- [x] Rerun the targeted suite and inspect boundary outputs against the spec.

Completion means AC3–AC4 have deterministic unit coverage independent of a provider.

## Task 2 — Reusable Safe CV Text Extraction

Modify `backend/src/app/modules/candidates/documents.py`, extend
`backend/tests/unit/test_cv_documents.py`, and create
`backend/tests/unit/test_cv_text_extraction.py`. Reuse `backend/tests/cv_samples.py`.

Expose `ExtractedCv(mime_type: str, text: str, is_truncated: bool)` and
`extract_cv_text(data: bytes, filename: str) -> ExtractedCv` while preserving
`inspect_cv(data, filename) -> InspectedCv`.

- [x] Write tests for multi-page PDF and paragraph-separated DOCX text, exact MIME
  detection from bytes, table text in document XML, truncation flag at extraction
  limits, empty text, unsafe archives/XML, encrypted and malformed documents.
  Assert existing inspection results and rejection codes for the same fixtures.
- [x] Run `uv run pytest tests/unit/test_cv_text_extraction.py -q` from `backend/`
  and record intended Red.
- [x] Factor existing reading into shared bounded extraction logic. Preserve PDF
  page and DOCX paragraph boundaries. Keep reader rejection behavior and call-site
  compatibility. Mark truncated extraction explicitly for worker validation.
- [x] Run `uv run pytest tests/unit/test_cv_documents.py tests/unit/test_cv_text_extraction.py -q`.

Completion means upload behavior stays compatible and the parser receives real
bounded text for AC1.

## Task 3 — OpenAI-Compatible Structured Adapter and Settings

Create `integrations/llm/screening.py` and `openai_compatible.py`. Modify
`core/config.py`, `integrations/factories.py`, and `backend/.env.example`. Create
`backend/tests/unit/test_screening_adapter.py` and
`backend/tests/unit/test_screening_settings.py`.

Interfaces consume task 1 types.

```python
class ScreeningLLM(Protocol):
    async def parse_cv(self, text: str) -> ParsedCv: ...
    async def score_cv(
        self, text: str, profile: ParsedCv, criteria: ScoringContext
    ) -> list[CriterionAssessment]: ...

def build_screening_llm(settings: Settings) -> ScreeningLLM | None: ...
```

`OpenAICompatibleScreeningLLM` implements the Protocol and `async aclose()`.
Typed failures carry a safe `ReasonCode` and `retryable` boolean. Factory returns
the concrete closeable adapter or None. Fakes implement the same lifecycle in tests.

- [x] Use HTTPX MockTransport to assert bearer auth, preservation of a `/v1` base
  path, model, JSON-object request, separate parser/scorer prompts, and no envelope
  contact fields in prompt construction. Assert local strict validation of replies.
- [x] Cover timeouts, 408/429/5xx retryability, permanent 4xx, malformed JSON,
  missing choices, refusal, non-stop completion, unexpected fields, and log secrecy.
  Test blank/missing env, invalid URL, SecretStr masking, and exact env aliases.
- [x] Run
  `uv run pytest tests/unit/test_screening_adapter.py tests/unit/test_screening_settings.py -q`
  from `backend/` and record Red.
- [x] Implement one network call per method with timeout and bounded response
  reading at 1 MiB. Map oversized provider output to `invalid_ai_output`. Parse
  JSON numbers without a binary-float arithmetic path. Use spec limits and prompt
  versions, with data-delimited CV content and forbidden instruction-following.
- [x] Add safe blank entries for `BASE_URL`, `API_KEY`, `MODEL` plus documented
  defaults for the interval, batch and timeout settings in `.env.example`.
- [x] Rerun targeted tests plus `uv run pytest tests/integration/test_api.py -q`
  to verify startup/health with no AI configuration or reachable database.

Completion means AC2–AC3 and AC7 can be tested using only injected transport.

## Task 4 — Criterion Thresholds, Results and Durable Claims

Depends on task 1. Implement the threshold addition on this branch. Modify
`modules/applications/models.py`, create the migration and
`screening_repository.py`, and create
`backend/tests/integration/test_screening_schema.py` and
`backend/tests/integration/test_screening_claims.py`.

Also modify `backend/src/app/modules/recruitment/models.py`, `schemas.py`,
`service.py`, and `router.py`, together with `frontend/src/features/jobs/types.ts`,
`api.ts`, `CriteriaEditor.tsx`, and `validation.ts`. Extend the existing
`backend/tests/unit/test_recruitment_validation.py`,
`backend/tests/integration/test_recruitment_jobs.py`,
`frontend/src/features/jobs/api.test.ts`, and `validation.test.ts`. Create
`frontend/src/features/jobs/CriteriaEditor.test.tsx` for the new form behavior.

Define `ScreeningClaim(application_id: int, token: UUID, attempt: int,
expires_at: datetime, exhausted: bool)` in `screening_contracts.py`.
Repository functions receive AsyncSession and never commit.

```python
async def claim_due(session, now: datetime) -> ScreeningClaim | None: ...
async def load_inputs(session, claim: ScreeningClaim) -> tuple[Application, CvSubmission, ScoringContext]: ...
async def lock_owned_application(session, claim: ScreeningClaim, now: datetime) -> Application | None: ...
async def save_profile_if_needed(session, submission_id: int, profile: dict) -> dict: ...
```

`load_inputs` uses explicit queries to avoid accessing detached lazy relationships.
Missing/invalid criteria are typed failures evaluated after ownership is established.

- [x] Write threshold schema/API tests for omitted/null, 0, 100, 85.50, negative,
  over-100, nonfinite, nonnumeric and over-precision inputs. Assert create/save/
  detail/version round-trips, old requests omitting threshold remain accepted,
  old criteria remain null, changing threshold makes a new version and direct
  updates of historical thresholds still fail through the immutability trigger.
- [x] Write frontend tests for loading saved thresholds, entering a value,
  blank-to-null, preserving zero, numeric bounds/precision, the missing-mandatory-
  threshold message and submit mapping. Check both job creation and criteria
  editing, which share CriteriaEditor. Preserve optional field behavior.
- [x] From `backend/`, run
  `uv run pytest tests/unit/test_recruitment_validation.py tests/integration/test_recruitment_jobs.py -q`.
  From `frontend/`, run
  `pnpm exec vitest run src/features/jobs/api.test.ts src/features/jobs/validation.test.ts src/features/jobs/CriteriaEditor.test.tsx`.
  Record intended Red for the new threshold behavior before implementing mappings.
- [x] Write tests for default eligibility, paired claim fields, counter bounds,
  object-valued results, old terminal rows, expired leases, exhausted third claim,
  deterministic due order and two independent sessions claiming distinct rows.
  Assert active leases are skipped and null/zero attempt state is handled correctly.
- [x] Run
  `uv run pytest tests/integration/test_screening_schema.py tests/integration/test_screening_claims.py -q`
  against the dedicated database on the preceding revision and record Red for the
  missing new schema.
- [x] Inspect the current migration graph. The head observed during planning is
  `0005`. Set the new revision's `down_revision` to the current reviewed head.
  Add nullable `criteria.threshold NUMERIC(5,2)` with the null-or-0–100 check and
  leave existing rows null. Use `Mapped[Decimal | None]` on Criterion and reuse
  `Threshold | None = None` for CriterionIn. Add nullable threshold to CriterionOut.
  Map it in CriteriaService.insert_version and recruitment router responses.
  Preserve historical immutability through the existing trigger.
- [x] Add the five application spec columns, checks and partial index in the same
  new migration. Existing applications initialize safely through defaults.
- [x] Add nullable threshold to the real job types and API mapping. Add the
  `Ngưỡng đạt` input to CriteriaEditor with min 0, max 100, step 0.01 and explicit
  null handling. Extend draft loading, blank-row detection and form validation so
  a configured threshold survives editing and a blank remains undetermined.
- [x] Add ORM columns and repository queries with short row locks, unique tokens,
  expiry checks and claim recovery. Lock/recheck parsed-profile cache on write so
  simultaneous applications share the first valid profile without downgrades.
- [x] Review migration SQL and apply to the verified test database. Rerun all
  targeted recruitment, screening schema/claim and frontend threshold suites from
  this task and confirm Green. Run frontend typecheck/build. Update test cleanup
  only if schema inspection shows it is needed.

Completion means AC6, AC10 and AC11 have real committed-session database evidence,
and per-criterion thresholds are configurable through the existing job editor.

## Task 5 — Application Screening, Retry and Atomic Completion

Create `screening_service.py`, `modules/applications/worker.py`,
`backend/tests/integration/test_screening_processing.py`, and
`backend/tests/integration/test_screening_concurrency.py`. Reuse encrypted storage
and application fixtures in `tests/integration/application_flow_support.py`.
Add `tests/integration/screening_support.py` for shared synthetic submission/provider
fixtures, `test_screening_edge_cases.py` for document/provider compatibility, and
`test_screening_persistence_deadlines.py` for contended persistence deadlines.

The batch entry point is

```python
async def screen_due_batch(
    session_factory: async_sessionmaker[AsyncSession],
    storage: ObjectStorage | None,
    llm: ScreeningLLM | None,
    settings: Settings,
) -> int: ...
```

It returns the number of terminally completed applications. Each claim and
completion uses a fresh service-owned transaction. Time comes from
`app.core.clock.utcnow()` so tests can advance lease/retry clocks.

- [x] Write a golden path using an encrypted envelope, clean CV, scripted Parser/
  Scorer and saved criteria. Assert `PENDING_HR_REVIEW`, `SCORED`, total and result
  snapshot, profile cache, released claim, version increment and one history event.
- [x] Cover missing env/storage, bad envelope, scan not clean, tampered/missing CV,
  CV hash mismatch, oversized/truncated text, invalid profile/output/evidence/criteria, null mandatory
  threshold and old incompatible profile JSON. Assert appropriate statuses and codes.
- [x] Add retry tests at 30/120 seconds and maximum three claims, including a third
  expired lease. Assert valid profiles survive Scorer failures and retry skips Parser.
  Add job-edit/closing cases that still score the captured immutable set.
- [x] Add independent-session races for two workers, completion after lease expiry,
  stale-token result after reclamation, status changed during the provider call,
  rollback during terminal persistence and applications sharing one CV. Use barriers
  to hold provider calls and demonstrate other sessions can access database rows.
- [x] Reproduce expiry while waiting for an application row lock through
  `pg_blocking_pids()`, and verify lease expiry again after lock acquisition.
  Include success, retry, parse-failure and exhausted-claim persistence paths in
  the 60-second deadline. Require explicit typed profile-cache version markers.
- [x] Run
  `uv run pytest tests/integration/test_screening_processing.py tests/integration/test_screening_concurrency.py -q`
  and record intended Red before orchestration implementation.
- [x] Implement envelope reading and thread-based extraction, 60-second attempt
  deadline, validated profile cache, task 1 scoring rules, and short guarded terminal
  commits. Persist retries and failure outcomes exactly as the spec defines.
- [x] Process up to the configured batch size sequentially. Claim each row only
  when ready, so queued batch items cannot lose leases while awaiting earlier calls.
  Handle missing storage/adapter as explicit terminal HR results.
- [x] Rerun targeted tests plus
  `uv run pytest tests/integration/test_applications_submit.py tests/integration/test_applications_concurrency.py tests/integration/test_cv_cleanup.py -q`.

Completion means AC1–AC7 and compatibility cases have durable end-to-end evidence.

## Task 6 — Worker Lifecycle and Existing Job Compatibility

Modify `backend/src/app/worker.py`. Create
`backend/tests/unit/test_screening_worker.py` and extend the existing fake scheduler
harness only as needed in `backend/tests/unit/test_recruitment_worker.py`.

- [x] Write scheduler tests asserting `SCREENING_JOB_ID`, startup processing,
  configured interval and `max_instances=1`. Assert the adapter is constructed once
  without network access and all existing job IDs remain registered.
- [x] Test sweep exceptions are logged safely and a later sweep still runs. Test
  shutdown stops claiming, drains the in-flight bounded attempt, closes HTTPX, and
  then disposes the engine. Cover close cleanup when startup/scheduler setup fails.
- [x] Run `uv run pytest tests/unit/test_screening_worker.py -q` for intended Red.
- [x] Implement a tracked sweeper using the existing shield/drain pattern and task 5
  batch entry point. Share storage construction with cleanup. Build the adapter once
  at worker start and close it exactly once in the worker's cleanup path.
- [x] Run
  `uv run pytest tests/unit/test_screening_worker.py tests/unit/test_application_worker_jobs.py tests/unit/test_recruitment_worker.py -q`.

Completion means AC6–AC7 and AC10 include lifecycle evidence.

## Task 7 — HR List and Detail Read APIs

Create `review_schemas.py`, `review_repository.py`, and `review_service.py` under
`modules/applications/`, extend its existing `router.py`, and create
`backend/tests/integration/test_application_review_api.py`.

Define `ApplicationListItemOut`, `ApplicationCountsOut`, `ApplicationPageOut`,
`ApplicationDetailOut`, and `StatusGroup`. Reuse `AiResult` for saved result
validation. The service exposes

```python
async def list_applications(session, *, q, status_group, page, page_size) -> ApplicationPageOut: ...
async def get_application_detail(session, application_id: int) -> ApplicationDetailOut: ...
```

The service owns a consistent read transaction. Use one statement for the list
page/counts or set REPEATABLE READ before the first query. Apply the same snapshot
rule to detail. Repository SQL supplies search, grouping, joins and result data.

- [x] Write API tests for valid HR sessions, anonymous/expired sessions, Admin and
  other employee roles, malformed query/ID, missing record, literal `%`/`_` search,
  counts across groups, page reset inputs, stable ordering and maximum page bounds.
- [x] Cover real scores, failed screening, processing, old terminal rows without
  result, score zero, saved old criteria threshold, fixed-point Decimal JSON, and
  absent private storage/profile/claim fields. Simulate a transition between reads
  to prove counts/detail consistency.
- [x] Run `uv run pytest tests/integration/test_application_review_api.py -q`
  and record missing GET behavior as Red.
- [x] Implement exact spec DTOs/routes with `HrPrincipal` and safe AppError codes.
  Keep the existing POST routes and OTP response/error behavior compatible.
- [x] Rerun targeted tests and
  `uv run pytest tests/integration/test_applications_submit.py tests/integration/test_apply_otp.py -q`.

Completion means AC8 and the frontend contract are verified through real API calls.

## Task 8 — Real Pipeline and Explainable Review Detail

Create feature-local `types.ts`, `api.ts`, and `RecommendationBadge.tsx`. Modify
`ApplicationPipeline.tsx` and `ApplicationReviewModal.tsx`, and move the current
mock review body to `DemoApplicationReviewModal.tsx` for existing demonstration
callers. Create `api.test.ts`, `ApplicationPipeline.test.tsx`, and
`ApplicationReviewModal.test.tsx` in the same feature directory.

- [x] Inventory every `ApplicationReviewModal` caller with `rg` and give the pipeline
  an explicit real mode with `applicationId`. Update the existing call in
  `frontend/src/features/interviews/InterviewerDashboard.tsx` to select demo mode
  with its current application data. The real branch fetches by ID.
- [x] Write adapter tests for snake_case mapping, nullable and zero Decimal scores,
  query serialization, authentication token and AbortSignal forwarding.
- [x] Write UI tests with QueryClient/AuthProvider harnesses for pending-review
  badges, exact score/threshold display, search/tab/pagination, search-wide counts,
  loading/empty/401/403/error states and polling/refocus behavior.
- [x] Write modal tests for each mandatory label, nonmandatory rows, verified quote
  rendering, explanations, criterion bars/weights/contributions, null quote message,
  unavailable/failed results, detail switching and disabled real decision controls.
  Assert opening real detail never calls mock mutations or emits decision success.
- [x] From `frontend/`, run
  `pnpm exec vitest run src/features/applications/api.test.ts src/features/applications/ApplicationPipeline.test.tsx src/features/applications/ApplicationReviewModal.test.tsx`
  and record intended Red.
- [x] Implement typed API mapping through shared `apiRequest`, `authorized(...)`,
  feature-local query keys and TanStack Query. Read counts from server responses,
  reset pages on search/group changes and pass AbortSignal for cancellation.
- [x] Render backend recommendations consistently in the table and modal, using
  existing Tailwind/UI components. Expose loading/error retry, valid zero and
  unavailable states. Keep the existing route and fetch detail only while open.
- [x] Rerun targeted Vitest suites, `pnpm run typecheck`, and `pnpm run build`.

Completion means AC9 can be demonstrated without generated scores or mock state
updates in the real pipeline.

## Task 9 — Browser Verification, Documentation and Final Review

Create `frontend/tests/e2e/application-screening.spec.ts`. Modify the following
current documents to describe the implemented human-review flow and operations.

- `README.md`
- `docs/architecture/overview.md`
- `docs/business/README.md`
- `docs/business/candidate-application.md`
- `docs/business/recruitment-management.md`
- `docs/business/implementation-notes.md`
- `docs/guides/local-development.md`
- `docs/guides/prototype-quickstart.md`

- [x] Add a browser regression with backend responses routed through Playwright:
  load real-mode pipeline, filter pending HR review, assert recommendation/threshold,
  open detail, verify evidence, and assert disabled decisions. Use synthetic fixture
  names/text. Keep its browser navigation on the actual application route.
- [x] Run a separate full-stack smoke against the dedicated database with injected
  scripted provider responses. Create an application through existing upload/OTP,
  run the real worker batch, and verify saved scores appear in HR list/detail and
  browser UI. Keep this evidence distinct from browser request stubbing.
- [x] Update guides with exact env names, Chat Completions compatibility, worker
  startup/lease/retry behavior, missing-config fallback, current real/read-only UI,
  and per-criterion threshold configuration. Update current business descriptions that still
  promise automatic invitations. Preserve previous specs/plans as task history.
- [x] Verify each AC against the corresponding task and test output. Review the
  migration and diff for data loss, secret/PII exposure, unrelated changes and
  unintended real/demo coupling.

From `backend/`, run

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

From `frontend/`, run

```sh
pnpm run typecheck
pnpm run build
pnpm test
pnpm exec playwright test tests/e2e/application-screening.spec.ts
```

Run schema verification only against the explicitly verified dedicated database.
Inspect `uv run alembic history`, reviewed SQL from the current reviewed head to
`application_screening`, and `uv run alembic check` after applying the reviewed
migration. Capture actual test skips if `TEST_DATABASE_URL` or browser prerequisites
are missing. A skipped database suite leaves AC5–AC6 and migration verification
outstanding.

From the repository root, run `git diff --check`, inspect new untracked files,
validate relative links in changed Markdown, and review the changed-file list.
The handoff reports actual commands/results, proposed-default approval, threshold
configuration and old-data behavior, browser/full-stack evidence, and remaining limitations.


## Implementation Verification

All nine tasks were implemented on the requested current branch. Final review
refreshed retry scheduling after row-lock acquisition and added regression
coverage for lease expiry during a contended row lock, explicit profile-cache
version markers, and bounded success,
retry, parse-failure and exhausted-claim persistence. The 60-second total deadline
reserves 10 seconds for writes; timed-out transactions leave recoverable leases.

Backend verification used the dedicated migrated
`hr_chan_screening_test_20261125` database on the local Compose service. Ruff lint
and formatting checks passed. `uv run pytest -q -ra` completed with 1,105 passed,
four skipped and two dependency/test warnings. The four skips are the existing
Mailpit live smoke cases, which require `HR_CHAN_MAILPIT_SMOKE=1`. Warnings concern
Starlette's TestClient/HTTPX deprecation and a test-only SHA512 HMAC key length.
`alembic current` reported `application_screening`; `alembic check` detected no
new upgrade operations.

Migration SQL was inspected before applying it to dedicated test databases.
A separate database was populated at revision `0005` with a queued application,
a terminal application and existing mandatory criteria. After the additive
upgrade, both application IDs/statuses survived, screening attempts initialized
to zero, result/claim fields remained null, and old criterion thresholds stayed
null. Recruitment tests also verify threshold round-trips and historical
immutability.

Frontend `pnpm run typecheck`, `pnpm run build` and `pnpm test` passed, with 237
Vitest tests across 25 files. The production build retains a chunk-size warning
for the approximately 609 kB JavaScript bundle. The new Playwright regression
passed in Chromium using a temporary setup-free configuration, exercising its
request-stubbed HR list/detail fixture without the default database-reset setup.

A separate real HTTP smoke used synthetic documents, injected scanner/CAPTCHA/
mail/provider fixtures and a private temporary CV store against
`hr_chan_screening_browser_test_20261125`. It performed upload, email OTP,
application creation, the real screening batch, HR authentication and protected
list/detail reads. A real browser then loaded the saved scores, recommendation,
criteria version and evidence through the frontend/backend connection, checked
disabled decisions and rendered desktop/mobile detail without page errors.
Provider transport itself is covered by HTTPX MockTransport tests. Production
provider credentials are supplied through backend environment configuration.

The final changed/new-file review checked relative Markdown links, whitespace,
feature scope and protected data exposure. Current guides were updated for the
implemented human-review flow. Git integration and application-database migration
remain separately authorized operator actions under the repository workflow.
