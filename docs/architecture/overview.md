# Architecture Overview

HR_Chan is a hiring and onboarding application, organized as a monorepo with a
FastAPI backend and React frontend. Authentication, account administration, and
audit, job postings with versioned scoring criteria, candidate upload/OTP,
background CV screening, and HR application read APIs are implemented. Hiring
decisions, interview scheduling, and later recruitment workflows remain deferred. See
[backend](../engineering/conventions/backend.md),
[frontend](../engineering/conventions/frontend.md), and the
[authentication guide](../guides/authentication.md) for implementation rules and
operational detail.

## Backend

The backend is a feature-based modular monolith. The
[application factory](../../backend/src/app/main.py) configures credentialed CORS
for explicit origins, centralized errors, logging, API routing, and an async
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
| Authentication | `/api/v1/auth`: login, csrf, refresh, logout, me, activity, password change/recovery/complete |
| Administration | `/api/v1/accounts`: list, create, replace roles, lock, unlock, disable, resend invitation |
| Audit | `GET /api/v1/audit-events` — read-only, metadata-only, cursor paginated |
| Job postings (HR only) | `/api/v1/jobs`: list, create, detail, update, publish, close, save criteria, criteria versions; `GET /api/v1/interviewers`, `GET /api/v1/departments` |
| Candidate intake (public) | `/api/v1/public/jobs`: list/detail; `POST /api/v1/candidates/submissions`: validated CV upload; `POST /api/v1/applications/otp` and `POST /api/v1/applications`: email proof and application creation |
| Application review (HR only) | `GET /api/v1/applications` and `GET /api/v1/applications/{application_id}`: search, grouped counts, pagination, saved recommendations and evidence |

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
| `src/app/modules/departments/`, `settings/` | Read-only department reference data; `system_settings` parameters |
| `src/app/modules/candidates/` | CV validation/extraction, encrypted submission envelopes, capabilities, temporary-upload cleanup |
| `src/app/modules/applications/` | Candidate OTP/submission, immutable criteria capture, typed screening contracts/rules, durable claims, processing, HR read APIs |
| `src/app/modules/recommendations/` | Deferred cross-job recommendation scaffold |
| `src/app/modules/notifications/` | Email templates, encrypted outbox and delivery processing |
| `src/app/integrations/email/` | SMTP adapter for account messages and candidate OTP delivery |
| `src/app/integrations/` | OpenAI-compatible structured screening adapter, encrypted local CV storage, CAPTCHA/antivirus adapters; embedding/vector Protocols remain unused |
| `src/app/worker.py` | Posting expiry/retention, email delivery, CV/OTP cleanup and screening scheduler |
| `src/app/cli.py` | First-Admin bootstrap, development accounts, template seeding and bounded auth-record cleanup |
| `alembic/` | Additive schema history for auth, recruitment, candidate applications and screening; `application_screening` adds criterion thresholds and application result/claim fields |
| `tests/unit/`, `tests/integration/` | Rules, crypto, templates, policies, HTTP/session/concurrency tests |

[AppError](../../backend/src/app/core/exceptions.py) produces `error.code` and
`error.message` and may add safe headers such as `Retry-After`. Unexpected
exceptions are logged and return a generic 500; request validation retains
FastAPI's default 422 response.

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
expected criterion, and compute Decimal weights and recommendations. The saved
result snapshots the application's criteria version, aggregate job threshold,
criterion thresholds, explanations and evidence. `criteria.threshold` is nullable
`NUMERIC(5,2)` in 0–100; edits create a new criteria version. Existing nulls stay
undetermined, including for mandatory criteria, and require HR assessment.

Short database transactions claim due rows with `FOR UPDATE SKIP LOCKED`, a token,
lease and bounded attempt count. Document/provider work holds no database lock.
Terminal persistence rechecks token, lease and status, then atomically saves the
result and `PENDING_HR_REVIEW` transition with one status-history event. Retryable
provider faults are rescheduled; stale workers discard results. Every terminal
outcome, including a high score or failure, enters HR review. No screening path
sends an interview invitation. See [worker operations](../guides/local-development.md#cv-screening-worker)
for settings, limits, retry delays and shutdown behavior.

HR GET endpoints require an authenticated employee with the HR role; Admin and
other roles are denied. List counts/rows and detail use consistent snapshots and
read saved results without a live LLM. Raw text, parsed profiles, storage keys,
claims and credentials are absent from responses. Old terminal applications
without a result remain unchanged and display AI detail unavailable.

[RecommendationService](../../backend/src/app/modules/recommendations/service.py)
still holds Protocol clients for deferred cross-job recommendations. Embedding,
retrieval and ranking choices remain undecided. `job_postings.embedding`
(`vector(1536)`, HNSW cosine) exists but is not populated by screening.

## Frontend

[App.tsx](../../frontend/src/App.tsx) composes TanStack Query, the authentication
provider, and React Router. Route composition
([routes](../../frontend/src/routes/routes.tsx)) separates the public candidate
portal from the guarded internal workspace.

| Path under `frontend/src/` | Responsibility |
| --- | --- |
| `features/auth/` | In-memory session store, refresh coordination, activity reporting, guards, login/recovery/set-password/account pages |
| `features/admin/` | Real account administration and audit screens backed by the API |
| `features/jobs/` | HR job management (`/app/hr/jobs`) and the public job board/detail (`/api/v1/public/jobs`), both backed by the API |
| `features/candidates/` (apply form, OTP) | Real flow: CV upload → email OTP → application, via `candidates` and `applications` APIs; capability and OTP state stay in memory |
| `features/applications/` | Real HR pipeline and saved detail at `/app/hr/applications`; server search/filter/pagination, recommendations, verified quotes and disabled decision controls |
| `features/interviews/`, `probation/`, `reports/`, `hr/` | Demonstration screens backed by bundled mock data; interviewer review retains explicit demo mode |
| `shared/layouts/` | Candidate portal and authenticated dashboard shell |
| `shared/services/` | Typed HTTP transport with structured errors, plus the mock store for demonstration data |
| `shared/components/ui/` | Reusable Input, Button, Card, Modal, Badge, Toast |
| `configs/` | Environment configuration |

Access tokens are never persisted; refresh, login, logout, and password change run
inside an origin-wide Web Locks lock, and logout propagates to other tabs. Route
guards improve navigation only — the backend remains the authority. Mock business
datasets are demonstration data, not confidential data protected by backend
policies, and must not be described as such.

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

[Compose](../../docker-compose.yml) runs PostgreSQL/pgvector, plus Mailpit under an
optional development profile. Backend/frontend run directly during local
development; their Dockerfiles support separate images behind a same-site reverse
proxy. There is no complete production setup.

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
