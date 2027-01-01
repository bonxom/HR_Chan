# Local Development

Follow the root [quick start](../../README.md#quick-start) for prerequisites,
environment files, dependency installation, service startup, and local URLs.
Use the pnpm version pinned in `frontend/package.json`. With Corepack available,
run `corepack enable` and `corepack install` from `frontend/` before installation.

Commands below run from the repository root unless specified otherwise.
Use `uv sync` or `pnpm install` when intentionally updating dependencies and retain
the corresponding lockfile changes.

## Ports and Environment

If port 5432 is occupied, leave the existing service running and use:

```sh
POSTGRES_PORT=55432 docker compose up -d --wait db
```

Update the port in `backend/.env` accordingly. For the default local-only credentials:

```dotenv
DATABASE_URL=postgresql+asyncpg://hr_chan:local_dev_only@127.0.0.1:55432/hr_chan
```

An optional root `.env` can persist `POSTGRES_PORT=55432`. If you change
`POSTGRES_PASSWORD`, match the backend connection URL. Changing Compose variables
does not reset the password stored in an existing database volume.

| File | Configuration |
| --- | --- |
| Root `.env` (optional) | Compose port/password overrides |
| `backend/.env` | API/database/auth, SMTP/outbox, private CV storage, CAPTCHA/scanner, backend LLM credentials and screening worker settings |
| `frontend/.env` | `VITE_API_BASE_URL`; leave empty to use the same-origin dev proxy |
| `.env.example` files | Safe setup examples, never real secrets |

`CORS_ORIGINS` and `TRUSTED_ORIGINS` are JSON arrays, for example
`["http://localhost:5173"]`. Frontend `VITE_*` values are embedded in browser
assets and are public. Never copy real environment contents into Git,
documentation, or logs.

## Authentication Configuration

Credential endpoints fail closed until these are set in `backend/.env`; `/health`
stays available:

```sh
cd backend
printf 'JWT_SECRET=%s\nLIMITER_SECRET=%s\n' \
  "$(openssl rand -base64 48)" "$(openssl rand -base64 48)" >> .env
```

The API reads `backend/.env` regardless of the current working directory, and only
re-reads it when the process restarts. Set `FRONTEND_URL=http://localhost:5173` and
keep `COOKIE_SECURE=false` only for local HTTP. See the [authentication guide](../guides/authentication.md) for the
full setting list, role/status rules, and CSRF/origin behavior.

### Local email mailbox

Development captures account emails and candidate OTPs with Mailpit:

```sh
docker compose --profile mail up -d
```

| Port | Purpose |
| --- | --- |
| `127.0.0.1:1025` | SMTP capture (`SMTP_HOST=localhost`, `SMTP_PORT=1025`) |
| `127.0.0.1:8025` | Mailpit web UI |

Override `MAILPIT_SMTP_PORT`/`MAILPIT_UI_PORT` if those ports are taken. The
profile does not change the database service or its volume.

### Candidate applications and email outbox

Account emails and application OTPs go through the `email_outbox` table. Start things in
this order: migrate → seed templates → API + worker + Mailpit + scanner.

```sh
cd backend
uv run alembic upgrade head
uv run python -m app.cli seed-email-templates   # idempotent; edited templates are kept
docker compose --profile mail --profile scan up -d   # Mailpit and ClamAV (loopback only)
uv run uvicorn app.main:app --reload                 # API
uv run python -m app.worker                          # separate terminal: mail, cleanup, screening
```

Seed templates **before** the first `bootstrap-admin` or invitation: queued mail needs its
template. Account mail is `queued` (delivered by the worker, up to four attempts five minutes
apart); the OTP email is sent immediately by the API. Without a running worker, invitations stay
queued. The API and worker commands are long-running processes; start each in its
own terminal with the same database, storage directory and encryption keys.

The application worker also scores submitted CVs with the development AI adapter.
Run it with the same CV storage directory and encryption key as the API. A submitted
application starts in `SCORING`. The worker reads the criteria version saved at
submission, stores the scores and weights, and sets the HR review deadline. The HR
note “Đạt ngưỡng – cần mời thủ công” identifies an application that meets both the
weighted threshold and every mandatory floor.

Migration 0006 assigns a floor of 50 to existing mandatory criteria, including
historical versions. HR supplies the floor explicitly when saving a new mandatory
criterion. Scores equal to the floor pass.

| Setting | Purpose |
| --- | --- |
| `EMAIL_PROVIDER=smtp`, `SMTP_*` | Real delivery. `fake` is simulation only: OTP requests then return 503 and nothing is sent |
| `OUTBOX_ENCRYPTION_KEY` | Encrypts secret values (links) while a mail is queued |
| `MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`, `MINIO_SECRET_KEY`, `MINIO_BUCKET`, `MINIO_SECURE`, `CV_ENCRYPTION_KEY` | Encrypted MinIO CV object store (app-layer AES-256-GCM `HRCV1`); missing config fails closed |
| `SUBMISSION_TOKEN_SECRET`, `OTP_SECRET` | Sign upload capabilities and hash OTPs |
| `TURNSTILE_SECRET_KEY` (+ `TURNSTILE_EXPECTED_HOSTNAME`) | Server-side CAPTCHA check; missing config fails closed |
| `CLAMAV_HOST`/`CLAMAV_PORT` | Virus scan of every CV before it is stored |
| `VITE_TURNSTILE_SITE_KEY` (frontend) | Public site key for the apply form |

Use independent random values for every key (for example
`python -c "import secrets; print(secrets.token_urlsafe(32))"`); losing `CV_ENCRYPTION_KEY`
makes stored CVs unreadable, and rotating it needs a re-encryption plan. Never commit them.
Cloudflare publishes test keys for local/E2E only (site key `1x00000000000000000000AA`,
secret `1x0000000000000000000000000000000AA`; siteverify reports hostname `example.com`, so
set `TURNSTILE_EXPECTED_HOSTNAME=example.com` and leave the action unset). They exercise the
integration but do not prove production CAPTCHA, which needs a real site's keys.

For Gmail SMTP use port 587 with STARTTLS and an App Password (needs 2-step verification and
may be blocked by account policy). Personal Gmail is limited to about 500 emails per day
(see Google's [sending limits](https://support.google.com/mail/answer/22839) and
[App Passwords](https://support.google.com/accounts/answer/185833)); send only to
recipients you control.

### HR application review

After migration 0007, seed email templates again to insert the interview invitation,
thank-you and overdue-review templates. Set PUBLIC_BASE_URL to the candidate-facing
origin. Interview email contains a single-use URL opening the public response page.

The existing seed-dev-accounts command also ensures a Demo Recruitment department
and a sample 2027-01-01 holiday. Its HR and interviewer are separate accounts,
alongside the manager persona. Repeated execution preserves existing accounts.

The protected API supports list, detail, CV download, suggested interview slots,
invitation and rejection under /api/applications. The versioned review routes are
also available under /api/v1/applications. Authenticate as an employee with HR.
Use the version from the application response for invitation and rejection.

Calendar is disabled by default. For real events, apply reviewed migrations through `0025`,
set `CALENDAR_PROVIDER=google`, provide Google OAuth credentials with `calendar.events`
and set `GOOGLE_CALENDAR_ID` to the explicit primary calendar ID (normally the organizer
email, not `primary`). See the [activation guide](../EMAIL_DEMO_SETUP.md).
For isolated development only, `CALENDAR_PROVIDER=fake` enables the local simulator;
fake Meet links are suppressed in interview/response views. Tests inject isolated adapters.
The interview length (default 60
minutes) is a system setting at `/app/admin/settings`; `INTERVIEW_DURATION_MINUTES`
in an existing `backend/.env` no longer has any effect. HR supplies a timezone-aware start time. The server validates the
whole meeting against configured working hours, holidays, response deadlines and
existing appointments. Suggested starts advance in 30-minute steps. Business
calendar calculations and email times use Asia/Ho_Chi_Minh.

An invitation queues email and changes the application to INTERVIEW_INVITED.
Rejection queues a thank-you email with a talent-pool consent link. The worker
queues one overdue-review digest per active HR account per working day after
opening time.

### Candidate response links

Migrate to 0008 and seed email templates before exercising response links. The
public page at /r/{token} calls POST /api/v1/responses/resolve and /submit.
Opening a link reads its state. Explicit submission consumes it atomically with
the decision, audit and queued notifications.

The page captures its token before the router starts and replaces the visible URL
with /r. Refreshing that URL asks the candidate to reopen the email. Before the
original deadline, reopening a used link shows only its recorded outcome and time.
Submit retries require an explicit click. A 409 refreshes changed consent state
before another confirmation. Valid consent keeps its original policy and expiry.

In explicit fake mode, API and worker share FAKE_GOOGLE_DB_PATH, defaulting to
backend/.local/fake-google.sqlite3. Relative configured paths resolve against
backend. This file belongs to the development calendar adapter. Application data
uses PostgreSQL. Keep the file private and out of Git. Unknown event IDs from an
older process-local fake remain flagged for HR review.

### Real Google Calendar (MCP)

Set `CALENDAR_PROVIDER=mcp` to select MCP explicitly. A complete existing MCP
configuration without CALENDAR_PROVIDER also selects MCP; otherwise Calendar is
disabled by default. To create real events
with Google Meet links, one organizer Google account owns every event and invites the
interviewer or trainee as a guest:

1. In a Google Cloud project, enable the Google Calendar API
   (`calendar-json.googleapis.com`) and the Calendar MCP API
   (`calendarmcp.googleapis.com`), and configure the OAuth consent screen.
2. Create an OAuth client (Desktop app) with **Use this client for an AI-powered
   agent** selected; Google rejects tokens from clients without it.
3. Put `GOOGLE_OAUTH_CLIENT_ID` and `GOOGLE_OAUTH_CLIENT_SECRET` in `backend/.env`,
   run `uv run python -m app.cli google-authorize` from `backend/`, sign in as the
   organizer account and copy the printed `refresh_token` into
   `GOOGLE_OAUTH_REFRESH_TOKEN`. The command never stores the token itself.
4. Set `GOOGLE_CALENDAR_MCP_URL=https://calendarmcp.googleapis.com/mcp/v1` and
   restart the API and worker. Setting only some of the four values stops startup.
5. Each interviewer shares their calendar with the organizer account (at least
   "See only free/busy"); otherwise slot checks answer 503 `calendar_unavailable`.

Events are created with notifications off, because the app sends its own email.
Candidates are never added as guests and no candidate data goes to Google. The
worker mirrors every task of an ongoing probation as an all-day event on the
trainee's calendar every 60 seconds; deleted tasks and concluded probations have
their events removed. Calendar outages never block task actions.

The worker expires unused links and retries flagged calendar cancellations every
60 seconds and at startup. Google cancellation occurs after the decision commits.
The needs_manual_calendar_fix flag remains set until that exact event is confirmed
cancelled. A failed event does not prevent later events from being attempted.
The legacy flag-based sweeps finish a finite ID range before starting a new pass.
Real Google cleanup uses durable operation rows with a next-attempt time and capped
backoff. A 404/410 deletion is accepted only after confirming access to that calendar,
so loss of calendar permissions cannot masquerade as successful cleanup.
SMTP can redeliver after a lost acknowledgement.

Talent-pool policies have a dedicated TALENT_POOL_POLICY_VERSION, initially
talent-pool-v1. Their immutable text registry is separate from CV-processing
consent. A new grant stores the accepted text, version, duration and dates in
hidden audit evidence. Retention uses calendar months in Asia/Ho_Chi_Minh.

The supplied Nginx configuration suppresses access/error logging for response-link
entry paths and sends no-store/no-referrer headers. Apply equivalent redaction at
any upstream proxy or monitoring service. Browser history replacement cannot erase
an initial request already recorded elsewhere. Candidate data and raw request
bodies must stay out of monitoring breadcrumbs. Consent withdrawal remains outside
this flow. Google creation intents and orphan cleanup persist in `calendar_operations`;
recovery checks application locks and event references before deleting anything.

### First Admin and cleanup

```sh
cd backend
uv run python -m app.cli bootstrap-admin \
  --email admin@sis.hust.edu.vn \
  --name 'Initial Administrator'
uv run python -m app.cli cleanup-auth --batch-size 500
DEV_SEED_ENABLED=true uv run python -m app.cli seed-dev-accounts
```

Bootstrap refuses to run when any Admin exists and never accepts a password
argument; run the worker, then read the invitation from Mailpit and open the `/set-password` link.
`seed-dev-accounts` creates the `dev.*` personas behind the login page's
one-click buttons; it requires `DEV_SEED_ENABLED=true` and must never run against
real account data. The buttons themselves use `POST /auth/dev-login`, enabled by
`DEV_LOGIN_ENABLED=true`; it skips the password for the fixed personas but keeps
status checks, sessions, and audit. Both flags are development-only and must stay
`false` wherever real accounts exist.
Both commands need the authentication settings above. `cleanup-auth` is an
operator action; no scheduler is bundled.

## Migrations

Follow [database conventions](../engineering/conventions/database.md). First
verify the exact target configured by `DATABASE_URL` without exposing credentials.
From `backend/`, inspect history and schema state:

```sh
uv run alembic current
uv run alembic history
uv run alembic check
```

These commands require the appropriate database/configuration; `check` may report
schema differences that need investigation. Review migration files before applying
them. Only after confirming the target and intended changes:

```sh
uv run alembic upgrade head
```

For an approved schema change, import the intended ORM models in `alembic/env.py`,
then generate a new migration from `backend/`:

```sh
uv run alembic revision --autogenerate -m "describe schema change"
```

Inspect the generated operations before applying them. Do not rewrite shared
history. `0001` only enables `vector`; `0002` adds the account, session, refresh,
password-link, limiter, and audit tables; `0003`–`0008` add recruitment/criteria
(`min_score`), applications/outbox, `application_scores`, interviews/response
links, and talent-pool consent. The additive `application_screening` revision
follows `0008`, adding `applications` screening result/attempt/lease fields (`ai_result`,
`ai_attempt_count`, `ai_next_attempt_at`, `ai_claim_token`, `ai_claim_expires_at`).
Old terminal applications retain their state and nullable AI result, while old
`SCORING` / `PENDING` rows become eligible through defaults. Criteria edits
create new immutable criteria versions, never backfill historical values.
Review the current migration graph and SQL before applying this revision to a
verified database; keep the API and worker on the same schema/version.
Older databases may still contain a
`jobs` table from a previous scaffold. Never apply an autogenerated drop or reset a
volume merely to match the current scaffold. Use a separate new database for a
clean start.

## Verification and Test Database

Use the authoritative commands in [testing conventions](../engineering/conventions/testing.md).
Default API tests do not require a database; pgvector, authentication, recruitment
and screening database suites skip without `TEST_DATABASE_URL`. Skipped screening
schema/claim/processing/concurrency tests leave durable worker behavior unverified.
Unit screening tests use injected fakes and HTTPX MockTransport without real
provider credentials or network requests.

To prepare a dedicated test database once, with the default local Compose user:

```sh
docker compose exec db createdb -U hr_chan hr_chan_test
```

Review the migration and confirm that the following URLs point to that test
database before running from `backend/`. Adjust the port and local credentials
to match your environment; these examples use only the default local password.

```sh
DATABASE_URL=postgresql+asyncpg://hr_chan:local_dev_only@127.0.0.1:5432/hr_chan_test uv run alembic upgrade head
TEST_DATABASE_URL=postgresql+asyncpg://hr_chan:local_dev_only@127.0.0.1:5432/hr_chan_test uv run pytest
```

Use `127.0.0.1`, not `localhost`, in database URLs. On Windows, `localhost` tries
IPv6 `::1` first. Docker publishes the port only on IPv4, so every new connection
waits about 2 seconds before falling back. That slows the app and the suite, and it
makes deadline tests such as `test_screening_persistence_deadlines.py` fail
intermittently.

Do not point database tests at the application database. The test engine refuses
to run when `TEST_DATABASE_URL` equals the configured application database.

### Browser tests

`pnpm test:e2e` runs Playwright against a real backend. Prepare a separate database
for browser tests and start the stack yourself:

```sh
cd backend
DATABASE_URL=postgresql+asyncpg://hr_chan:local_dev_only@127.0.0.1:5432/hr_chan_e2e uv run alembic upgrade head
DATABASE_URL=... JWT_SECRET=... LIMITER_SECRET=... \
  SMTP_HOST=localhost SMTP_PORT=1025 FRONTEND_URL=http://localhost:5173 \
  uv run uvicorn app.main:app --reload
```

From `frontend/`, export the matching settings for the test run
(`E2E_PSQL_URL`, `E2E_DATABASE_URL`, `E2E_JWT_SECRET`, `E2E_LIMITER_SECRET`,
`E2E_API_URL`, `E2E_BASE_URL`) exactly as documented in the
[authentication guide](../guides/authentication.md#verification), then run:

```sh
pnpm test:e2e
```

Browser tests also need `E2E_OUTBOX_ENCRYPTION_KEY` (and the API/worker must use the same
`OUTBOX_ENCRYPTION_KEY`, SMTP to Mailpit, CV storage and keys, ClamAV, and Turnstile test
keys). Global setup seeds email templates and reference data, bootstraps the admin, and
starts the outbox worker itself (stopped at teardown). The Vite server needs
`VITE_TURNSTILE_SITE_KEY` set to the test site key. `applications.spec.ts` turns trace,
video and screenshots off because they would record the typed OTP.

The screening browser regression can route saved HR list/detail responses to
check the real pipeline UI, recommendations, evidence and disabled decisions.
That verifies browser behavior separately from a full-stack screening smoke.
For the latter, use a dedicated migrated database, real encrypted CV intake/OTP,
the worker and an injected scripted provider; confirm that the worker's saved
result is returned by HR GETs and displayed in the browser. Record those results
separately from request stubbing. A live-provider smoke with real credentials is
an additional explicitly configured check, not a unit-test prerequisite.

Set `E2E_EXPECTED_DATABASE` to the dedicated test database name (for example,
`hr_chan_e2e`). Both database URLs and `SELECT current_database()` must match it;
the helper refuses the default `hr_chan` application database before resetting data.
If `psql` is unavailable locally, `E2E_PSQL_CONTAINER` can name the project's running
PostgreSQL container. `E2E_PYTHON` optionally selects an existing backend Python
environment instead of `uv run`. On a shared Mailpit, set `E2E_MAIL_AFTER` to the run's
start time in ISO format so earlier runs' invitation emails are ignored.

Global setup truncates `accounts` on the dedicated browser-test database, so never
point `E2E_PSQL_URL` at an application database. If ports 8000/5173 are taken by
other services, run the browser-test backend and Vite dev server on free ports and
set `E2E_API_URL`, `E2E_BASE_URL`, `E2E_DEV_COMMAND`, and `VITE_PROXY_TARGET`
accordingly.

To inspect a frontend production build locally, run `pnpm run preview` from
`frontend/` after building.

## Docker Images

Compose starts the database and the optional Mailpit profile. Build application
images separately:

```sh
docker build -t hr-chan-backend:local backend
docker build --build-arg VITE_API_BASE_URL= -t hr-chan-frontend:local frontend
docker run --rm -p 8080:8080 hr-chan-frontend:local
```

Both application images use non-root users. The frontend serves on port 8080
and falls back to `index.html` for SPA routes. Authentication cookies are
same-origin: serve the SPA and `/api` from one origin (reverse proxy), or add the
frontend origin to `CORS_ORIGINS` and `TRUSTED_ORIGINS` when previewing
cross-origin on another port.

The backend database address must be reachable from its container; `localhost`
inside a container does not refer to the host. Replace these placeholder values:

```sh
docker run --rm --env-file backend/.env -e DATABASE_URL='postgresql+asyncpg://USER:PASSWORD@DATABASE_HOST:5432/DATABASE_NAME' -p 8000:8000 hr-chan-backend:local
```

Run reviewed migrations as a separate deployment step with an account authorized
to enable `vector`. Set authentication secrets and SMTP explicitly, enable
`COOKIE_SECURE`, and terminate TLS before production use. Run the worker separately
with the same private storage/keys and provider settings. HR decisions, scheduling,
and downstream workflows still need implementation.

Stop the local database while retaining its volume:

```sh
docker compose stop db
```

## Recruitment Worker

After reviewing migration `0004` and verifying the target database, apply migrations
separately with `uv run alembic upgrade head`. The migration changes foreign-key and
trigger rules; it does not delete existing postings. Back up retained application
data before enabling permanent deletion.

Run the worker as a separate long-running process from `backend/`:

```sh
uv run python -m app.worker
```

It closes expired OPEN postings at startup and every `JOB_EXPIRY_INTERVAL_SECONDS`
(default 60 seconds). Independently, retention runs at startup and daily at 02:00
UTC+7, permanently deleting CLOSED postings whose closing day was two calendar
years ago. A February 29 anniversary falls on February 28 in a non-leap year.
Starting this worker against an existing database therefore immediately applies
that retention policy to already eligible postings; downtime is caught up at startup.

HR can permanently delete DRAFT postings with confirmation. CLOSED postings are
removed only by retention, not the manual API. Each posting, its criteria history,
and its interviewer assignments are removed together with a `job.deleted` audit
event. Earlier audit events remain. References from other workflows block deletion;
their data is not cascaded. Failed postings are logged safely and retried on the
next sweep, without stopping cleanup of other eligible postings.

Keep both API and worker on the same reviewed schema/version. The API does not
start cleanup tasks or apply migrations. The HR list displays the backend-provided
due date and reports pending cleanup while an eligible posting still exists; this
does not prove that a worker is currently running. Deletion has no application undo.

## CV Screening Worker

The same `uv run python -m app.worker` process registers
`screen-cv-applications`, runs screening at startup and then polls for due
`SCORING` / `PENDING` applications. The API does not run this job. Keep the worker
running alongside email delivery and cleanup; starting it also activates the
posting retention policy described above.

Set these backend-only values in `backend/.env`, then restart the worker:

```dotenv
BASE_URL=
API_KEY=
MODEL=
SCREENING_INTERVAL_SECONDS=15
SCREENING_BATCH_SIZE=5
LLM_TIMEOUT_SECONDS=10
```

Fill `BASE_URL`, `API_KEY` and `MODEL` with a provider supporting Chat Completions
JSON-object output. `BASE_URL` is an absolute HTTP(S) API root without embedded
credentials, query or fragment; for example `https://provider.example/v1`.
The adapter preserves that `/v1` prefix and posts to
`{BASE_URL}/chat/completions` with bearer authentication, the configured model,
`stream=false` and `response_format={"type":"json_object"}`. Parser and Scorer
are separate calls sharing this configuration. Keep credentials in backend
environment files only, never in `VITE_*`, URLs, logs or Git.

Blank or missing provider values leave the adapter unconfigured. API startup,
health, documentation, intake/OTP and saved HR reads remain available. When the
worker claims an application without an adapter, it completes in HR review with
`ai_status=FAILED`, a null total, `REVIEW_REQUIRED` and `llm_not_configured`.
Applications remain queued until a worker runs; missing configuration is not an
instruction to wait indefinitely once claimed.

| Limit | Default or fixed bound |
| --- | --- |
| Screening interval | `SCREENING_INTERVAL_SECONDS=15`, positive seconds |
| Batch size | `SCREENING_BATCH_SIZE=5`, positive applications processed sequentially per sweep |
| Provider request timeout | `LLM_TIMEOUT_SECONDS=10`, positive and at most 1800 seconds |
| Overall attempt | 60 seconds by default (scales to `2 * LLM_TIMEOUT_SECONDS + 10` when `> 10`), with the last 10 seconds reserved for writes |
| Claim lease | 180 seconds by default (scales above the attempt budget when `LLM_TIMEOUT_SECONDS > 10`) |
| Processing attempts | At most 3; retries delayed 30 then 120 seconds |
| AI input | At most 60,000 extracted characters; any extraction truncation also fails |
| Document reader | 5 MiB input; at most 50 PDF pages; 200,000 text characters, with a truncation flag on reaching the cap |
| Provider response | At most 1 MiB; oversized output is `invalid_ai_output` |

The worker uses the MinIO bucket (`MINIO_*`) and `CV_ENCRYPTION_KEY` shared with intake. It
requires a clean scan, decrypts/unpacks the stored envelope, checks the CV hash
and runs shared safe extraction in a thread. Only CV text goes to AI; pending
contact fields stay out of prompts and verified identity remains authoritative.
ZIP directory/member/ratio and secure XML limits remain enforced. Cancellation of
the awaiting task does not remove the synchronous reader's resource bounds.

Each sweep claims one row immediately before processing, using a UUID token and
`FOR UPDATE SKIP LOCKED`. Provider calls run outside database transactions. The
job uses `max_instances=1` per process; database claims coordinate separate worker
processes. Completion/retry rechecks the token, unexpired lease and application
statuses under a short lock. Stale results are discarded. Expired leases consume
their attempt; an expired third attempt terminates without a fourth provider call.
Valid parsed profiles survive Scorer failures and are reused where possible.
The 60-second attempt deadline includes persistence, reserving its last 10 seconds
for writes. A write timeout rolls back and leaves the durable lease recoverable.
Lease expiry is rechecked after acquiring the row lock, and retry delays start
from the time that lock is obtained.

Retry transport failures, request/overall timeouts, HTTP 408/429 and HTTP 5xx.
Rescheduling releases the claim and retains `SCORING` / `PENDING`. Permanent HTTP
errors, invalid JSON/schema/evidence and CV/configuration failures finish
immediately. Shutdown stops new claims, drains the current bounded attempt,
closes the shared HTTP client and then disposes the database engine.

| Terminal outcome | Stored AI status and result |
| --- | --- |
| Complete valid score | `SCORED`, Decimal total and saved recommendation/criterion evidence |
| Valid score with a missing mandatory `min_score` (defensive guard) | `SCORED`, valid total, `REVIEW_REQUIRED`, `mandatory_threshold_missing` |
| Missing/invalid criteria or invalid AI schema/evidence | `NEEDS_REVIEW`, null total, `REVIEW_REQUIRED`; `criteria_unavailable`, `criteria_invalid`, `invalid_ai_output` or `unverified_evidence` |
| Missing/tampered/unreadable/too-long CV or unavailable storage | `FAILED`, null total, `REVIEW_REQUIRED`; `cv_unavailable`, `cv_unreadable` or `cv_too_long` |
| Missing AI configuration or permanent provider rejection | `FAILED`, null total, `REVIEW_REQUIRED`; `llm_not_configured` or `provider_rejected` |
| Retry budget exhausted, including an expired third lease | `FAILED`, null total, `REVIEW_REQUIRED`, `attempts_exhausted` |

`provider_unavailable` identifies transient provider faults; these retry while
budget remains. Persisted reasons are allowlisted codes, never exception messages.
Every terminal outcome atomically saves its result (plus `application_scores`,
`hr_note` when `INVITE_RECOMMENDED`, and `review_due_at` via `working_deadline`)
and moves the application to `PENDING_HR_REVIEW`, increments its version, clears
the claim and records one status-history transition. Claims alone do not increment
the visible version. Screening itself never sends an invitation, rejects a
candidate, or creates Calendar/Meet events automatically.

Configure mandatory criterion floors (`Điểm sàn`) in the HR criteria editor
(0–100, required when `is_mandatory` is checked and omitted otherwise). Criteria
are saved in immutable versions, and screening uses the application's captured
version even after job edits/closure. The aggregate `auto_invite_threshold` is
exposed in review as `job_threshold`; its name does not enable automatic
invitation. Recommendation rules are described in
[candidate screening](../business/candidate-application.md#uc208-score-a-cv).

Employee-HR accounts use `/app/hr/applications` backed by `GET /api/v1/applications`,
`GET /api/v1/applications/counts`, `GET /api/v1/applications/{application_id}`,
CV download, rejection, interview slots, and invitation endpoints. Admin and
other roles receive 403. Detail reads saved scores, recommendations, and verified
evidence quotes without a live provider; the interviewer's separate review
remains a demo.
Old terminal rows without AI results are not retroactively scored. Old pending
rows are eligible after migration, and incompatible profile caches are reparsed.

Logs may contain IDs, counts, safe outcome codes and exception types. Keep CV text,
prompts, profiles, quotes, provider bodies, contacts, URLs and API keys outside
logs and audit metadata. Use synthetic documents and injected providers for
verification; document database/browser skips instead of treating them as success.

## AI Usage and Budget

Apply the reviewed additive migration `0012` through the normal verified-database
migration procedure, then restart API and worker together. It seeds an empty
accounting ledger and a recurring USD 100 limit; it does not reconstruct past spend.
Admin opens `/app/admin/ai-usage` to inspect calls, token/cache totals, known costs,
provisional costs, reservations, filters and immutable applied price snapshots.
Employees cannot read these APIs or prices.

The initial internal rates per 1,000,000 tokens are USD 0.30 ordinary input,
0.006 cached input, 0.30 cache-write input and 1.20 output. Admin can edit the default
or an exact provider/model override; a model without an override uses the default.
These fixed rates do not follow provider peak hours or invoices. Changing a rate
affects new admissions only. A budget edit changes the current and recurring
limit; a decrease below existing charges and reservations is rejected.

Model bounds are read automatically from the configured endpoint's authenticated
`GET /models`. The model ID must match exactly. Supported metadata includes
`context_length` / `context_window`, proxy `capabilities.contextWindow` and
`capabilities.maxOutput`, and OpenRouter-style `top_provider` output limits.
Counts must be positive integers; conflicting or invalid metadata blocks calls.
The direct DeepSeek Flash endpoint also has a built-in catalog matching its
published text contract when its model list omits bounds.

Admin sees model context/output maxima, the input ceiling used for reservations,
the effective output cap, its parameter, source, checked time and readiness reason
in a read-only panel. Only the existing budget and price controls are editable.
The application caps output at 16,384 tokens or the model's lower declared maximum,
and selects the supported Chat Completions output parameter automatically.
Metadata lookups are bounded to five seconds and one MiB, cached for 60 seconds
(five seconds after failure), and never issue a paid completion to inspect limits.
API and worker refresh independently before admission without restarting. Startup
and health checks do not require a reachable model endpoint. Only `BASE_URL`,
`API_KEY` and `MODEL` choose the integration; the former `LLM_BUDGET_*` variables
are ignored. Provider URLs and credentials are never exposed in Admin usage data.

Admission reserves against the whole input ceiling and maximum output, assuming
no cache discount. At initial rates, a 1,000,000-token input ceiling and
16,384-token output cap reserve USD 0.3196608 per call. The direct catalog ceiling
of 1,048,576 reserves USD 0.3342336. A smaller positive available balance can therefore be insufficient for a new call.
Known usage releases the unused amount. Timeout, cancellation, malformed/missing
usage or an interrupted dispatched call retains a provisional upper-bound charge;
this is shown separately and still consumes the budget. Missing cache details are
unknown, not zero. A proxy model alias does not establish cache-write billing
semantics: omitted writes stay unknown and the remaining input uses conservative
Admin prices. Paid invalid AI content still consumes known usage.

The API and worker recover expired leases; the worker recovery interval is 60
seconds. Never delete accounting rows or refund unknown usage by hand. Late known
usage can replace a provisional charge automatically. An over-bound response sets
an anomaly flag: fix/verify the capability configuration and acknowledge it in
Admin before admission resumes. This block survives month rollover, including
late settlements for previous months. The budget response identifies the oldest
unacknowledged month as `anomaly_period_start`; the Admin action acknowledges that
month without changing its charges. Each outstanding anomaly requires review.
Missing or null optional cache details retain valid input/output totals and use
conservative prices for the unknown cache portion.

Budgets use calendar months in `Asia/Ho_Chi_Minh`; rollover is lazy and needs no
reset job. In-flight calls settle in their admission month. Screening denied by
budget stays `SCORING`/`PENDING`, retains parsed CV data and does not exhaust its
provider attempts. Increasing the limit, releasing reservations or a new month
allows the next normal sweep to resume. Accounting outages show generic AI
unavailability instead of falsely claiming budget exhaustion. Manual employee
workflows remain available.

### Isolated AI browser test

`frontend/playwright.ai-usage.config.ts` runs a local synthetic provider and a
separate API and frontend. It uses the existing real login/password flow and
Mailpit, never a paid provider. Its global setup resets accounts on a verified
**dedicated** database whose name begins `hr_chan_ai_usage_e2e_`; that reset can
cascade to other test tables. Create/migrate a separate database and verify all
E2E variables using the [browser-test setup](#browser-tests) before running.

Set `E2E_API_URL` to `http://127.0.0.1:8017`, `E2E_BASE_URL` to
`http://127.0.0.1:5177` and `VITE_PROXY_TARGET` to the API URL; use matching
`E2E_PSQL_URL`, `E2E_DATABASE_URL`, `E2E_EXPECTED_DATABASE`, synthetic E2E secrets,
and local Mailpit settings. The test starts its own servers and fails rather than
reusing an occupied frontend port. Do not point any setting at application data.

```sh
# From frontend/, after dedicated database and E2E variables are verified:
pnpm exec playwright test --config=playwright.ai-usage.config.ts
```

The scenario verifies budget editing, one known-usage call, a denied call without
an extra provider request, Admin history, employee API denial and desktop/mobile
screenshots under `frontend/test-results/`. Normal startup never runs a migration
or implicitly reseeds an edited budget.

### HR-requested screening retry

For a failed/needs-review AI result while an application still awaits HR review,
the review dialog offers **Chấm lại bằng AI**. `POST
/api/v1/applications/{application_id}/retry-ai` accepts only the optimistic
`version`. It requires HR, available AI accounting/budget and a clean scanned CV;
stale, already-processing, already-scored or decided applications return conflict.
The action queues `SCORING` / `PENDING`, resets attempts, clears the failed AI result,
and records `application.ai_retry_requested` atomically. Duplicate concurrent
requests can queue only once. The worker still reserves separately for every
provider attempt; availability checked at enqueue time does not promise a future
reservation. Parsed CV data, HR notes and the existing review deadline survive
retry. The dialog polls while AI is pending and displays the new score or reason.

## Deliverable development persona addresses

For local domain-mode demos, set `DEV_EMAIL_BASE=your-demo-inbox@gmail.com` to
resolve the five dev personas to `+admin`, `+hr`, `+interviewer`, `+manager`, and
`+trainee` addresses. Both dev login and `seed-dev-accounts` use this setting.
Leave it empty to retain the original fixture addresses. Keep dev login disabled
outside local development. Gmail-alias provisioning still disables dev login.

On an existing database, changing the setting alone does not migrate accounts:
back up and explicitly update the five existing account emails while preserving
their IDs before restarting the API. Do not reseed to migrate accounts, because
seeding restores fixture roles and passwords. Do not configure an address that
already belongs to a different account. This option does not redirect candidate
mail or change the allowed domains for manual Admin provisioning. While dev login
is enabled, account validation also accepts the five exact dev aliases so their
profiles remain editable; arbitrary Gmail addresses are still rejected.

### Reconciling the unpublished local Calendar migration chain

Published main uses revisions 0021/0022 for orphan recovery and probation task
calendar fields. The local Gmail alias, OTP delivery and provenance migrations
now use 0023/0024/0025. A normal database on main can run `alembic upgrade head`.

An older local demo already stamped 0023 has different migration contents. Stop
its API and workers, take and restore-test a database backup, then run the guarded
reconciliation utility with DATABASE_URL pointing to that verified local database:

```sh
python -m app.db.reconcile_local_migrations --expected-database YOUR_LOCAL_DB
python -m app.db.reconcile_local_migrations --expected-database YOUR_LOCAL_DB --apply --backup-file /path/to/verified.dump
```

The first command checks without writing. The second adds missing main schema,
restores the published AI usage source constraint, verifies all old row contents
and the alias sequence, and updates the migration version atomically. It refuses
a published main schema, a wrong database name, or a second reconciliation. Never
use an unconditional `alembic stamp` to conceal this revision collision.
