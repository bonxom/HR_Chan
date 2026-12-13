# MinIO Encrypted CV Storage Implementation Plan

## Goal and References

Replace local encrypted CV filesystem storage (`EncryptedLocalStorage`, `CV_STORAGE_DIR`)
completely with MinIO object storage (`EncryptedMinioStorage`) backed by
`cgr.dev/chainguard/minio:latest` in Docker Compose, preserving `HRCV1` AES-256-GCM
application-layer encryption, fail-closed startup semantics, worker orphan cleanup, and
an operator CLI command to migrate pre-existing local encrypted CVs.

- **Spec:** [MinIO Encrypted CV Storage Design](../specs/2026-12-10-minio-cv-storage-design.md)
- **Conventions:** [workflow](../../engineering/workflow.md),
  [general](../../engineering/conventions/general.md),
  [backend](../../engineering/conventions/backend.md),
  [testing](../../engineering/conventions/testing.md)

## Constraints and Dependencies

- Work exclusively on branch `feat/minio-cv-storage`.
- Preserve `HRCV1` wire format (`b"HRCV1" + nonce(12) + AESGCM(HKDF(key), plaintext, aad=key.encode())`)
  and `KEY_PATTERN = [A-Za-z0-9_-]{32,100}`.
- Never contact MinIO during `build_cv_storage` or FastAPI startup (`/health` and
  `/openapi.json` must stay independent of MinIO availability).
- Use `cgr.dev/chainguard/minio:latest` with `["server", "/data", "--console-address", ":9001"]`
  and NO `CMD-SHELL` healthcheck (distroless image); default host ports `127.0.0.1:9100`
  and `127.0.0.1:9101`.
- Do not change database schema, migrations, or frontend code.
- Do not commit or push without explicit user authorization.

---

## Task 1: Dependency (`minio`), Docker Compose Service, Settings, and `.env.example`

**Files:**
- Modify: `backend/pyproject.toml`
- Modify: `backend/uv.lock`
- Modify: `docker-compose.yml`
- Modify: `backend/src/app/core/config.py`
- Modify: `backend/.env.example`
- Test: `backend/tests/unit/test_cv_adapters.py` (settings blank-value test)

- [ ] Add `minio>=7.2,<8` via `cd backend && uv add "minio>=7.2,<8"`.
- [ ] Add `minio` service (`cgr.dev/chainguard/minio:latest`) and `minio_data` volume to `docker-compose.yml`.
- [ ] Replace `cv_storage_dir` with `minio_endpoint`, `minio_access_key`, `minio_secret_key`, `minio_bucket`, `minio_secure`, `minio_timeout_seconds` in `backend/src/app/core/config.py` and update `backend/.env.example`.
- [ ] Update blank-env test in `backend/tests/unit/test_cv_adapters.py` and verify Green.

---

## Task 2: `EncryptedMinioStorage`, Factory Wiring, and Removal of `EncryptedLocalStorage`

**Files:**
- Create: `backend/src/app/integrations/storage/minio_storage.py`
- Delete: `backend/src/app/integrations/storage/encrypted_local.py`
- Modify: `backend/src/app/integrations/factories.py`
- Create (test helper): `backend/tests/fake_minio.py`
- Modify/Test: `backend/tests/unit/test_cv_adapters.py`

- [ ] Write failing unit tests in `backend/tests/unit/test_cv_adapters.py` targeting `EncryptedMinioStorage` (injected with `FakeMinioClient`): round-trip encryption & random nonces, raw object ciphertext has no plaintext/PII, tampering/wrong-key/swapped-key/missing-object raise `StorageIntegrityError`, malformed keys raise `StorageKeyError` before calling client, idempotent `delete`, `list_keys`/`stale_keys` filter by `KEY_PATTERN` and cutoff, lazy bucket creation, `put_raw` integrity verification, and `build_cv_storage` fail-closed checks with zero network I/O.
- [ ] Run `cd backend && uv run pytest tests/unit/test_cv_adapters.py -q` and observe Red.
- [ ] Implement `backend/src/app/integrations/storage/minio_storage.py`, update `backend/src/app/integrations/factories.py`, and remove `backend/src/app/integrations/storage/encrypted_local.py`.
- [ ] Re-run `cd backend && uv run pytest tests/unit/test_cv_adapters.py -q` and observe Green.

---

## Task 3: Operator CLI Migration Command (`migrate-local-cvs`)

**Files:**
- Modify: `backend/src/app/cli.py`
- Create/Test: `backend/tests/unit/test_cv_migration_cli.py`

- [ ] Write failing unit tests in `backend/tests/unit/test_cv_migration_cli.py`:
  - Migrates valid `HRCV1` files from a temp local directory into `EncryptedMinioStorage` (backed by `FakeMinioClient`), verifies decrypted content matches original plaintext, skips already-migrated keys on re-run (idempotent), skips non-`KEY_PATTERN` files and symlinks, records corrupt/wrong-key files as `failed` without uploading, keeps source files untouched, and outputs non-PII JSON.
  - Fails cleanly (exit code != 0) when MinIO config is incomplete or `--source` does not exist.
- [ ] Run `cd backend && uv run pytest tests/unit/test_cv_migration_cli.py -q` and observe Red.
- [ ] Implement `migrate-local-cvs` subcommand in `backend/src/app/cli.py`.
- [ ] Re-run `cd backend && uv run pytest tests/unit/test_cv_migration_cli.py -q` and observe Green.

---

## Task 4: Update Integration Suites & Add Live MinIO Integration Tests

**Files:**
- Modify: `backend/tests/integration/application_flow_support.py`
- Modify: `backend/tests/integration/test_candidate_submissions.py`
- Modify: `backend/tests/integration/test_cv_cleanup.py`
- Create: `backend/tests/integration/test_minio_storage.py`

- [ ] Update `application_flow_support.py`, `test_candidate_submissions.py`, and `test_cv_cleanup.py` to use `EncryptedMinioStorage` backed by `FakeMinioClient` and test missing MinIO config fail-closed `503`.
- [ ] Write `backend/tests/integration/test_minio_storage.py` (gated by `TEST_MINIO_ENDPOINT`) exercising real `cgr.dev/chainguard/minio:latest`: bucket auto-creation, encrypted `put`/`get`, raw object inspection (no plaintext), tamper/wrong-key rejection, `stale_keys`, idempotent `delete`, `migrate-local-cvs` CLI, and test bucket cleanup.
- [ ] Start local MinIO container (`docker compose up -d minio`) and run:
  - `cd backend && TEST_DATABASE_URL=... TEST_MINIO_ENDPOINT=127.0.0.1:9100 TEST_MINIO_ACCESS_KEY=hr_chan_minio TEST_MINIO_SECRET_KEY=local_dev_only_minio uv run pytest tests/unit/test_cv_adapters.py tests/unit/test_cv_migration_cli.py tests/integration/test_api.py tests/integration/test_candidate_submissions.py tests/integration/test_cv_cleanup.py tests/integration/test_minio_storage.py -q`
- [ ] Verify all PASS.

---

## Task 5: Documentation Updates & Final Verification

**Files:**
- Modify: `README.md`
- Modify: `docs/architecture/overview.md`
- Modify: `docs/guides/local-development.md`
- Modify: `docs/TIEN_DO_DU_AN.md`

- [ ] Update quickstart, environment variables, architecture description, and Vietnamese progress doc to reflect MinIO encrypted CV storage (`cgr.dev/chainguard/minio:latest`, `MINIO_*`, `migrate-local-cvs`).
- [ ] Run full verification:
  - `cd backend && uv run ruff check .`
  - `cd backend && uv run ruff format --check .`
  - `cd backend && uv run pytest -q`
  - `git status -s && git diff --check`

## Final Verification and Handoff

Report exact commands, pass/fail/skip counts, live MinIO test verification, and any local dev `.env` migration steps performed.
