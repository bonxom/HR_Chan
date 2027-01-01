# Restore local connectivity and verify real API flows

## Goal and References

Implement the approved [design](../specs/2026-12-31-live-api-verification-design.md)
for existing routed features. The user approved that design in conversation.
UC5.09 handover remains outside this implementation. Follow the
[testing](../../engineering/conventions/testing.md) and
[database](../../engineering/conventions/database.md) conventions.

## Constraints and Dependencies

- Preserve all existing workspace edits, account identities, application data,
  credentials and the current domain provisioning mode.
- Never run two PostgreSQL processes against the same volume. Preserve the original
  stopped container and keep a private rollback record under `backend/.local/`.
- No application database reset, seed, migrations or global outbox draining.
- Live email requires a user-selected controlled recipient. Calendar test events
  are run-labelled, have no attendees, and are removed by exact recorded ID.
- Isolated E2E setup records are permitted; application requests must hit real
  backend endpoints without Playwright route stubs or sample-result fallbacks.
- Do not change benchmark thresholds or remove test doubles from unit tests.
- No commit, push, deployment or unrelated refactoring. Execute in this session.
- TDD and verification skill files are absent; use the repository's explicit Red,
  Green and verification conventions, and report that tooling limitation.

## Task 1: Restore the existing local database connection

Files: private rollback record and script under `backend/.local/`; local
`backend/.env` database port only. No tracked execution defaults change.

- [ ] Preserve evidence: API `/health` 200, `/ready` 503, jobs 500, PostgreSQL startup
  refused because 55437 lies in Windows exclusion range 55350–55449.
- [ ] Verify `hr-chan-part0-postgres` is stopped and capture its image/mount identity.
  Its existing volume is `bb083af905e106cc2bbd442b1baab0b71d72ced49b23511bc74c3608ee68ba24`.
- [ ] Identify only this workspace's API/outbox processes, and stop those consumers
  before reconnecting the database so no historical queue is unexpectedly delivered.
- [ ] Start a replacement `pgvector/pgvector:pg17` container using that exact volume
  and an available dynamically allocated loopback port. Keep the original stopped.
- [ ] Read `current_database()`, `alembic_version` and baseline counts for accounts,
  applications, interviews, probations and email_outbox. Require database
  `hr_chan_c_demo` at revision `0025`; stop if these invariants differ.
- [ ] Take a private `pg_dump` of the verified database. Update only DATABASE_URL's
  port via structured URL parsing without printing credentials. Preserve its original
  value privately for rollback.
- [ ] Start this workspace's API hidden with the existing environment and no global
  worker; verify `/ready`, public jobs and browser job listing succeed. Recheck counts.

Completion: existing data is retained and the existing frontend can read the real API.

## Task 2: Repair and run actual Mailpit/MinIO/ClamAV smoke

Files: `backend/tests/integration/test_apply_mailpit.py`; reuse patterns from
`backend/tests/integration/test_minio_storage.py` and
`backend/tests/integration/application_flow_support.py`.

- [ ] Start the isolated `hr-chan-retest-auto-20261231` test container, discover its
  loopback port and verify `hr_chan_retest` at revision `0025`.
- [ ] Run the existing opt-in smoke against this dedicated database and local SMTP
  11025, Mailpit HTTP 18025, ClamAV 13310 and MinIO 9100. Record the current TypeError
  from `flow_settings(mailpit_settings, cv_dir)` as Red evidence.
- [ ] Replace the stale positional directory argument with settings keyword overrides.
  Give the test a unique MinIO bucket; instantiate `EncryptedMinioStorage.from_connection`
  with local test connection values and the test CV key. Do not use `make_storage`,
  which requires a fake client, for this real storage smoke.
- [ ] Add scoped fixture cleanup for only the new bucket and its objects. Preserve
  unique email recipients, exact-message cleanup, loopback guards and secret masking.
- [ ] Run `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider
  tests/integration/test_apply_mailpit.py tests/integration/test_minio_storage.py`
  with the verified TEST_DATABASE_URL and TEST_MINIO_ENDPOINT configured.

Completion: real upload/storage/scanner/OTP/submission path and SMTP delivery pass.

## Task 3: Browser verification of recruitment to trainee login

Files: create `frontend/tests/e2e/recruitment-lifecycle.spec.ts`; adjust only stale
contracts in `frontend/tests/e2e/support.ts` if required by observed failures.
Private isolated-stack launch configuration stays under `backend/.local/`.

- [ ] Use a dedicated migrated browser database, isolated API/frontend ports, Mailpit,
  unique test MinIO buckets and explicitly configured real Google Calendar credentials.
  Keep production Gmail sending disabled on this isolated stack. Gate live Calendar
  lifecycle testing behind explicit environment configuration.
- [ ] Set up a distinct pending-review application and eligible HR/interviewer/manager
  through existing setup helpers; setup records never substitute HTTP responses.
- [ ] Drive the HR browser invitation UI, inspect actual API success and email receipt,
  open the response link in a separate candidate browser and confirm participation.
- [ ] Exercise reschedule and cancellation on an independent application, verify
  refreshed browser state and API persistence. Track all Calendar event IDs created
  by these records for exact cleanup.
- [ ] Exercise interview result, probation offer, candidate acceptance, Admin
  provisioning and trainee password setup/login using existing business APIs and
  browser controls. Assert actual roles and persisted probation linkage.
- [ ] Run `npm.cmd run test:e2e -- tests/e2e/recruitment-lifecycle.spec.ts
  tests/e2e/auth-dev-login.spec.ts tests/e2e/probation.spec.ts` with explicit isolated
  E2E settings. Keep traces/screenshots off around credentials, OTPs and response links.
- [ ] Fix only demonstrated defects within the approved existing contracts, with
  targeted regression coverage. If a business contract must change, update the design.
- [ ] Cancel only run-owned external events and stop this run's hidden processes.

Completion: real browser/API persistence is verified independently of unit stubs.

## Task 4: Controlled live Gmail delivery

Files: private run evidence/script under `backend/.local/`; existing Gmail adapter,
email templates and outbox behavior remain unchanged unless a reproducible defect appears.

- [ ] Obtain the controlled recipient from the user, or their explicit selection of
  the configured development mailbox. Do not use existing candidates as recipients.
- [ ] Render actual invitation/offer/account templates using run-owned test context
  and send only those messages through the configured Gmail adapter. Never start the
  general application outbox worker to perform this verification.
- [ ] Record provider acceptance without tokens, OTPs or message contents in logs.
  Report inbox receipt as user-verifiable when no authorized read scope is available.
- [ ] Reuse the already completed live Calendar create/Meet/update/cancel evidence;
  do not claim meeting admission without a separate successful browser join.

Completion: provider acceptance and any remaining inbox/meeting-admission limits are explicit.

## Task 5: Correct stale mock claims and final verification

Files: `README.md`, `docs/architecture/overview.md`,
`docs/business/implementation-notes.md`, `frontend/src/routes/routes.tsx` comments
only where inspection proves stale claims. Keep dormant WorkHandover unrouted.

- [ ] Correct claims that mounted probation, reporting, interviewer or public-job
  screens still consume bundled demonstration data. Describe the dormant handover
  feature accurately; retain test-only mock stores and explicit development adapters.
- [ ] Inspect production imports and the built bundle for mockStore/WorkHandover
  consumers. Verify empty/error states do not fabricate business rows or success.
- [ ] From backend run Ruff lint/format, targeted tests and full pytest with the
  verified test database and actual smoke dependencies. Record known independent
  Windows symlink and report-performance failures without weakening checks.
- [ ] From frontend run `npm.cmd test -- --maxWorkers=3` and `npm.cmd run build`,
  plus the browser tests above. Run `git diff --check` and inspect new files.
- [ ] Save a concise report with exact results, changed files, live-provider limits,
  preserved-data checks and isolated resource cleanup. Do not commit or deploy.
