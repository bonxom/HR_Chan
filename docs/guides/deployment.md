# CI/CD and Production Deployment

This repository splits CI validation and production CD into two GitHub Actions workflows:

- [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml): runs on pull requests targeting `main` and pushes to `main`. It validates the backend (`ruff check`, `ruff format --check`, `pytest`) and frontend (`typecheck`, `vitest`, `vite build`). On pull requests, it also builds both Docker images without publishing them.
- [`.github/workflows/cd.yml`](../../.github/workflows/cd.yml): triggered by a successful `CI` workflow run on `main` (`workflow_run`, `types: [completed]`, `branches: [main]`) or manual `workflow_dispatch`. The `publish-images` job is skipped unless the triggering CI run concluded with `success`. It publishes immutable commit-SHA tags plus `latest` to Docker Hub (`<DOCKERHUB_USERNAME>/hr-chan-backend` and `<DOCKERHUB_USERNAME>/hr-chan-frontend`), then deploys to the server through a self-hosted GitHub Actions runner using [`docker-compose.prod.yml`](../../docker-compose.prod.yml). Both jobs resolve the target commit from `github.event.workflow_run.head_sha || github.sha` (`TARGET_SHA`), so the image tag and deployed code always match the CI-validated commit.

Production deployments are serialized (`concurrency.group: production-deployment`), so overlapping runs never race against the same server. CD is gated on CI: code merged to `main` is only published and deployed after the CI workflow for that commit finishes successfully.

## GitHub Secrets and Variables

Configure the following in GitHub (`Settings -> Secrets and variables -> Actions`, with environment `production`):

| Name | Kind | Purpose |
| --- | --- | --- |
| `DOCKERHUB_USERNAME` | Secret | Docker Hub account that owns `hr-chan-backend` and `hr-chan-frontend` |
| `DOCKERHUB_TOKEN` | Secret | Docker Hub PAT with push/pull access |
| `DEPLOY_PATH` | Variable (optional) | Target deployment directory on the self-hosted runner (defaults to `/home/dung/hr-chan`) |
| `DOCKER_PLATFORM` | Variable (optional) | Target build architecture (defaults to `linux/amd64`) |
| `VITE_API_BASE_URL` | Variable (optional) | Must stay empty: the bundled Nginx image enforces `connect-src 'self' https://challenges.cloudflare.com`, so a cross-origin API URL requires a custom proxy/CSP |
| `VITE_TURNSTILE_SITE_KEY` | Variable (optional) | Public Cloudflare Turnstile site key compiled into the frontend bundle |

## Server Prerequisites

On the target Linux host:

1. Install Docker Engine with the Docker Compose plugin and add the runner user to the `docker` group.
2. Register and run a self-hosted GitHub Actions runner for `bonxom/HR_Chan` as a systemd service.
3. Create the Compose environment file at `<DEPLOY_PATH>/.env` (never committed):
   - `DOCKERHUB_USERNAME`
   - `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`
   - `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`
   - Optional port overrides: `HR_CHAN_PORT` (default `3737`), `HR_CHAN_BACKEND_PORT` (default `8000`)
4. Create `<DEPLOY_PATH>/backend/.env` based on [`backend/.env.example`](../../backend/.env.example) with production secrets and internal Docker service endpoints (`db:5432`, `minio:9000`, `clamav:3310`).

> **CSP / `VITE_API_BASE_URL`:** the bundled production Nginx image sets
> `connect-src 'self' https://challenges.cloudflare.com`, so browsers only allow
> same-origin API calls (proxied by Nginx to the backend). Keep `VITE_API_BASE_URL`
> empty unless you configure a custom proxy/CSP that permits the API origin.

The CD workflow refuses to deploy if either `<DEPLOY_PATH>/.env` or `<DEPLOY_PATH>/backend/.env` is missing. On each deployment, it starts the backing services, takes a pre-deploy PostgreSQL backup, runs `alembic upgrade head` via the `migrate` profile, brings up `backend`, `worker`, and `frontend` with healthchecks, and retains the current plus 2 most recent images per service for rollback.

### Configure Gmail delivery after deployment

Production OTP requests require a real email provider. `EMAIL_PROVIDER=fake` deliberately
returns `503` before creating an OTP outbox row. The manual
[`Configure production Gmail`](../../.github/workflows/configure-production-gmail.yml)
workflow reads the `GMAIL_OAUTH_CONFIG` secret from the `production` GitHub environment.
Set that secret to a JSON object with `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`,
`GOOGLE_REFRESH_TOKEN`, and `MAIL_FROM_ADDRESS` for the authorized Gmail mailbox.
Keep its value out of commits and workflow inputs.

The workflow validates the refresh token and refuses to switch providers while mail
is pending. It backs up the server's backend `.env`, recreates backend and worker with
the current image tag, and sends one controlled message to the sender mailbox. A
failed configuration or send check restores the previous `.env` and containers.
The read-only [`Production email diagnostics`](../../.github/workflows/production-email-diagnostics.yml)
workflow reports the selected provider, OTP template presence, and grouped OTP outbox
error codes without printing addresses or secrets.

## Pre-deploy Database Backups

Immediately before running migrations, the CD workflow creates a compressed (`pg_dump -Fc`) backup of the production database using the credentials from `<DEPLOY_PATH>/.env` (`POSTGRES_USER`, defaulting to `hr_chan`; `POSTGRES_DB`, defaulting to `hr_chan`). Backups are written to:

```
<DEPLOY_PATH>/backups/pre-deploy-<TARGET_SHA>-<YYYYMMDDTHHMMSSZ>.dump
```

Only the 5 newest `pre-deploy-*.dump` files are kept; older dumps are pruned on each deployment.

## Verification and Rollback

1. Verify health through the frontend reverse proxy and backend:
   - `GET http://<host>:3737/` returns HTTP `200`.
   - `GET http://<host>:3737/health` returns `{"status":"ok"}`.
   - `GET http://<host>:8000/health` returns `{"status":"ok"}`.
2. To roll back to a previous commit SHA on the server:

```bash
cd /home/dung/hr-chan
DOCKERHUB_USERNAME=<user> IMAGE_TAG=<previous_sha> docker compose -f docker-compose.prod.yml up -d --wait
```

3. If a migration must be reverted, restore the matching pre-deploy backup from `<DEPLOY_PATH>/backups/`. `pg_restore` connects to the database named in the dump archive; use `--clean --if-exists` so existing objects are dropped first, and stop application containers while restoring:

```bash
cd /home/dung/hr-chan
source .env
BACKUP_FILE="backups/pre-deploy-<TARGET_SHA>-<timestamp>.dump"

# Stop application containers (keep the database running)
DOCKERHUB_USERNAME=<user> IMAGE_TAG=<previous_sha> docker compose -f docker-compose.prod.yml stop backend worker frontend

# Restore the dump into the database
docker compose -f docker-compose.prod.yml exec -T db \
  pg_restore -U "${POSTGRES_USER:-hr_chan}" -d "${POSTGRES_DB:-hr_chan}" --clean --if-exists --no-owner < "${BACKUP_FILE}"

# Bring the previous release back up
DOCKERHUB_USERNAME=<user> IMAGE_TAG=<previous_sha> docker compose -f docker-compose.prod.yml up -d --remove-orphans --wait --wait-timeout 180
```
