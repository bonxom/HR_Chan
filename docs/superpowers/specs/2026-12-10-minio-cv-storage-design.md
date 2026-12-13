# MinIO Encrypted CV Storage Design

## Goal and Context

Candidate CV files (and their unverified contact envelopes prior to OTP verification)
are currently stored on the local filesystem by
[EncryptedLocalStorage](../../../backend/src/app/integrations/storage/encrypted_local.py)
inside `CV_STORAGE_DIR` (`backend/.local/cv`). Local filesystem storage ties uploaded
CVs to one host directory, complicates containerised API + worker deployments, and
lacks an object-storage service in [docker-compose.yml](../../../docker-compose.yml).

All business modules (`candidates`, `applications`, `recommendations`, `interviews`,
`talent_pool`) already interact with CV storage strictly through the
[ObjectStorage](../../../backend/src/app/integrations/storage/client.py) protocol
(`put`, `get`, `delete`) plus the optional `stale_keys(older_than, limit)` hook used
by [candidates/cleanup.py](../../../backend/src/app/modules/candidates/cleanup.py)
for orphan cleanup, and store only the opaque random key in
`cv_submissions.cv_storage_key`.

The user chose to **switch CV storage completely to MinIO** (removing
`EncryptedLocalStorage` and `CV_STORAGE_DIR`) using the exact same container image as
the local `todoapp-minio-dev` setup (`cgr.dev/chainguard/minio:latest`).

Actors:
- **Candidates**: upload PDF/DOCX CVs through `POST /api/v1/candidates/submissions`
  (proxied by backend after virus scan and CAPTCHA).
- **HR & Interviewers**: preview/download CVs through protected backend endpoints.
- **Background Worker**: reads CVs for AI screening and purges expired/orphaned
  objects.
- **Operators / Developers**: run local MinIO via Docker Compose and optionally
  migrate pre-existing local encrypted CV files into the MinIO bucket via CLI.

## Scope

Included:
- Add a `minio` service to [docker-compose.yml](../../../docker-compose.yml) using
  `cgr.dev/chainguard/minio:latest` (`server /data --console-address :9001`), named
  volume `minio_data:/data`, and configurable loopback ports defaulting to
  `127.0.0.1:9100` (S3 API) and `127.0.0.1:9101` (Console) to avoid colliding with
  existing local services on `9000`/`9001`.
- Add `minio>=7.2,<8` to `backend/pyproject.toml` and lock in `backend/uv.lock`.
- Implement `EncryptedMinioStorage` in
  `backend/src/app/integrations/storage/minio_storage.py`, preserving the `HRCV1`
  AES-256-GCM encryption format (`CV_ENCRYPTION_KEY`) and opaque random keys.
- Remove `backend/src/app/integrations/storage/encrypted_local.py` and the
  `cv_storage_dir` / `CV_STORAGE_DIR` setting.
- Update [config.py](../../../backend/src/app/core/config.py),
  [factories.py](../../../backend/src/app/integrations/factories.py), and
  `backend/.env.example` with MinIO settings (`MINIO_ENDPOINT`, `MINIO_ACCESS_KEY`,
  `MINIO_SECRET_KEY`, `MINIO_BUCKET`, `MINIO_SECURE`, `MINIO_TIMEOUT_SECONDS`).
- Add an idempotent operator CLI command
  `uv run python -m app.cli migrate-local-cvs --source <dir>` in
  [cli.py](../../../backend/src/app/cli.py) to validate and copy existing `HRCV1`
  files from a local directory (such as `backend/.local/cv`) into MinIO.
- Update existing unit/integration storage tests (`test_cv_adapters.py`,
  `application_flow_support.py`, `test_candidate_submissions.py`,
  `test_cv_cleanup.py`) to inject a test-only in-memory `FakeMinioClient` into the
  real `EncryptedMinioStorage`, and add a real MinIO integration test suite
  (`backend/tests/integration/test_minio_storage.py`) gated by `TEST_MINIO_ENDPOINT`.
- Update `README.md`, `docs/architecture/overview.md`,
  `docs/guides/local-development.md`, and `docs/TIEN_DO_DU_AN.md`.

Excluded:
- Presigned browser upload/download URLs (all CV reads/writes stay behind backend
  RBAC, consent checks, audit logging, and ClamAV scanning).
- Retaining a `local` storage fallback mode (explicitly excluded by user decision).
- Database schema changes (`cv_submissions.cv_storage_key` remains unchanged).
- Storing non-CV files (such as report exports or fake Google SQLite data) in MinIO.
- Frontend changes.

## Requirements and Expected Behavior

### 1. Encryption and Key Security (Unchanged Wire Format)
- Object keys are generated with `secrets.token_urlsafe(32)` (43 URL-safe characters)
  and validated against `KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]{32,100}")` before
  any client/network call. Malformed keys or path-traversal strings (`../`, `/`, `\`,
  empty, too short/long) raise `StorageKeyError` immediately.
- Every object is encrypted in the backend before upload using the exact `HRCV1`
  envelope:
  - Derive a 256-bit AES key via `HKDF(SHA256, length=32, salt=None, info=b"hr-chan cv storage v1")`
    from `CV_ENCRYPTION_KEY` (minimum 32 bytes; shorter keys raise `ValueError`).
  - Generate a fresh 12-byte random nonce (`os.urandom(12)`).
  - Encrypt plaintext with `AESGCM.encrypt(nonce, data, associated_data=key.encode())`.
  - Store `b"HRCV1" + nonce + ciphertext` in MinIO under object name `key` with
    `content_type="application/octet-stream"`.
- On `get(key)`:
  - Download raw bytes (always closing and releasing the HTTP connection in `finally`).
  - Verify `b"HRCV1"` magic header, minimum length (`len(magic) + 12 + 16`), and
    AES-GCM authentication tag with `aad=key.encode()`.
  - Swapping two objects under different keys, flipping any byte, decrypting with the
    wrong key, or fetching a missing object (`NoSuchKey` / `NoSuchBucket`) raises
    `StorageIntegrityError`.
- On `delete(key)`:
  - Validate `key` first (`StorageKeyError` on invalid key).
  - Remove object from bucket. Missing object/bucket (`NoSuchKey` / `NoSuchBucket`)
    is treated as success (idempotent).
- On `list_keys()` and `stale_keys(older_than: datetime, limit: int)`:
  - List top-level objects in the configured bucket (`recursive=False`).
  - If the bucket does not exist yet (`NoSuchBucket`), return `[]` rather than
    failing cleanup.
  - Only include objects whose exact name matches `KEY_PATTERN`; unrelated objects
    in the same bucket are never returned or deleted.
  - `stale_keys` compares `obj.last_modified.astimezone(UTC) < older_than.astimezone(UTC)`
    and returns at most `limit` keys.

### 2. Fail-Closed Startup & Network Error Handling
- Consistent with [backend conventions](../../engineering/conventions/backend.md) and
  [factories.py](../../../backend/src/app/integrations/factories.py):
  - `build_cv_storage(settings)` **never contacts MinIO at startup**; `/health` and
    `/openapi.json` must remain `200` even when MinIO is unconfigured or unreachable.
  - If any of `minio_endpoint`, `minio_access_key`, `minio_secret_key`,
    `minio_bucket`, or a valid >= 32-byte `cv_encryption_key` is missing/invalid (for
    example `minio_endpoint` containing a URL scheme `http://`/`https://` or path,
    or invalid bucket name), `build_cv_storage` returns `None`. Endpoints requiring CV
    storage fail closed with `503` (`application_unavailable`).
  - `EncryptedMinioStorage` configures a bounded `urllib3.PoolManager` timeout
    (`connect=timeout, read=timeout`, `retries=False`) so unreachable MinIO fails
    promptly within `minio_timeout_seconds` (default `10.0s`).
  - Lazy bucket creation: on `put` (and `put_raw`), if the bucket has not been
    verified in this storage instance yet, call `bucket_exists(bucket)` and
    `make_bucket(bucket)` when absent (ignoring `BucketAlreadyOwnedByYou` /
    `BucketAlreadyExists` races), then cache `_bucket_ready = True`.
  - Any unexpected network, timeout, TLS, permission, or S3 error raises
    `StorageError("Object storage unavailable")` (or `StorageIntegrityError` for
    missing/corrupt reads) without ever including credentials, file bytes, or internal
    URLs in the message.

### 3. Docker Compose Service
- Service `minio` in [docker-compose.yml](../../../docker-compose.yml):
  - `image: cgr.dev/chainguard/minio:latest` (identical to `todoapp-minio-dev`).
  - `command: ["server", "/data", "--console-address", ":9001"]`.
  - `environment`:
    - `MINIO_ROOT_USER: ${MINIO_ROOT_USER:-hr_chan_minio}`
    - `MINIO_ROOT_PASSWORD: ${MINIO_ROOT_PASSWORD:-local_dev_only_minio}`
  - `ports`:
    - `"127.0.0.1:${MINIO_API_PORT:-9100}:9000"`
    - `"127.0.0.1:${MINIO_CONSOLE_PORT:-9101}:9001"`
  - `volumes`: `minio_data:/data` (declare `minio_data:` in top-level `volumes:`).
  - No `CMD-SHELL` healthcheck because `cgr.dev/chainguard/minio:latest` is a
    distroless image without `/bin/sh` or `curl`.
  - Runs under the default Compose stack (alongside `db`) so `docker compose up -d`
    starts both PostgreSQL and MinIO for local development.

### 4. Local-to-MinIO Migration CLI
- `uv run python -m app.cli migrate-local-cvs --source <dir>`:
  - Requires configured MinIO + `CV_ENCRYPTION_KEY` (returns non-zero exit code with
    JSON error if unconfigured or `--source` is not a directory).
  - Scans regular, non-symlink files in `--source` matching `KEY_PATTERN`.
  - For each file: validates that its bytes are a valid `HRCV1` blob decryptable with
    the configured `CV_ENCRYPTION_KEY` and associated data `key.encode()`. Invalid or
    unreadable files are counted under `failed` without uploading.
  - Checks whether `key` already exists in the MinIO bucket; if so, skips it
    (`skipped += 1`, idempotent).
  - Otherwise uploads the verified ciphertext blob unchanged via `put_raw(key, blob)`
    (`migrated += 1`).
  - Never deletes source files automatically (operators remove the old directory only
    after verifying downloads in the app).
  - Outputs one JSON summary object (`status`, `migrated`, `skipped`, `failed`) with
    zero candidate PII, filenames, or credentials.

## Design and Alternatives

Chosen approach: **Single `EncryptedMinioStorage` adapter over official `minio` SDK
(`minio>=7.2,<8`) via `asyncio.to_thread`**, accepting an injectable `Minio` client
protocol (`S3BucketClient`) for clean unit/integration test isolation.

Layer boundaries:
- `integrations/storage/client.py`: unchanged `ObjectStorage` protocol and
  `StorageError`, `StorageKeyError`, `StorageIntegrityError` hierarchy.
- `integrations/storage/minio_storage.py`: owns `HRCV1` AES-256-GCM encryption,
  key validation, MinIO client construction, bounded timeouts, lazy bucket creation,
  error translation, and `asyncio.to_thread` offloading.
- `integrations/factories.py`: `build_cv_storage(settings)` wires `Settings` to
  `EncryptedMinioStorage` with zero network I/O at construction time.
- `cli.py`: exposes `migrate-local-cvs` operational command using `build_cv_storage`.

Alternatives considered and rejected:
1. **`boto3` / `botocore`**: rejected because `botocore` adds ~80 MB of unrelated AWS
   service models while `minio` SDK is ~100 KB and directly targets MinIO/S3v4.
2. **Keeping `CV_STORAGE_BACKEND=local|minio` dual mode**: rejected per explicit user
   preference to switch completely to MinIO.
3. **Plaintext objects in MinIO (removing `HRCV1` app encryption)**: rejected because
   keeping `HRCV1` preserves defence-in-depth for candidate PII (ND 13/2023/ND-CP),
   keeps object-key AAD swap protection, and makes migrating existing local `HRCV1`
   files lossless without re-encryption.

## API Contract and Errors

No HTTP routes, URLs, or request/response JSON schemas change.
Existing error contracts remain preserved:
- Unconfigured MinIO or invalid `CV_ENCRYPTION_KEY` → CV submission / preview /
  download endpoints return `503` (`application_unavailable`, never leaking config
  details or credentials).
- MinIO unreachable or returning S3 error during upload → `503` / `500` per existing
  endpoint error handling; failed upload never leaves a dangling `cv_submissions` row.
- Missing or corrupted object in MinIO during download/preview/screening →
  `StorageIntegrityError` handled identically to before (`503` / `NEEDS_REVIEW`
  `cv_unavailable`).

## Storage and Migration

- **Database**: No Alembic migration required. `cv_submissions.cv_storage_key`
  continues storing the 43-character random opaque key (`VARCHAR(100)` unique).
- **Existing local CVs**: Existing encrypted files in `backend/.local/cv/` (e.g. the
  8 local dev files) are migrated into MinIO on demand via
  `uv run python -m app.cli migrate-local-cvs --source /path/to/backend/.local/cv`
  without modifying database rows or deleting source files.

## Acceptance Criteria and Verification

1. **Encryption & Integrity (Unit — `test_cv_adapters.py`)**:
   - Round-trip `put` → `get` encrypts with random opaque keys and random nonces;
     raw object bytes stored in the bucket never contain plaintext CV bytes or PII.
   - Wrong `CV_ENCRYPTION_KEY`, single-bit tampering, truncated header, swapped
     objects between keys, and missing objects raise `StorageIntegrityError`.
   - Malformed keys and path-traversal payloads raise `StorageKeyError` without
     invoking the MinIO client.
   - `delete` is idempotent on missing keys; `stale_keys` returns only `KEY_PATTERN`
     objects older than cutoff up to `limit` and ignores unrelated bucket objects.
   - `build_cv_storage` returns `None` when any required MinIO setting or
     `cv_encryption_key` is missing/invalid, and performs zero network calls on build.
2. **Candidate Submission & Cleanup Integration (`test_candidate_submissions.py`,
   `test_cv_cleanup.py`)**:
   - Full upload, OTP submission, screening, HR preview/download, and 24-hour expired
     submission + orphan cleanup pass against real `EncryptedMinioStorage` backed by
     the test-only in-memory `FakeMinioClient`.
   - Missing `minio_endpoint` / `minio_access_key` / `minio_secret_key` /
     `minio_bucket` / `cv_encryption_key` fails closed with `503`.
3. **Real MinIO End-to-End (`test_minio_storage.py`)**:
   - Against the live `cgr.dev/chainguard/minio:latest` Compose container (configured
     via `TEST_MINIO_ENDPOINT`, `TEST_MINIO_ACCESS_KEY`, `TEST_MINIO_SECRET_KEY`):
     auto-creates an isolated test bucket, verifies `put` stores encrypted `HRCV1`
     ciphertext (not plaintext), verifies `get`, tampering/wrong-key rejection,
     `stale_keys`, idempotent `delete`, and `migrate-local-cvs` CLI migration from a
     temp directory containing valid `HRCV1` files, then cleans up the test bucket.
4. **Full Verification Commands**:
   - `cd backend && uv run ruff check . && uv run ruff format --check .`
   - `cd backend && uv run pytest -q`
   - `cd backend && TEST_DATABASE_URL=... TEST_MINIO_ENDPOINT=... TEST_MINIO_ACCESS_KEY=... TEST_MINIO_SECRET_KEY=... uv run pytest tests/unit/test_cv_adapters.py tests/integration/test_api.py tests/integration/test_candidate_submissions.py tests/integration/test_cv_cleanup.py tests/integration/test_minio_storage.py -q`
