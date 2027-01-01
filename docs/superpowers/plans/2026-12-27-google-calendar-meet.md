# Real Google Calendar and Meet Implementation Plan

## Goal and References

Implement the approved [single-organizer design](../specs/2026-12-27-google-calendar-meet-design.md).
Follow [backend conventions](../../engineering/conventions/backend.md),
[database safeguards](../../engineering/conventions/database.md) and
[testing requirements](../../engineering/conventions/testing.md).
Execute inline using the available executing-plans skill after plan approval.

## Constraints and Dependencies

- Preserve the existing uncommitted Gmail/alias/OTP implementation and all unrelated edits.
- Do not commit, deploy, apply migrations to application data or send live mail.
- Use existing httpx and SQLAlchemy dependencies; keep secrets in backend configuration.
- Use one organizer primary calendar. App events block their assigned interviewer;
  external busy events block everyone. Do not read personal calendars for Gmail aliases.
- Real credentials are not currently configured. Automated tests use isolated transports.
- The required test-driven-development and verification-before-completion SKILL.md
  files were not found. On 2026-12-28 the user approved using the repository Red/Green
  and verification rules instead, together with this plan.
- Each code task observes a relevant failing test before implementation, then reruns it.
- Database tests require a separately verified migrated test database; never reuse the
  application database or invoke the production worker for verification.

## Task 1: Provider Configuration and OAuth Transport

Files: modify backend/src/app/core/config.py, backend/src/app/integrations/factories.py,
backend/src/app/integrations/google_workspace/client.py and backend/.env.example;
create backend/src/app/integrations/google_workspace/google_api.py and
backend/tests/unit/test_google_calendar_api.py.

- [x] Test real/fake/disabled provider selection, absent credentials and health independence.
- [x] Run from backend: `.venv/Scripts/python.exe -m pytest -q tests/unit/test_google_calendar_api.py`.
- [x] Add CALENDAR_PROVIDER with disabled default and explicit google/fake options.
  Real mode consumes existing GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET and
  GOOGLE_REFRESH_TOKEN, plus the explicit primary-calendar ID in GOOGLE_CALENDAR_ID.
  Never fall back to fake when real mode is unavailable.
- [x] Implement GoogleCalendarWorkspace with injectable httpx transport, cached access
  tokens, synchronized refresh, one refresh retry after 401, bounded timeouts and
  sanitized GoogleWorkspaceError failures for quota/auth/network errors.
- [x] Keep IGoogleWorkspace.free_busy, create_event, update_event and cancel_event
  callable by existing code; add explicit provider/calendar identity to event results.
- [x] Rerun targeted tests, including tests/unit/test_google_workspace.py and
  tests/unit/test_gmail_api.py. Completion: provider selection cannot silently simulate.

## Task 2: Real Availability and Meet Creation

Depends on task 1. Files: google_api.py and test_google_calendar_api.py;
backend/src/app/core/interview_scheduler.py;
backend/src/app/modules/interviews/schedule_service.py.

- [x] Add failing tests for paginated recurring/all-day events, UTC boundaries,
  cancelled/transparent events, two interviewers and organizer-owned external busy time.
- [x] Add failing tests for conference pending-to-success, permanent failure, timeout,
  missing video entry point and duplicate insert reconciliation.
- [x] Run the task 1 targeted command and record the expected failures.
- [x] Read events with singleEvents=true, timeMin/timeMax and every nextPageToken.
  Tag app events with private application ownership and interviewer identity metadata.
  Filter app busy intervals by interviewer, but include external organizer busy events.
- [x] Create distinct conference requests using conferenceDataVersion=1. Retain one
  operation/event ID across transport retries, reconcile insert conflicts with GET,
  and poll boundedly for an actual video URI. Never manufacture a meeting URL.
- [x] Expose optional operation IDs to orchestration so task 4 can persist intent
  before outbound creation. Cancellation treats verified absent/deleted events as
  success and preserves permission failures.
- [x] Rerun the targeted tests. Completion: API simulations prove real HTTP contracts,
  isolated interviewer availability and absence of fake meeting success paths.

## Task 3: Event Provenance and Durable Operations

Depends on task 1. Files: backend/src/app/modules/interviews/models.py;
create backend/src/app/modules/interviews/calendar_operations.py,
backend/alembic/versions/0023_calendar_provenance.py and
backend/tests/integration/test_calendar_operations.py;
modify backend/alembic/env.py only if model registration requires it.

- [x] Test migration preserves interviews, marks old events as fake, and stores cleanup
  and creation intent without changing existing application statuses.
- [x] Run from backend: `.venv/Scripts/python.exe -m pytest -q tests/integration/test_calendar_operations.py`.
- [x] Add interview event provider and calendar identity. Add operation records with
  unique operation/event identity, provider, calendar, state, attempts, next retry,
  timestamps and related interview/application when known.
- [x] Define operation states for creation intent, linked success, cleanup pending and
  cleaned. Persist creation intent in a separate short transaction before network I/O.
  Claim retry work with row locks; reconcile references before orphan deletion.
- [x] Review upgrade/downgrade SQL and confirm migration number is still unused.
  Apply only to the verified test database and rerun tests.
- [x] Completion: restart-safe intent/cleanup and unambiguous provider routing are proven.

## Task 4: Wire Interview Lifecycle and Recovery

Depends on tasks 2 and 3. Modify backend/src/app/modules/applications/invitation_service.py,
backend/src/app/modules/interviews/manage_service.py,
backend/src/app/modules/responses/interview_handler.py,
backend/src/app/modules/responses/calendar_sync.py and backend/src/app/worker.py.
Tests: backend/tests/integration/test_interview_invitation.py,
test_interview_manage.py, test_interview_responses.py and test_calendar_operations.py.

- [x] Add failures for real Meet propagation into email, legacy rescheduling, ambiguous
  commit, network timeout after insert, failed old-event deletion and worker restart.
- [x] Run from backend: `.venv/Scripts/python.exe -m pytest -q tests/integration/test_interview_invitation.py tests/integration/test_interview_manage.py tests/integration/test_interview_responses.py tests/integration/test_calendar_operations.py`.
- [x] Persist intent, call the provider, write provenance and real link, and link the
  operation on successful DB commit. Queue invitation only after Meet exists.
- [x] Preserve replacement-event rescheduling and candidate response-token rules.
  Persist old-event cleanup in the same transaction as replacement. Route cleanup by
  stored provenance; never submit legacy fake IDs to Google.
- [x] Recover unlinked creation intents by checking DB references and Google state;
  retry pending cancellation with bounded backoff. Surface unresolved failures to HR.
- [x] Run the targeted command again. Completion: failures leave recoverable work,
  and no fake or incomplete Meet link enters a new business email.

## Task 5: Honest Calendar and Legacy Meeting UI

Depends on tasks 3 and 4. Modify backend/src/app/modules/interviews/schemas.py,
service.py and schedule_service.py; backend/src/app/modules/responses/schemas.py
and service.py; frontend/src/features/interviews/types.ts, api.ts,
SchedulePicker.tsx, InterviewerDashboard.tsx and InterviewerEvaluationModal.tsx;
frontend/src/features/responses/types.ts and ResponsePage.tsx.
Tests: frontend/src/features/interviews/InterviewCalendar.test.tsx, api.test.ts,
frontend/src/features/responses/ResponsePage.test.tsx;
backend/tests/integration/test_interview_schedule_api.py.

- [x] Test legacy fake meetings display a simulation/unavailable explanation with no
  working Meet button; real meetings retain their link and schedule actions.
- [x] Run from frontend: `npm.cmd test -- --maxWorkers=2 src/features/interviews/InterviewCalendar.test.tsx src/features/interviews/api.test.ts src/features/responses/ResponsePage.test.tsx`.
- [x] Return calendar provider information in interview/response views, suppress fake
  links server-side and show concise Vietnamese status text. Label busy blocks as
  organizer/shared calendar rather than personal interviewer Google calendars.
- [x] Rerun frontend tests and backend schedule API tests. Completion: simulated
  historical data cannot be mistaken for an operational meeting.

## Task 6: Activation Documentation and Final Verification

Depends on all code tasks. Modify README.md, docs/EMAIL_DEMO_SETUP.md,
docs/guides/local-development.md and docs/architecture/overview.md.

- [ ] Document Calendar API enablement, calendar.events OAuth access in addition to
  gmail.send, refresh-token reauthorization, CALENDAR_PROVIDER=google and primary
  organizer ownership. Explain alias identities, organizer external busy blocks,
  legacy rescheduling and Meet admission checks.
- [ ] Verify required OAuth scopes against current official provider documentation
  and actual adapter endpoints before publishing configuration instructions.
- [ ] Explain explicit development fake mode, disabled mode, no automatic historical
  mail delivery and how queued mail recipients must be reviewed before activation.
- [ ] From backend run `.venv/Scripts/python.exe -m ruff check .`,
  `.venv/Scripts/python.exe -m ruff format --check .` and
  `.venv/Scripts/python.exe -m pytest -q` with only the verified test DB configured.
- [ ] From frontend run `npm.cmd run typecheck`, `npm.cmd run build` and
  `npm.cmd test -- --maxWorkers=3`.
- [ ] Run `git diff --check`, inspect new files and review migration SQL, links and
  documentation against the final implementation. Report pre-existing failures separately.
- [ ] Report automated results, skipped tests and outstanding live activation. Live
  acceptance requires authorized credentials and intentional events/mail: invite,
  receive email, join Meet, reschedule and cancel. Do not claim this passed from mocks.
