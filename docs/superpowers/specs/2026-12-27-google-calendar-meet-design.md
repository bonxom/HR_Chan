# Real Google Calendar and Meet with One Organizer

## Goal and Context

Replace simulated Calendar and Meet in the existing interview workflows. The user
selected one Google organizer account on 2026-12-27. Gmail sending already has a real
transport; the local configuration still uses development SMTP. The user approved
this design and the implementation plan before implementation on 2026-12-28.

## Scope

Implement real event creation, availability lookup, rescheduling, cancellation and
unique Meet creation. Retain the existing application email outbox and response links.
Document Gmail and Calendar activation together. Template previews and isolated test
fixtures may retain clearly labelled fictional values. Per-user OAuth and personal
interviewer calendar access are excluded.

## Design and Alternatives

Use the configured Google OAuth account and its primary calendar as organizer. Set
GOOGLE_CALENDAR_ID to the explicit calendar ID, not the account-relative primary alias,
so persisted recovery work cannot silently switch calendars after a token change. Reuse
the existing backend OAuth configuration with a newly authorized refresh token covering
Gmail sending and Calendar event access. Tokens stay server-side. A separate calendar
provider setting selects real Google or explicitly opted-in development simulation;
missing real configuration returns a service error, never a synthetic Meet link.

The alternative of per-interviewer OAuth was not selected. Using one undifferentiated
free/busy result would incorrectly block every interviewer when any interview exists.
Instead, list organizer events with pagination and expanded recurring instances.
App-owned events carry private interviewer metadata: only matching interviews block
that interviewer. Ordinary busy organizer events block all interviewers; transparent
and cancelled events do not block. Database reservations remain authoritative for
application conflicts. The UI describes this as the shared organizer calendar, not
an interviewer's personal Google calendar. Company Gmail aliases remain app identities.

Create a Google event and request a fresh Meet conference for each interview. Use
stable operation/event identifiers for retries, conferenceDataVersion=1 and bounded
polling while conference creation is pending. Return success only with an actual
video entry point. API errors, unsupported Meet creation and polling timeout must
not queue an invitation with a fabricated or missing link.

Keep the existing reschedule behavior: create a replacement event and Meet, commit
the new interview details and email, then cancel the old event. Add durable cleanup
records for old or orphaned events when cancellation fails, including ambiguous
network outcomes. The worker retries those records with bounded backoff. Cancellation
of an already deleted event is idempotent; authentication and permission failures
must remain visible. Never interpret a provider failure as an empty calendar.

The app outbox sends candidate and interviewer messages. Do not add Google attendees
or generate additional Google invitation emails in this scope. Joining a real Meet
may require admission by the organizer; a live check must verify that experience.

## API Contract and Errors

Preserve existing invite, reschedule, cancel and schedule endpoint shapes. Provider
failures use the existing 503 calendar_unavailable contract. Database slot conflicts
remain 409 slot_conflict. Missing integration configuration must leave health and
unrelated APIs available. Add explicit provider/synchronization information to
interview responses if needed to label legacy simulation and suppress fake links.

## Storage and Migration

Add event provenance (provider and calendar identity) so old simulated event IDs
are never sent to the real Google adapter. Existing records are retained and marked
legacy simulation; their fake Meet links are not offered as working meeting links.
HR can reschedule an active legacy interview to create its real replacement. Do not
automatically recreate events or resend historical invitations on startup.

Persist cleanup operations with provider, calendar, event ID, retry state and timestamps.
Reconcile ambiguous create/commit results before deleting an event. New migrations
are additive and reviewed; applying them to an application database is a separate,
explicitly targeted operation. No existing data or fake SQLite store is deleted.

## Acceptance Criteria and Verification

- Real mode never instantiates a fake adapter or returns the sample Meet URL.
- Independent interviewers retain independent availability; external organizer busy
  events, recurring events, time zones and pagination are covered by tests.
- Each successful invitation contains the actual event's Meet link; pending/failed
  conference creation cannot produce a successful invitation.
- Reschedule and cancellation update app state and Google consistently, with durable
  cleanup on failure and no duplicate events from transport retries.
- Legacy events are labelled and cannot trigger deletion of unrelated Google events.
- Gmail, Calendar token refresh, revoked permissions, rate limits and network failures
  are tested with isolated transports. Test fixtures never send real messages.
- Run backend tests and Ruff, frontend behavior tests and build, and migration tests
  against a verified dedicated database. Locate required TDD and verification skills
  before implementation; report missing tooling rather than claiming execution.
- Update README and the email setup guide with Calendar API enablement, required
  OAuth scopes, provider configuration, legacy handling and operator checks.
- Live acceptance requires supplied OAuth credentials and deliberate authorization
  to create events/send mail: invite, open Meet, reschedule and cancel. Report this
  separately from passing automated tests. Do not commit, deploy or send live mail
  as part of design preparation.

## Provider References

- [Create events](https://developers.google.com/workspace/calendar/api/guides/create-events)
- [Insert events and conference data](https://developers.google.com/workspace/calendar/api/v3/reference/events/insert)
- [Event resource and conference status](https://developers.google.com/workspace/calendar/api/v3/reference/events)
