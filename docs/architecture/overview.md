# Architecture Overview

HR_Chan is a hiring and onboarding application, organized as a monorepo with a
FastAPI backend and React frontend. Authentication, account administration, audit,
job postings with versioned scoring criteria, CV applications with OTP,
OpenAI-compatible CV text extraction and screening, HR application review,
interview invitations, HR interview scheduling, candidate response links and a
single-organizer Google Calendar/Meet adapter are implemented. Google integration
requires OAuth activation. See
[backend](../engineering/conventions/backend.md),
[frontend](../engineering/conventions/frontend.md), and the
[authentication guide](../guides/authentication.md) for implementation rules and
operational detail.

## Backend

The backend is a feature-based modular monolith. The
[application factory](../../backend/src/app/main.py) configures credentialed CORS
for explicit origins (exposing `Content-Disposition` for cross-origin binary downloads),
centralized errors, logging, API routing, and an async
database engine managed by lifespan. The engine is disposed at shutdown; a
[dependency](../../backend/src/app/db/session.py) supplies async sessions.

```text
HTTP request → router → service → repository → PostgreSQL
```

Services own transactions; repositories own SQL; routers translate typed service
failures into `AppError` responses after the service commits defensive state.

| Area | Endpoints |
| --- | --- |
| Health | `GET /health` — liveness only, no database or signing dependency |
| AI usage administration (Admin only) | `/api/v1/admin/ai-usage`: settings, budget, prices/default, prices/override, summary, calls and acknowledge-anomaly |
| Authentication | `/api/v1/auth`: login, csrf, refresh, logout, me, activity, password change/recovery/complete |
| Administration | `/api/v1/accounts`: list, create, replace roles, lock, unlock, disable, resend invitation |
| System configuration (Admin only) | `/api/v1/admin/settings` (12 parameters), `/api/v1/admin/holidays`, `/api/v1/admin/email-templates` (edit, `preview`, `test`, `reset`); saves use `expected_updated_at` and return 409 when stale |
| Audit | `GET /api/v1/audit-events` — read-only, metadata-only, cursor paginated |
| Job postings (HR only) | `/api/v1/jobs`: list, create, detail, update, publish, close, save criteria, criteria versions; `GET /api/v1/interviewers`, `GET /api/v1/departments` |
| Public jobs & applications | `GET /api/v1/public/jobs`, `GET /api/v1/public/jobs/{job_id}`; `GET /api/v1/public/application-policy` (retention months shown in the consent text); `POST /api/v1/candidates/submissions`; `POST /api/v1/applications/otp`, `POST /api/v1/applications` |
| Application review (HR only) | `/api/v1/applications` (and `/api/applications`): list, `counts`, detail (including AI recommendations & evidence quotes), `cv`, `cv/preview`, `reject`, `interview-slots`, `invite` |
| Talent pool (HR only) | `/api/v1/talent-pool`: paginated list + expiry counts, `/{candidate_id}/cv`, `/{candidate_id}/cv/preview` (active consent only), `POST /search` (AI semantic search by request or OPEN posting) |
| Reports (HR only) | `/api/v1/reports`: `filters`, `ai-screening`, `funnel`, `{report_type}/export` (synchronous `.xlsx`/`.pdf` with `report.exported` audit) |
| Probation plan agent (owning DEPT_MANAGER) | `POST /api/v1/manager/probations/{id}/plan-draft` (multipart plan file, up to three reference files and a deadline; AI schedules tasks on working days; nothing stored), `POST /api/v1/manager/probations/{id}/tasks/batch` (multipart; assigns the approved tasks all or none and attaches the linked reference files to each task) |
| Interviews & responses | `GET /api/v1/interviews` (HR read-only schedule); `POST /api/v1/responses/resolve`, `POST /api/v1/responses/submit` |

HR can permanently delete DRAFT postings with `DELETE /api/v1/jobs/{id}` and the
version last read. OPEN and CLOSED postings cannot be deleted by that endpoint.
The separate worker closes expired postings and purges CLOSED postings two calendar
years after their closing day in UTC+7 (February 29 anniversaries use February 28).
Retention runs at worker startup and daily at 02:00 UTC+7. Each deletion and its
metadata-only `job.deleted` audit event commit together; system deletions have no
human actor. Criteria versions and interviewer assignments cascade only with their
posting, while individual criterion/set deletion remains protected. Foreign keys
from other workflows block deletion rather than deleting their records.
The API supplies `deletion_due_date`; the HR page shows the due day or a pending
cleanup message. See the [worker operations](../guides/local-development.md#recruitment-worker).

Authentication uses short-lived HS256 access tokens in browser memory plus
rotating opaque refresh tokens in an `HttpOnly` cookie. Sessions, refresh hashes,
password links, throttling counters, and audit events live in PostgreSQL, so
locking an account or revoking a session rejects an otherwise valid JWT. See the
[authentication decision](decisions/2026-11-15-stateful-jwt-authentication.md).

| Path under `backend/` | Responsibility and Current State |
| --- | --- |
| `src/app/api/` | Versioned router composition |
| `src/app/core/` | Settings, clock, pagination cursors, centralized exceptions, JSON logging, identity dependencies |
| `src/app/db/` | ORM Base and async session dependency |
| `src/app/modules/accounts/` | Account models, role/status rules, administration, creation, password links |
| `src/app/modules/auth/` | Passwords, JWTs, sessions, refresh rotation, CSRF, throttling, password links, resource policies |
| `src/app/modules/audit/` | Append-only allowlisted writer and Admin listing |
| `src/app/modules/recruitment/` | Job postings, criteria sets/criteria (immutable, versioned), job interviewers, expiry closing |
| `src/app/modules/departments/`, `settings/` | Departments; Admin-editable `system_settings` and holidays, read from the database on every use (no cache) |
| `src/app/modules/candidates/`, `applications/` | Validated CV upload/text extraction, encrypted storage, OTP submission with automatic talent-pool consent (`SUBMISSION_FORM`), typed AI screening, durable claims, HR review/decisions, and review reminders |
| `src/app/modules/talent_pool/` | HR-only talent-pool listing, expiry counts, active-consent CV download/preview, and the semantic search agent (CV indexing, query rewrite, pgvector search, explanations) |
| `src/app/modules/reports/` | HR-only recruitment reports (`REPEATABLE READ, READ ONLY` snapshots, non-PII SQL projections, AI screening effectiveness, recruitment funnel, audited `.xlsx`/`.pdf` exporters with bundled Liberation Sans fonts) |
| `src/app/modules/interviews/`, `core/interview_scheduler.py`, `core/response_links.py` | Interview persistence, shared scheduling and single-use response links |
| `src/app/modules/responses/`, `core/response_handler.py` | Public token-based responses, consent evidence, expiry and deferred calendar cleanup |
| `src/app/modules/job_matching/` | UC2.03 job suggestions: query rewrite, embeddings, pgvector search, explanations and the job-embedding worker step |
| `src/app/modules/notifications/` | Email templates, encrypted outbox and delivery processing |
| `src/app/integrations/email/` | Shared MIME messages, SMTP and OAuth Gmail API adapters for account and business notifications |
| `src/app/integrations/` | OpenAI-compatible screening, encrypted MinIO CV storage, CAPTCHA/antivirus, real Google Calendar/Meet and explicit development fake adapters, embedding/vector Protocols |
| `src/app/worker.py` | Posting expiry/retention, outbox delivery, CV/OTP cleanup, AI screening, review reminders, response expiry, and calendar cleanup |
| `src/app/cli.py` | First-Admin bootstrap, email-template seeding, test-email CLI, dev-account/department/holiday seeding, and auth cleanup |
| `alembic/` | Migration history (`0001`–`0017`, `application_screening`, `talent_pool_submission`): pgvector, auth/audit, jobs/criteria (`min_score`), applications/outbox, `application_scores`, interviews/response links, talent-pool consent (`SUBMISSION_FORM`), durable screening claims/results, interview results/prep/reschedule message, AI usage/budget (`0012`), HR report read indexes (`0013`), job-matching AI usage (`0014`), the talent-pool CV embedding index (`0015`), and probations (`0016`) with probation tasks and submissions (`0017`), the probation plan AI usage operation (`0019`) and the task start day (`0020`) |
| `tests/unit/`, `tests/integration/` | Rules, crypto, templates, policies, HTTP/session/concurrency tests |

[AppError](../../backend/src/app/core/exceptions.py) produces `error.code` and
`error.message` and may add safe headers such as `Retry-After`. Unexpected
exceptions are logged and return a generic 500; request validation retains
FastAPI's default 422 response.

Public response validation removes raw input and arbitrary extra-field names from
422 errors so capability tokens remain private. Response API errors and successful
responses carry private/no-store and no-referrer headers.

## AI and Storage Boundaries

Candidate intake validates real PDF/DOCX bytes, requires readable text, scans for
malware, and stores an encrypted envelope containing the CV and pending contact
details outside public paths. Successful OTP creates `SCORING` / `PENDING`
applications with a saved `criteria_set_id`. The application row is the durable
queue; no external broker is required.

The screening worker verifies the clean scan, unpacks the envelope, checks the CV
hash, and extracts bounded text in a thread. Shared extraction preserves upload
rejections and PDF page/DOCX paragraph boundaries, with an explicit truncation
flag. Only CV text reaches the Parser and Scorer; envelope contact fields remain
private and OTP-verified identity remains authoritative. Structured education,
skills, experience and certificates are cached only after strict validation.

The OpenAI-compatible adapter makes separate JSON-object Parser and Scorer calls.
Backend rules verify quoted evidence against normalized CV text, validate every
expected criterion, compute Decimal weights and recommendations, persist both
the `applications.ai_result` snapshot and `application_scores` rows, and assign
`review_due_at` using `working_deadline`. Mandatory criteria require `min_score`
(0–100) per migration `0006`; edits create a new criteria version.

Short database transactions claim due rows with `FOR UPDATE SKIP LOCKED`, a token,
lease and bounded attempt count. Document/provider work holds no database lock.
Terminal persistence rechecks token, lease and status, then atomically saves the
result, `application_scores`, `hr_note` (when `INVITE_RECOMMENDED`), `review_due_at`,
and `PENDING_HR_REVIEW` transition with one status-history event. Retryable
provider faults are rescheduled; stale workers discard results. Every terminal
outcome, including a high score or failure, enters HR review. No screening path
sends an interview invitation automatically. See
[worker operations](../guides/local-development.md#cv-screening-worker) for
settings, limits, retry delays and shutdown behavior.

[JobMatchService](../../backend/src/app/modules/job_matching/service.py)
serves anonymous job suggestions (UC2.03): the worker fills
`job_postings.embedding` (`vector(1536)`, HNSW cosine) for OPEN postings, and the
public endpoint rewrites the candidate's needs, embeds them and searches that index.
[TalentSearchService](../../backend/src/app/modules/talent_pool/search_service.py)
is the HR talent-pool search agent: the same worker step embeds consented CVs into
`cv_submissions.embedding` (from the parsed profile only, HNSW cosine, migration
`0015`), and `POST /api/v1/talent-pool/search` rewrites a request or an OPEN posting,
searches CVs whose consent is still active and explains matches to HR without sending
names or contact details to the LLM.
CVs use encrypted storage, and the email worker delivers
messages through the outbox. HR review APIs provide protected application reads
(with AI recommendations and verified evidence quotes), original CV downloads,
interview invitations and rejection. Calendar uses a configured single Google organizer;
disabled configuration fails closed and simulation requires explicit opt-in.
Interview reservation constraints enforce one active interview per application and
prevent overlapping active meetings for the same interviewer. Review reminders
deduplicate daily outbox messages under transaction-scoped locks.

Candidate responses lock the application, relevant interview/candidate and response
link before validating a fresh database decision time. Consent-state snapshots
detect changes between rendering and submission. An already-valid grant is
acknowledged with its original evidence. New consent grants and renewals write
policy evidence and token consumption in the same transaction.

Migration `0023` records event provider/calendar provenance and durable creation/cleanup
operations. Creation intent commits separately before HTTP; successful invitation links
the intent in the application transaction. Recovery locks the application before its
operation and skips active transactions, checks references, then cancels orphan events.
Failed cleanup retries with capped backoff. Calendar calls are bounded; recovery holds
its locks during deletion. Legacy cancelled rows retain the earlier flag-based sweep.
Legacy fake IDs never reach Google and simulated links are suppressed in public views.
Rescheduling creates a replacement event/Meet and queues cleanup of the previous event
atomically. The explicit organizer calendar ID protects recovery across config changes.
App-owned events carry interviewer IDs; other busy organizer events block all interviewers.
Personal calendars and Google attendee invitations are outside this integration.
Development fake mode still shares a private SQLite file between API and worker.

With `GOOGLE_CALENDAR_MCP_URL` and the organizer account's OAuth settings,
`build_google_workspace` returns `McpGoogleWorkspace` instead. It calls the tools of
Google's remote Calendar MCP server (`create_event`, `update_event`, `delete_event`,
`list_events`) over Streamable HTTP through `GoogleMcpClient`, which refreshes the
access token and declines approval prompts. Events live on the organizer's primary
calendar with the interviewer or trainee as guest. Slot suggestions read busy times
once per date range. The worker job `sync-probation-calendar` mirrors probation tasks
as all-day events, tracked by `probation_tasks.calendar_event_id` and
`calendar_synced_version` (migration `0022`).

## Frontend

[App.tsx](../../frontend/src/App.tsx) composes TanStack Query, the authentication
provider, and React Router. Route composition
([routes](../../frontend/src/routes/routes.tsx)) separates the public candidate
portal from the guarded internal workspace.

| Path under `frontend/src/` | Responsibility |
| --- | --- |
| `features/auth/` | In-memory session store, refresh coordination, activity reporting, guards, login/recovery/set-password/account pages |
| `features/admin/` | Real account administration, system configuration (`settings/`) and audit screens backed by the API |
| `features/jobs/` | HR job management (`/app/hr/jobs`) and the public job board/detail (`/api/v1/public/jobs`), both backed by the API |
| `features/candidates/` (apply form, OTP) | Real flow: CV upload → email OTP → application, via `candidates` and `applications` APIs; capability and OTP state stay in memory |
| `features/applications/` | HR application pipeline (`/app/hr/applications`), review modal (scores, AI recommendations, evidence quotes), CV download, reject, and interview invitation backed by real APIs |
| `features/hr/` | HR overview (`/app/hr`) backed by `/api/v1/applications/counts`, applications, jobs, and `/api/v1/interviews` |
| `features/interviews/` | Real HR schedule, reschedule/cancel actions, interviewer schedule and grading backed by `/api/v1/interviews` |
| `features/responses/` | Public `/r/:token` candidate response flow (interview confirm/decline/reschedule and talent-pool consent), clearing the token from the URL |
| `features/reports/` | HR reporting workspace (`/app/hr/reports`): real AI screening, recruitment funnel, probation reporting and Excel/PDF exports backed by `/api/v1/reports/*` |
| `features/probation/` | Manager and trainee probation screens on the real API: tasks, review, conclusion, the plan agent dialog (`PlanDraftDialog`) and the trainee task calendar (`ProbationCalendar`) |
| `shared/layouts/` | Candidate portal and authenticated dashboard shell |
| `shared/services/` | Typed HTTP transport with structured errors; test fixtures live separately under `src/test/` |
| `shared/components/ui/` | Reusable Input, Button, Card, Modal, Badge, Toast |
| `configs/` | Environment configuration |

Access tokens are never persisted; refresh, login, logout, and password change run
inside an origin-wide Web Locks lock, and logout propagates to other tabs. Route
guards improve navigation only — the backend remains the authority. Mounted
business screens fetch API data. Test fixtures and the unrouted WorkHandover
demonstration are not production data sources.

The real application pipeline polls every 15 seconds while visible and refetches
on focus. It distinguishes processing, unavailable results, failures and a valid
zero score. Detail shows weights, contributions, thresholds and mandatory status.
Real decision controls explain `Chức năng quyết định hồ sơ sẽ được triển khai ở
giai đoạn tiếp theo.` HR approval/rejection, Calendar/Meet, candidate result emails
and HR deadline/notification automation belong to later work.

The [HTTP client](../../frontend/src/shared/services/client.ts) uses typed `fetch`
with a configured base URL and credentialed requests. TypeScript types are not
runtime response validation. Alias `@/` maps to `src/` in TypeScript and Vite.

## Runtime and Configuration

[Compose](../../docker-compose.yml) runs PostgreSQL/pgvector, plus Mailpit (`--profile mail`)
and ClamAV (`--profile scan`) for local development. Backend/frontend run directly
during local development; their Dockerfiles support separate images behind a same-site
reverse proxy. There is no complete production setup.

| File | Purpose |
| --- | --- |
| `backend/pyproject.toml`, `backend/uv.lock` | Python dependencies, tooling, and locked versions |
| `backend/.python-version`, `backend/alembic.ini` | Python selection and Alembic configuration |
| `frontend/package.json`, `frontend/pnpm-lock.yaml` | pnpm scripts (dev, build, test, e2e), dependencies, lockfile |
| `frontend/tsconfig.json`, `frontend/vite.config.ts` | Type checking, alias, dev proxy, and build configuration |
| `frontend/vitest.config.ts`, `frontend/playwright.config.ts` | Behavioral and browser-test configuration |
| `frontend/index.html`, `frontend/nginx.conf` | HTML entry point, SPA fallback, and security headers |
| Per-application `Dockerfile` and `.dockerignore` | Image build and exclusion of local files |
| `.gitignore` | Exclusion of local secrets, dependencies, caches, and build outputs |

For execution, migrations, and browser-test setup, see the
[local development guide](../guides/local-development.md).

## AI Usage Accounting

`modules/ai_usage/` owns one shared USD budget and persistent per-attempt usage.
The common Chat Completions transport labels six operations, receives scoped
actor/source context, reserves budget before dispatch, then settles with the
admitted price snapshot through independent database transactions. API and worker
instances share PostgreSQL row locks in policy → period → call order. No
recruitment transaction is held open during provider work.

The recurring limit starts at USD 100 per company calendar month (UTC+7). Admin
prices fall back to a fixed DeepSeek Flash peak table; they are internal charges,
not invoice reconciliation. Confirmed cache reads/writes are input subsets, and
unknown cache categories receive conservative pricing. Unknown dispatched usage
becomes a provisional charge; expired unsent reservations can be released. Late
usage replaces a provisional amount idempotently in the original month.

Automatically discovered model bounds and an explicit output cap bound admission
reservations. `unverified` is the configuration default and prevents paid calls.
Usage that exceeds the declared bounds records its full charge and flags an
accounting anomaly. The Admin page exposes operational metadata and safe internal
account names only; it never exposes CVs, prompts, responses or business scores.
Budget/price edits use optimistic versions and append audit events.

Screening pauses with pending status on budget/accounting errors, preserves parsed
profiles and restores the claim attempt increment. Normal sweeps resume when
admission becomes possible. A separate recovery job finalizes expired accounting
leases without interrupting other worker jobs. See
[operational guidance](../guides/local-development.md#ai-usage-and-budget).

Model capabilities are discovered lazily from the configured provider/proxy model
list, cached per process and displayed read-only to Admin. Limits are not mutable
settings or env options. A configured provider lacking usable bounds stays
unavailable for admission; the direct DeepSeek catalog is the documented fallback.
HR can explicitly requeue a failed AI screening from the review dialog with an
optimistic version. The guarded, audited transition reuses the worker claim and
metering path and preserves existing notes and review deadlines.
