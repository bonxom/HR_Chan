# CI/CD and Production Deployment

This repository splits CI validation and production CD into two GitHub Actions workflows:

- [`.github/workflows/ci.yml`](../../.github/workflows/ci.yml): runs on pull requests targeting `main` and pushes to `main`. It validates the backend (`ruff check`, `ruff format --check`, `pytest`) and frontend (`typecheck`, `vitest`, `vite build`). On pull requests, it also builds both Docker images without publishing them.
- [`.github/workflows/cd.yml`](../../.github/workflows/cd.yml): runs on pushes to `main` and manual `workflow_dispatch`. It publishes immutable commit-SHA tags plus `latest` to Docker Hub (`<DOCKERHUB_USERNAME>/hr-chan-backend` and `<DOCKERHUB_USERNAME>/hr-chan-frontend`), then deploys to the server through a self-hosted GitHub Actions runner using [`docker-compose.prod.yml`](../../docker-compose.prod.yml).

Production deployments are serialized (`concurrency.group: production-deployment`), so overlapping runs never race against the same server.

## GitHub Secrets and Variables

Configure the following in GitHub (`Settings -> Secrets and variables -> Actions`, with environment `production`):

| Name | Kind | Purpose |
| --- | --- | --- |
| `DOCKERHUB_USERNAME` | Secret | Docker Hub account that owns `hr-chan-backend` and `hr-chan-frontend` |
| `DOCKERHUB_TOKEN` | Secret | Docker Hub PAT with push/pull access |
| `DEPLOY_PATH` | Variable (optional) | Target deployment directory on the self-hosted runner (defaults to `/home/dung/hr-chan`) |
| `DOCKER_PLATFORM` | Variable (optional) | Target build architecture (defaults to `linux/amd64`) |
| `VITE_API_BASE_URL` | Variable (optional) | Leave empty to use Nginx same-origin `/api` proxy |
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

The CD workflow refuses to deploy if either `<DEPLOY_PATH>/.env` or `<DEPLOY_PATH>/backend/.env` is missing. On each deployment, it starts the backing services, runs `alembic upgrade head` via the `migrate` profile, brings up `backend`, `worker`, and `frontend` with healthchecks, and retains the current plus 2 most recent images per service for rollback.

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
