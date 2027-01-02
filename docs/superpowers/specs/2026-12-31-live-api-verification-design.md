# Live API verification and remaining demonstration data

## Goal and Context

The user requested browser/live integration verification and replacement of remaining
demonstration data with real APIs. Preserve existing local work and business data.

Source inspection on 2026-12-31 found that all business screens mounted by
`frontend/src/routes/routes.tsx` already use API modules. This includes probation,
trainee provisioning and probation reports, despite stale README statements.
`frontend/src/test/mockStore.ts` has no production consumers. The remaining hardcoded
business screen is `frontend/src/features/admin/WorkHandover.tsx`; it has no route,
navigation entry or backend handover API. It currently reports success after merely
removing a local array item and must not be exposed as a working feature.

Live observations:

- Local API health returns 200, readiness 503 and public jobs 500.
- Headless Chromium against the running frontend confirms the public jobs 500.
  An unauthenticated refresh returns 401, which is expected.
- The existing application PostgreSQL container cannot start: Windows refuses its
  published localhost port 55437. Its data must be preserved.
- Configuration selects Gmail API and direct Google Calendar, with credentials
  present. A real read-only Calendar request succeeds outside the network sandbox.
- A controlled live Calendar test also created a real Meet, fetched the created
  event, changed its start time, fetched and verified the changed time, then deleted
  the same event and verified cancellation. It added no attendees and sent no Google
  notifications. Evidence: `backend/.local/live-calendar-check-20261231.json`.
  This does not establish browser admission to the meeting or Gmail delivery.
- Provisioning mode is `domain`; existing approved development mailbox identities
  must remain unchanged. Enabling Gmail-alias provisioning globally would change
  business behavior and is not implied by verifying real APIs.

## Scope

Recommended scope is restoring and verifying existing implemented flows, fixing
the broken live Mailpit smoke, and removing misleading claims that mounted screens
still use mock data. Keep synthetic unit-test fixtures and explicitly isolated E2E
setup data: they are not application fallback data.

Work handover requires a separate scope decision. The preferred boundary is to keep
this unimplemented screen unavailable, without inventing an API or silently showing
an empty successful result. If the user wants UC5.09 implemented now, extend the
design with its administrative contract, eligibility, concurrency, audit and calendar
recovery rules before implementation.

## Requirements and Expected Behavior

1. Restore local database connectivity using an available loopback port and the
   existing verified data volume. Never attach two running PostgreSQL instances to
   the same data directory. Retain the original stopped container and configuration
   for rollback; restart only this workspace's API after updating its connection.
2. Verify database identity, migration revision and baseline row counts before
   business mutations. Do not truncate, reseed, reset passwords or resend existing
   queued mail on the application database. Use a dedicated database for E2E tests.
3. Exercise real browser-to-backend requests for job listing, HR invitation,
   candidate response, reschedule/cancel, probation offer and trainee provisioning.
   Verify persistence by refreshing and querying authorized APIs. Do not use response
   stubs as evidence for those flows.
4. Fix the opt-in Mailpit smoke to use the current settings helper and real MinIO
   adapter with a dedicated test bucket. Exercise actual ClamAV and SMTP delivery.
   Preserve the loopback guard and clean up only objects/messages created by the run.
5. Live Gmail and Calendar writes use a clearly named test run, an explicitly chosen
   test recipient and only new run-owned records/events. Deliver only this run's
   outbox entries. Never drain the application's entire pending queue.
6. Report Gmail send acceptance separately from inbox receipt, and Meet URL creation
   separately from actually joining a meeting. Record provider failures without
   exposing OAuth secrets, response tokens, OTPs or personal message content.
7. All reachable business lists and counters continue to read real APIs. Loading,
   empty and error states must never substitute sample rows or report fake success.
8. Preserve existing domain-based and Gmail-alias provisioning modes and their
   authorization rules. Test both without silently switching the user's environment.

## Alternatives

- Restore and verify current routed features first (recommended): directly addresses
  the broken running application and avoids adding unrelated business contracts.
- Implement UC5.09 handover as well: replaces the remaining dormant mock screen but
  adds a new backend feature, requiring its own agreed contract and acceptance cases.
- Remove all fakes, including test doubles: rejected because it makes unit tests
  dependent on live accounts without improving application data correctness.

## API and Data Impact

The recommended scope adds no business API or schema. Existing endpoints remain
authoritative. Only local connection configuration, verification scripts/tests and
stale documentation need changes unless browser testing demonstrates a concrete
implementation defect. Any defect that changes a business contract expands this
design before implementation.

## Acceptance and Verification

- Local readiness and public job API succeed against the preserved application DB.
- Browser E2E covers current business flows against a separately migrated database.
- Mailpit smoke passes with actual storage/scanner/SMTP dependencies.
- Controlled live Gmail send and Calendar create/update/cancel results are reported
  individually; inbox and Meet admission limits remain explicit.
- Inspect production imports for test/mock stores and inspect routes for hardcoded
  business data. Update stale README/architecture claims to match verified code.
- Run targeted backend/frontend tests, Ruff, TypeScript build and relevant E2E.
  Record the prior report performance threshold failure and Windows symlink limitation
  independently; do not weaken thresholds or replace real providers to make tests pass.

## Decisions Needed Before Implementation

- Approve the recommended existing-feature scope or include the separate UC5.09 API.
- Identify the test recipient mailbox for deliberate live email delivery. Never infer
  that an arbitrary existing candidate is an authorized test recipient.

Project workflow requires approval of this design before producing an implementation
plan, and agreement on that plan before application/configuration changes. No commit,
push or deployment is included.
