# HR_Chan

An AI-assisted hiring and employee onboarding platform. The monorepo contains a
FastAPI backend and React frontend. Implemented workflows include authentication,
account administration, recruitment, CV applications, real OpenAI-compatible CV
screening, HR review (recommendations, evidence, CV download, reject, interview
invitations), interview scheduling/evaluation/rescheduling/cancellation, and
candidate responses.

## Technology

- Backend: Python 3.12+, uv, FastAPI, Pydantic v2, pydantic-settings,
  async SQLAlchemy 2.x, asyncpg, Alembic, PyJWT, argon2-cffi, and aiosmtplib.
- Database: PostgreSQL with pgvector, running locally through Docker Compose.
- Email: SMTP with a local Mailpit capture mailbox in development.
- Frontend: Node.js 22.12+, pnpm, React, TypeScript, Vite, React Router, TanStack
  Query, and Tailwind.
- Backend quality tools: pytest, HTTPX, and Ruff. Frontend: Vitest, Testing
  Library, and Playwright.

## Quick Start

Commands use a POSIX shell (Git Bash on Windows) from the repository root unless a
step says otherwise. Use a database you can reset; never point these steps at data
you need to keep.

### 1. Services and configuration

Create local configuration files only if they do not already exist, then start
PostgreSQL, MinIO (CV object storage), the Mailpit capture mailbox and the ClamAV
virus scanner (its first start downloads signatures and can take several minutes):

```sh
cp -n backend/.env.example backend/.env
cp -n frontend/.env.example frontend/.env
docker compose up -d --wait db
docker compose up -d minio
docker compose --profile mail --profile scan up -d
```

Generate independent secrets (at least 32 characters each) and configure MinIO
object storage. Values appended later in `backend/.env` override the empty placeholders
from the example. Keep them stable: changing `CV_ENCRYPTION_KEY` makes stored CVs
unreadable, and changing `OUTBOX_ENCRYPTION_KEY` makes queued mail undeliverable.

```sh
cd backend
for name in JWT_SECRET LIMITER_SECRET OUTBOX_ENCRYPTION_KEY CV_ENCRYPTION_KEY \
  SUBMISSION_TOKEN_SECRET OTP_SECRET; do
  printf '%s=%s\n' "$name" "$(openssl rand -base64 48)" >> .env
done
cat >> .env <<'EOF'
MINIO_ENDPOINT=127.0.0.1:9100
MINIO_ACCESS_KEY=hr_chan_minio
MINIO_SECRET_KEY=local_dev_only_minio
MINIO_BUCKET=hr-chan-cvs
MINIO_SECURE=false
EOF
cd ..
```

The application form requires Cloudflare Turnstile. For local use only, Cloudflare
publishes test keys that always pass; production needs the site's own keys:

```sh
printf 'TURNSTILE_SECRET_KEY=1x0000000000000000000000000000000AA\nTURNSTILE_EXPECTED_HOSTNAME=example.com\n' >> backend/.env
printf 'VITE_TURNSTILE_SITE_KEY=1x00000000000000000000AA\n' >> frontend/.env
```

Never commit `.env` files. `backend/.local/` (the development calendar file) is
ignored by Git. MinIO Console is available at `http://127.0.0.1:9101` (configurable
via `MINIO_API_PORT` / `MINIO_CONSOLE_PORT`). To migrate pre-existing local encrypted
CVs into MinIO, run `cd backend && uv run python -m app.cli migrate-local-cvs --source /path/to/.local/cv`.

### 2. Backend

Verify that `DATABASE_URL` in `backend/.env` points to your own development database,
then migrate and seed the email templates **before** creating the first Admin
(queued mail needs its template):

```sh
cd backend
uv sync --frozen
uv run alembic upgrade head
uv run python -m app.cli seed-email-templates
uv run python -m app.cli bootstrap-admin   --email admin@sis.hust.edu.vn   --name 'Initial Administrator'
```

The API and the worker also add any missing templates at startup (edited templates are
never overwritten), so pulling a branch with new emails only needs a restart after the
migration. `bootstrap-admin` refuses to run once any Admin exists. For one-click logins (Admin,
HR, Interviewer, Manager, Trainee) on a development database only, set
`DEV_LOGIN_ENABLED=true` and `DEV_SEED_ENABLED=true` in `backend/.env`, then run
`uv run python -m app.cli seed-dev-accounts`; see the
[authentication guide](docs/guides/authentication.md#development-quick-logins).
The same command creates the "Demo Recruitment" department and a sample holiday.
There is no department screen yet, so HR needs this (or a department inserted by
an operator) before creating a job posting.

#### Seeded Accounts

| Role | Email | Full Name | Account Type |
| --- | --- | --- | --- |
| Admin | `dev.admin@sis.hust.edu.vn` | Dev Administrator | `ADMIN` |
| HR | `dev.hr@sis.hust.edu.vn` | Dev HR | `EMPLOYEE` (`HR`) |
| Interviewer | `dev.interviewer@sis.hust.edu.vn` | Dev Interviewer | `EMPLOYEE` (`INTERVIEWER`) |
| Dept Manager | `dev.manager@sis.hust.edu.vn` | Dev Manager | `EMPLOYEE` (`DEPT_MANAGER`) |
| Trainee / Probation | `dev.trainee@sis.hust.edu.vn` | Dev Trainee | `EMPLOYEE` (`PROBATION`) |

- **Deployed server (`https://hr.orbit-todo.click`)**: password `hr@123456`.
- **Local `seed-dev-accounts` default**: password `dev-only-password`.

Run the API and the worker in two separate terminals from `backend/`:

```sh
uv run uvicorn app.main:app --reload
uv run python -m app.worker
```

The worker delivers queued email, scores submitted CVs, closes expired postings,
expires candidate response links, retries calendar cancellations, advances started
interviews and emails daily overdue digests (reviews, reschedule requests, interview
results). **It also
permanently deletes CLOSED postings two years after closing, immediately at
startup**; back up any database with data you need before starting it. Restart the
API and worker after editing `backend/.env`.

### 3. Frontend

In a third terminal:

```sh
cd frontend
pnpm install --frozen-lockfile
pnpm run dev
```

> **Windows:** if `pnpm` is not on PATH, use `npx -y pnpm@11.21.0 install --frozen-lockfile`
> and `npm run dev`. Run Vitest from a path with an uppercase drive letter (`D:\...`).

| URL | Purpose |
| --- | --- |
| `http://localhost:5173` | Frontend (guarded workspace under `/app`, candidate portal at `/`) |
| `http://localhost:8000/docs` | Interactive API documentation |
| `http://localhost:8000/health` | Liveness without database or signing configuration |
| `http://127.0.0.1:8025` | Mailpit mailbox: invitations, OTP codes, candidate links |

Open the Admin invitation in Mailpit and set the password. The Vite dev server
proxies `/api` and `/health` to the backend so refresh cookies stay same-origin.
The production Nginx image enforces
`connect-src 'self' https://challenges.cloudflare.com`, so `VITE_API_BASE_URL` must
stay empty unless a custom proxy/CSP is configured; only set it when serving the API
from another origin listed in `CORS_ORIGINS` and `TRUSTED_ORIGINS` together with a
relaxed CSP.

See the [local development guide](docs/guides/local-development.md) for occupied
ports, every environment variable, test databases, browser tests and Docker images.
Do not stop another service to free port 5432.

### What works end to end

| Area | Status |
| --- | --- |
| Login, sessions, password flows, Admin accounts and audit log | Real API |
| Admin system settings, holidays and email templates (`/app/admin/settings`) | Real API; needs migration `0018` |
| Admin AI Usage (`/app/admin/ai-usage`) | Real API: token/cache history, internal USD prices, shared $100 monthly budget, reservations and automatic admission blocking |
| HR job postings and scoring criteria (`/app/hr/jobs`, mandatory `min_score`) | Real API |
| Public job board, CV upload (virus scan, CAPTCHA), email OTP, application | Real API |
| Job suggestions in the CV upload form (UC2.03, "Việc làm phù hợp", `POST /api/v1/public/job-matches`) | Real API: uploaded CV (read in memory) + optional needs, PII removal, LLM query rewrite, pgvector semantic search over OPEN jobs and LLM explanations; falls back to open jobs when AI is unavailable or `EMBEDDING_MODEL` is unset |
| HR talent-pool AI search (`/app/hr/talent-pool`, `POST /api/v1/talent-pool/search`) | Real API: natural-language request or an OPEN posting, LLM criteria rewrite, pgvector search over consented CVs (embedded by the worker from parsed profiles), matched skills, reasons and gaps; needs `EMBEDDING_MODEL` (optionally its own `EMBEDDING_BASE_URL`/`EMBEDDING_API_KEY`, e.g. Cohere `embed-v4.0`) |
| CV text extraction & AI screening (`BASE_URL`, `API_KEY`, `MODEL`) | Real worker pipeline using OpenAI-compatible Chat Completions; routes to `PENDING_HR_REVIEW` (`llm_not_configured`) if unset (see [screening operations](docs/guides/local-development.md#cv-screening-worker)) |
| HR review, AI recommendations/evidence, interview slots, invitation, rejection | Real API under `/api/v1/applications`, used by the HR pipeline screen (`/app/hr/applications`) |
| HR overview (`/app/hr`): counts, pending applications, stage chart, upcoming interviews | Real API (`/api/v1/applications/counts`, list, jobs, `/api/v1/interviews`) |
| HR reports (`/app/hr/reports`): AI screening effectiveness, recruitment funnel, and audited Excel/PDF export | Real API (`/api/v1/reports/*`), including probation reporting (`UC1.14`) |
| Interview schedule (HR), assigned interviews & grading (Interviewer), HR reschedule/cancel (`/api/v1/interviews`) | Real API; the worker advances started interviews and emails daily overdue digests |
| Candidate responses at `/r/{token}` (interview confirm/decline/reschedule, talent-pool consent) | Real API |
| Google Calendar/Meet | Real single-organizer adapter with `CALENDAR_PROVIDER=google`, OAuth and `GOOGLE_CALENDAR_ID`; requires migration `0025`. Disabled by default; simulation is explicit development mode |
| Consent withdrawal | Not implemented |
| Manager/trainee probation, tasks, evaluations and account provisioning | Real protected APIs |

The dormant WorkHandover demonstration has no route or backend API. It is not an
implemented feature. Test-only fixtures are not used as application fallback data.

## Documentation

For the Project III demo using Gmail API delivery and company Gmail aliases, see the
[Vietnamese email setup guide](docs/EMAIL_DEMO_SETUP.md). It covers OAuth, first-account
setup, migrations, local/cloud configuration, and deliberate live delivery checks.

Model token bounds are discovered automatically from the provider/proxy and shown
as read-only information in Admin AI Usage. No token-bound env settings are needed.
See [AI usage and budget operations](docs/guides/local-development.md#ai-usage-and-budget)
for activation, default prices, unknown usage and screening pause/resume.

See the [documentation index](docs/README.md) for the workflow, conventions,
architecture, and templates. The
[prototype quick start](docs/guides/prototype-quickstart.md) covers running the app
and exercising each implemented flow; the
[authentication guide](docs/guides/authentication.md) covers identities, sessions,
CSRF, email delivery, audit, and operations. Coding agents must also read
[AGENTS.md](AGENTS.md).
