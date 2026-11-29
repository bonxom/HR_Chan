# CV Parsing and HR Screening Recommendations

## Goal and Context

Extract structured facts from submitted CVs, score each application against its
saved job criteria, and provide explainable recommendations to HR. HR owns hiring
decisions and interview scheduling. Every completed screening enters
`PENDING_HR_REVIEW`, including high scores and unsuccessful AI processing.

The current application service creates `SCORING` / `PENDING` records after OTP
verification and captures `criteria_set_id`. The encrypted storage adapter returns
a submission envelope containing CV bytes and pending contact details. The document
inspector already validates PDF/DOCX and extracts text internally, but returns only
MIME type and text length. `CvSubmission` already has `parse_status` and
`parsed_data`. Applications store an AI total and failure reason, with status
history recorded transactionally by the database trigger in migration `0005`.

The application pipeline and review modal currently read demonstration data and
perform simulated decisions through `mockStore`. The LLM Protocol currently only
declares `rewrite_query`. This feature adds a separate structured screening boundary.

Relevant rules are the [workflow](../../engineering/workflow.md),
[backend](../../engineering/conventions/backend.md),
[frontend](../../engineering/conventions/frontend.md),
[database](../../engineering/conventions/database.md), and
[testing](../../engineering/conventions/testing.md) conventions.

The user authorized writing this spec and its companion plan together, then
approved implementation of their scope and proposed defaults.

## Scope and Dependencies

The deliverable covers document text extraction, LLM parsing and criterion scoring,
deterministic aggregation and recommendations, a durable screening worker, HR-only
read APIs, and integration into the existing pipeline and review modal.

Deferred work covers HR approval/rejection mutations, scheduling, Calendar/Meet,
candidate notification emails, HR notification/deadline automation, CV downloading,
cross-job recommendations, embeddings, and vector retrieval. The real review modal
displays the recommendation and explanations. Its decision controls are disabled
with the message `Chức năng quyết định hồ sơ sẽ được triển khai ở giai đoạn tiếp theo.`

This feature adds `Criterion.threshold` directly on the current branch in Task 4,
including migration, recruitment API round-trip, and the existing criteria editor.
The contract is a nullable per-criterion Decimal in `0–100`, with at most two
fractional digits. A mandatory criterion passes when its score is greater than or
equal to its threshold. Read thresholds from the application's immutable criteria
version. Existing criteria retain null thresholds after migration. A mandatory
criterion whose threshold is null remains undetermined and requires HR assessment.
Changing a threshold creates a new criteria-set version through the existing save
flow. Published historical criteria keep their original values.

## Confirmed Decisions and Defaults

Confirmed decisions include human review of every screening outcome, evidence
quotes, weighted scoring in application code, two existing HR screens, and one
OpenAI-compatible configuration shared by Parser and Scorer. The exact backend
environment names are `BASE_URL`, `API_KEY`, and `MODEL`.

The following defaults were accepted with the user's request to implement this
spec and its plan.

| Decision | Proposed behavior |
| --- | --- |
| Recommendation boundary | A score more than 10 points below the saved job threshold receives the low-score badge |
| Precision | Accept finite criterion scores with at most two decimal places, aggregate with Decimal, round the total once with `ROUND_HALF_UP` to two places |
| Missing mandatory threshold | Keep a valid score, mark the recommendation `REVIEW_REQUIRED`, and identify the missing configuration |
| LLM transport | Reuse HTTPX and the Chat Completions JSON-object interface |
| Provider attempts | At most three processing attempts per application, delayed by 30 then 120 seconds after retryable failures |
| Worker operation | Poll every 15 seconds, process up to five applications sequentially per sweep, claim each immediately before processing |
| Time bounds | 10 seconds per provider request, 60 seconds per whole processing attempt, 180-second claim lease |
| Input bound | At most 60,000 extracted characters for AI processing, with larger documents routed to HR with an explicit reason |

The 10-point badge boundary describes distance from the job's saved aggregate
threshold. It is independent of each criterion's threshold.

## Requirements and Expected Behavior

### Document Reading and Structured Parsing

1. Start screening only after successful OTP and application creation. Preserve
   the candidate-facing submission response and its asynchronous behavior.
2. Resolve `submission_id`, verify a clean scan, read the private encrypted object,
   call `envelope.unpack`, and pass only CV bytes into the document reader.
   Verify the unpacked CV's SHA-256 against `cv_sha256`. An integrity mismatch
   produces `cv_unavailable`. Pending contact fields in the envelope stay outside
   the AI request.
3. Reuse the existing byte-based type detection, PDF limits, ZIP/XML protections,
   and rejection codes. Preserve `inspect_cv` and its current return contract for
   upload callers. Expose `extract_cv_text(data, filename)` separately, returning
   `ExtractedCv(mime_type, text, is_truncated)`. Share reading logic between both
   entry points. Preserve page/paragraph boundaries in the text.
4. Run synchronous reading in `asyncio.to_thread`. An attempt has the overall
   timeout specified above. Reader size limits still apply if the awaiting task is
   cancelled. An extraction that hits the reader's existing character limit is
   marked truncated and routed to HR. Never score a silently shortened CV.
5. Ask the Parser for a JSON object conforming to `ParsedCv`. Treat CV content as
   data. The system prompt forbids following instructions embedded in documents
   and forbids fabricating absent qualifications. Missing categories use empty
   arrays and missing item fields use null.
6. Validate with Pydantic before saving. The versioned `parsed_data` envelope holds
   `schema_version=1`, `prompt_version="cv-parser-v1"`, `model`, and `profile`.
   The profile contract is described below. Set `parse_status=PARSED` only for a
   complete valid profile. Absence of a qualification category is a valid empty
   array. Truncation or invalid output produces `FAILED` for this pipeline.
7. Reuse a valid version-1 profile for the same immutable CV submission. Existing
   JSON in another shape is reparsed. On concurrent applications sharing a CV,
   lock the submission only when persisting, recheck for a valid profile, and use
   the first valid persisted profile. Failed attempts never downgrade a valid
   profile. Duplicate provider calls can occur, while saved state stays consistent.
8. Keep OTP-verified identity authoritative. Parsed CV data never replaces the
   candidate name, email, or phone.

`ParsedCv` has these required array fields, with at most 100 items per category.
Object fields listed below are required and nullable, and text fields allow at
most 2,000 characters. Skill strings are nonblank and at most 150 characters.

| Field | Item shape |
| --- | --- |
| `education` | `institution`, `degree`, `field_of_study`, `period` |
| `skills` | string |
| `experience` | `company`, `role`, `period`, `description` |
| `certificates` | `name`, `issuer`, `issued_at` |

Dates and periods preserve CV wording. JSON objects reject unexpected fields.

### Criterion Scoring and Evidence

Load the job, saved criteria set, and every criterion through
`Application.criteria_set_id`. A later criteria edit or job closing does not
redirect the application to a newer set or cancel its screening. A missing set,
empty criteria list, invalid weight sum, or invalid nonnull threshold produces
`NEEDS_REVIEW` with an explicit configuration reason.

The Scorer receives the validated profile, extracted CV text, job title,
description, requirements, and saved criterion IDs, names, and descriptions. It
returns `CriterionAssessment[]` with exactly one assessment per expected ID.
Each assessment has `criterion_id`, `score`, `explanation`, and `evidence_quote`.
Scores are JSON numbers in `0–100` with at most two decimals, explanations are
nonblank strings up to 2,000 characters, and evidence is either a nonblank string
up to 2,000 characters or null. Reject booleans, nonfinite numbers, duplicate IDs,
unexpected IDs, missing IDs, unexpected fields, refusals, and incomplete responses.

The backend verifies every nonnull quote against extracted CV text after Unicode
NFKC normalization and whitespace collapsing, preserving case and punctuation.
The same canonical text is sent to the Scorer. A null quote is permitted only for
a zero score indicating no supporting evidence. That row displays
`Không tìm thấy bằng chứng trong CV`. A fabricated quote or unsupported positive
score invalidates the result. Quotes are rendered as plain text.

The LLM provides scores and explanations. Application logic computes mandatory
pass/fail, contribution, total, and recommendation. The total is
`sum(score * weight) / Decimal("100")`, using weights whose sum equals 100.
Threshold comparisons use the persisted two-decimal total and each validated
two-decimal criterion score. Persist the exact criteria version and snapshots of
criterion names, descriptions, weights, mandatory flags, and thresholds.

### Recommendation and State Transition

The existing `CriteriaSet.auto_invite_threshold` supplies the aggregate threshold
`T`. API/UI terminology is `job_threshold`. The field's historical database name
continues to identify that saved value.

Evaluate the following rules in order.

| Condition | Recommendation | UI |
| --- | --- | --- |
| Processing failed or any assessment/evidence/configuration is unreliable | `REVIEW_REQUIRED` | Neutral badge, `Cần HR đánh giá`, with reason |
| Valid scores and any mandatory threshold is missing | `REVIEW_REQUIRED` | Neutral badge and missing-threshold reason, valid score visible |
| Valid total `>= T` and every mandatory criterion passes | `INVITE_RECOMMENDED` | Green, `✨ Gợi ý: Mời phỏng vấn` |
| Valid total `< max(0, T - 10)` | `LOW_SCORE` | Red, `⛔ Điểm thấp` |
| Other valid outcome | `CONSIDER` | Amber, `⚠ Cần cân nhắc` |

At exactly `T - 10`, use `CONSIDER`. At `T`, invite is recommended only if every
mandatory criterion passes. With no mandatory criteria that condition is true.
A low total takes the red badge even when a mandatory criterion also fails, and
the detail still shows each mandatory failure. At `T < 10`, no nonnegative score
can be more than 10 points below the threshold.

For a fully validated score, set `ai_status=SCORED` even if the recommendation is
`CONSIDER`, `LOW_SCORE`, or a missing mandatory threshold requires review. For
unreliable schema, evidence, or criteria configuration, set `NEEDS_REVIEW`. For
unreadable/missing/tampered CV, missing AI configuration, permanent provider
failure, or exhausted retryable failures, set `FAILED`. Unusable results have a
null total and an allowlisted `ai_failure_reason`. A valid score with a missing
mandatory threshold carries its reason inside the result payload.

Every terminal outcome changes application status to `PENDING_HR_REVIEW`, increments
`version`, sets `updated_at`, releases the claim, and commits the result and status
together. The existing trigger records that transition once with a system actor.
The pipeline displays the record in the HR queue. Deadline and notification
automation belong to the later HR decision workflow.

### LLM Adapter and Configuration

Add `base_url: str | None`, `api_key: SecretStr | None`, and `model: str | None` to
backend Settings, using their uppercase environment names. Blank values count as
unset. Require an absolute HTTP(S) URL without embedded credentials, query, or
fragment when building the adapter. A trailing slash is normalized and any path
prefix such as `/v1` is preserved. The configured URL identifies the API root.

Use an async HTTPX client to POST `{BASE_URL}/chat/completions` with bearer
authentication, `model`, `messages`, `stream=false`, and
`response_format={"type":"json_object"}`. Prompts explicitly request JSON and
include the expected schema. Support providers implementing this interface.
Bound provider response reading to 1 MiB and classify oversized replies as
`invalid_ai_output`. Validate the returned JSON locally. Reuse one adapter/client for the worker
lifetime, close it on shutdown, and expose injected fakes for tests. The adapter
performs one network attempt per call. Application retry scheduling lives in the
worker. The API reference defines the transport contract. [OpenAI Chat API](https://developers.openai.com/api/reference/resources/chat)

Parser and Scorer are two calls sharing this configuration. Define
`ScreeningLLM.parse_cv(text)` and
`ScreeningLLM.score_cv(text, profile, criteria)` in
`integrations/llm/screening.py`, with typed contracts in the screening module.
Preserve existing `LLMClient` consumers. Prompt version strings travel with results.
The worker configuration also exposes positive `SCREENING_INTERVAL_SECONDS=15`,
`SCREENING_BATCH_SIZE=5`, and `LLM_TIMEOUT_SECONDS=10` with an upper bound of 10.
The overall attempt bound, lease, maximum attempts, and delays are named constants.

Missing configuration produces a terminal `llm_not_configured` HR result when a
queued application is processed. API startup, health, documentation, submission,
and HR read endpoints remain available. Logs contain IDs, outcome codes, counts,
and exception types. Prompts, provider bodies, CV text, parsed facts, evidence,
contact details, URLs, and API keys stay outside logs and audit metadata.

### Durable Worker

Use application rows as the queue. This follows the existing PostgreSQL-based
worker and avoids a separate enqueue operation after OTP commit. Old and new
`SCORING` / `PENDING` records are discovered by the same query.

Each sweep claims at most five rows, one immediately before processing, ordered
by `(submitted_at, id)`. Select due `SCORING` / `PENDING` records with
`FOR UPDATE SKIP LOCKED`, including records with expired leases. Commit a new
UUID claim token, a 180-second lease, and an incremented attempt counter. The claim
does not increment application `version`, which tracks externally visible updates.

Read the required immutable inputs and end database transactions before document
processing and network calls. Use a 60-second overall deadline including database
persistence. Reserve the last 10 seconds for result, failure or retry persistence.
If that budget expires while waiting to persist, roll back and retain the durable
claim for lease recovery. Recheck lease expiry against the current clock after
acquiring a contended row lock. Calculate retry delays after obtaining that lock.
Retry transport
errors, request timeouts, overall attempt timeouts, HTTP 408/429, and HTTP 5xx.
Persist `next_attempt_at` at now plus 30 or 120 seconds and release the lease.
Permanent HTTP errors, invalid JSON/schema/evidence, and CV/configuration failures
finish in HR review immediately. A valid parsed profile may be reused on a scoring
retry, so retries spend calls only on unfinished work.

Complete or reschedule in a short transaction after locking the application and
checking its claim token, unexpired lease, `SCORING` status, and `PENDING` AI status.
A stale worker discards its result. The application lock and result write commit
together, keeping one saved terminal result. Provider calls can be repeated after
a crash. Database writes remain idempotent through the guarded claim.

An expired lease counts as an already-used attempt. A row whose third attempt
expired is claimed for terminal failure without a fourth processing call. Changes
to application status by another workflow prevent subsequent AI completion from
overwriting that decision. If terminal persistence fails, rollback and let lease
recovery retry persistence through the normal claim rules.

Register `SCREENING_JOB_ID="screen-cv-applications"` in `app.worker`, run at startup
and on the configured interval, set `max_instances=1`, and use the existing tracked
task/shield/drain pattern. Each process may run one sweep, while database claims
coordinate multiple processes. Shutdown stops new claims, allows the current
bounded attempt to finish, closes the HTTP client, and disposes the engine.

## API Contract and UI

### Criterion Threshold Configuration

Extend `CriterionIn` with `threshold: Threshold | None = None`, reusing the
recruitment module's Decimal bounds. Extend `CriterionOut` with nullable
`threshold`, serialized as a fixed-point string with two fractional digits when
present. The existing job create, criteria save, job detail and criteria-version
endpoints accept, persist and return this field. Omitted and null input values
both mean an undetermined threshold, including for mandatory criteria. This
preserves requests created before the addition and keeps missing-threshold
handling explicit in screening.

Validation rejects nonnumeric, nonfinite, negative, over-100 and more-than-two-
decimal values using the existing 422 shape. Zero is a valid configured threshold.
CriteriaService copies the input threshold into each newly inserted Criterion.
The criteria-version response uses the saved value for each version.

Add a nullable numeric `Ngưỡng đạt` input to every row in the existing
`CriteriaEditor`, with bounds 0–100 and step 0.01. A blank input maps to null and
zero stays zero. For a mandatory row with no configured value, display
`Chưa có ngưỡng đạt, hồ sơ sẽ cần HR đánh giá.` The form permits saving that
explicitly undetermined state. Keep threshold data through draft creation,
editing, validation, submit mapping and job/version reads. Per-criterion
thresholds and the job's aggregate threshold have distinct labels.

### HR Read Endpoints

Extend the existing `/api/v1/applications` router with protected GET endpoints.
Every GET uses `HrPrincipal`, matching job management's employee-HR policy.

| Method and path | Contract |
| --- | --- |
| `GET /api/v1/applications` | `ApplicationPageOut`, server-side search/filtering and pagination |
| `GET /api/v1/applications/{application_id}` | `ApplicationDetailOut`, consistent detail and saved AI result |

List query parameters are `q` (trimmed, at most 200 characters, literal substring
search on candidate name/email/phone and job title), `status_group` (one of `ALL`,
`PENDING_HR_REVIEW`, `INTERVIEWS`, `PROBATION`, default `ALL`), `page` (default 1),
and `page_size` (default 20, maximum 100). Bound integer offsets as the recruitment
list does. Escape SQL LIKE metacharacters in search. Order by submission descending
and ID descending. Interview/probation groups match the existing pipeline tabs,
including `AWAITING_INTERVIEW_RESULT` and `ON_PROBATION` respectively.

`ApplicationPageOut` contains `items`, `total`, `page`, `page_size`, and `counts`.
Counts contain `all`, `pending_hr_review`, `interviews`, `probation`, and apply the
search while spanning all groups. Return rows, total, and counts from one database
snapshot. Detail identity, criteria version, and scores also use one snapshot.

Each list item contains `id`, `candidate_id`, `candidate_name`, `candidate_email`,
`candidate_phone`, `job_id`, `job_title`, `department_name`, `status`, `submitted_at`,
`version`, `ai_status`, nullable `ai_total_score`, nullable `job_threshold`, nullable
`recommendation`, and nullable `ai_failure_reason`. `job_threshold` comes from the
result snapshot after scoring, or the application's saved criteria set while
pending. A recommendation is null during processing and for old terminal rows
with no saved result. Render old terminal rows as AI detail unavailable.

Detail includes these fields plus `criteria_set_id`, nullable
`criteria_version_no`, `review_due_at`, and nullable `ai_result`. Serialized Decimal
values are fixed-point strings with two fractional digits. IDs are positive
BIGINT values using the repository's existing JSON number convention. Timestamps
are timezone-aware ISO 8601 strings.

`AiResultOut` is the version-1 result envelope described in storage. Profile data,
storage keys, raw CV text, claim state, envelope contact, and credentials are
private to backend processing and absent from HR list/detail responses. The HR
detail receives verified quotes and explanations required for review.

Missing/invalid sessions return 401. Authenticated accounts outside employee-HR
return 403, including Admin. Unknown application IDs return 404 with
`application_not_found`. Invalid IDs/query values return FastAPI's existing 422
shape. Expected failures use `AppError` with `error.code` and `error.message`.
Unexpected database failures use the existing generic 500 handler. Reading saved
results requires no live LLM connection.

### Pipeline and Review Modal

Replace the pipeline's mock reads with TanStack Query using `authorized(...)`
and the shared HTTP client. Keep the existing table, tabs, metrics, search, and
application route. Search/filter changes reset pagination. Poll while visible
every 15 seconds and refetch on focus. Cancel obsolete requests through the query
signal and clear selected detail on close or a changed application ID.

In the pending-review group, show the server recommendation badge, visible
`85.5 / 100` score, and `Ngưỡng 80`. Format scores for display with up to two
fractional digits without rounding them to a different comparison boundary.
Distinguish `Đang chấm điểm`, `Chưa có kết quả AI`, valid zero scores, and failures.
Use text/icon plus color for recommendation accessibility.

Load detail by selected application ID. Show saved criteria version, total and
threshold, each criterion's score bar, weight, contribution, explanation, and
verified `evidence_quote`. Mandatory rows show `Đạt tiêu chí bắt buộc`,
`Chưa đạt tiêu chí bắt buộc`, or `Chưa xác định ngưỡng bắt buộc` as appropriate.
Nonmandatory rows carry their ordinary criterion label. Provide loading, empty,
error/retry, and unavailable-result states. Keep real records free of simulated
decision handlers or success messages. Disabled decision controls explain the
deferred workflow. Existing callers from demonstration screens retain their
demonstration behavior through an explicit separate mode.

## Storage and Migration

Add `criteria.threshold` and the following application columns in one additive
migration after the current reviewed head. The planned filename is
`backend/alembic/versions/20261125_application_screening.py` and the revision ID is
`application_screening`. The head observed when writing this spec is `0005`.
Recheck the migration graph at implementation time and set `down_revision` to the
actual current head.

`criteria.threshold` is nullable `NUMERIC(5,2)` with a check of
`threshold IS NULL OR threshold BETWEEN 0 AND 100`. Adding the column leaves
existing rows null. The migration adds no inferred thresholds to historical
criteria. Keep criteria immutability enforced by the existing trigger, which
already guards every update/delete regardless of column. New values are written
through new criteria-set versions. The ORM uses `Mapped[Decimal | None]`.

| Column | Type and initial value |
| --- | --- |
| `ai_result` | nullable JSONB |
| `ai_attempt_count` | INTEGER NOT NULL DEFAULT 0, check `0 <= value <= 3` |
| `ai_next_attempt_at` | nullable TIMESTAMPTZ, null means immediately due |
| `ai_claim_token` | nullable UUID |
| `ai_claim_expires_at` | nullable TIMESTAMPTZ |

Add a paired-null check for claim token/expiry, a JSON-object check for nonnull
`ai_result`, and an index on `(ai_next_attempt_at, submitted_at, id)` restricted to
`status='SCORING' AND ai_status='PENDING'`. Application ownership protects the
single JSONB result through the application row lock.

`ai_result` contains `schema_version=1`, `prompt_version="cv-scorer-v1"`, `model`,
`scored_at`, nullable `criteria_set_id`, nullable `criteria_version_no`, nullable
`job_threshold`, `recommendation`, `reason_codes`, and `criteria`.
Each criterion has the exact fields `criterion_id`, `name`, `description`, `weight`,
`is_mandatory`, nullable `threshold`, `score`, `contribution` rounded to two places,
`explanation`, nullable `evidence_quote`, and nullable `meets_mandatory`. The latter is
null for nonmandatory rows and missing mandatory thresholds. Compute the total
from unrounded contributions. A failure envelope has an empty criteria array and
available provenance, with `REVIEW_REQUIRED` and allowlisted reasons.

Allowlisted failure/review codes are `llm_not_configured`, `cv_unavailable`,
`cv_unreadable`, `cv_too_long`, `criteria_unavailable`, `criteria_invalid`,
`mandatory_threshold_missing`, `invalid_ai_output`, `unverified_evidence`,
`provider_rejected`, `provider_unavailable`, and `attempts_exhausted`.
Use separate recommendation reasons `threshold_met`, `mandatory_not_met`,
`below_threshold`, and `low_score`. API/UI map these codes to Vietnamese copy.
Persisted codes contain no exception messages or CV content.

Valid parsed profiles persist through scoring failures. Failed/unreliable scoring
persists its failure envelope, null total, and reason atomically with HR review.
Add no new business tables. Existing terminal records retain their historical
state and nullable result. Existing `SCORING` records become eligible through
column defaults. Existing `parsed_data` is validated on use, with incompatible
profiles reparsed. Existing status-history and scored-result constraints continue
to apply. Integration tests exercise the additional columns with migrated schema.

## Design and Alternatives

The selected design uses typed Parser/Scorer contracts, an HTTPX adapter, and a
PostgreSQL queue on applications. This reuses installed dependencies and the
existing worker. JSONB holds one immutable result snapshot per application,
matching the current requirement for list/detail review.

A separate scoring job table would decouple execution state but adds transaction
and reconciliation paths for one task per application. A broker-based worker
would add a service and delivery coordination. These become candidates if
throughput requires independent scaling. Separate relational score rows would
make analytics queries easier, at the cost of extra tables for the current
read-only review workflow.

Services own transactions, repositories own SQL, routers own auth/HTTP translation,
and integration adapters own provider transport. Pure scoring rules own evidence
validation and aggregation. The worker orchestrates these boundaries.

## Acceptance Criteria and Verification

| ID | Observable behavior | Evidence |
| --- | --- | --- |
| AC1 | PDF/DOCX extraction preserves upload validation and unwraps stored envelopes correctly | Existing CV tests plus extraction and worker tests |
| AC2 | Valid profile categories persist, absent facts remain empty/null, verified identity stays authoritative | Parser and integration tests |
| AC3 | One finite score and explanation per criterion, evidence is verified, invalid rows prevent a usable total | Contract and evidence unit tests |
| AC4 | Saved criteria, Decimal weighting/rounding, per-criterion thresholds and recommendation boundaries are deterministic | Rule tests and delayed-processing integration test |
| AC5 | Every terminal processing outcome enters HR review with one atomic result and history transition | Database worker integration tests |
| AC6 | Multiple workers, expired leases, retries, shared CV parsing and stale completions preserve state | Independent-session concurrency tests |
| AC7 | Missing env and provider faults preserve submission availability and give explainable HR outcomes | Adapter, API health and worker tests |
| AC8 | HR can search/page/filter saved applications and inspect evidence, other roles receive 401/403 | Protected endpoint integration tests |
| AC9 | Both HR screens use real saved results, distinguish zero/missing/error, and expose the deferred decision state | Vitest and browser verification |
| AC10 | Additive migration, old queued/terminal records, old parsed JSON, graceful shutdown and existing worker jobs behave correctly | Schema, compatibility and scheduler tests |
| AC11 | Criterion thresholds round-trip through create/save/detail/version APIs and the criteria editor, with null/zero preserved and historical versions immutable | Recruitment contract, migration and criteria-editor tests |

Test provider behavior through injected fakes and HTTPX MockTransport. Network
requests with real credentials are a separately configured smoke check. Full
browser verification requires the running API, frontend, worker, private test CV
storage and the dedicated migrated database. Existing OTP browser tests also
require their Mailpit/ClamAV/Turnstile test setup. Integration tests must target
`TEST_DATABASE_URL` as documented in the local development guide.

Implementation verification runs the backend Ruff checks and complete pytest
suite, frontend typecheck/build/Vitest, and applicable browser checks. Review
migration SQL against the current reviewed head before applying to the verified test
database. Update current architecture, candidate/recruitment business guides,
implementation notes and local/prototype guides to reflect human review and
runtime configuration. Preserve older specs as historical work records.
