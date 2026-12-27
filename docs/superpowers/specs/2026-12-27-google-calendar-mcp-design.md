# Google Calendar MCP Design

## Goal and Context

Interview scheduling already calls a calendar through `IGoogleWorkspace`
(`backend/src/app/integrations/google_workspace/client.py`): `free_busy`,
`create_event`, `update_event`, `cancel_event`. The only implementation wired today is
`SqliteFakeGoogleWorkspace`, a local SQLite file, so no real calendar event or Google
Meet link is ever created.

This change adds a real implementation that calls Google's remote Calendar MCP
server (`https://calendarmcp.googleapis.com/mcp/v1`) from the backend, and puts
probation tasks on the trainee's Google Calendar.

Actors:

- HR invites, reschedules and cancels interviews; the month calendar shows the
  interviewer's busy times.
- The interviewer and the trainee receive events on their Google Calendar.
- One Google account owned by the organisation (the *organizer account*) authorises
  the app once; every event is created on its primary calendar with the interviewer
  or trainee as attendee.

The LLM does not call the MCP server. The backend calls MCP tools directly and
deterministically, like any other adapter; existing business rules, approvals and
tests stay as they are.

## Scope

Included:

- `McpGoogleWorkspace`, an `IGoogleWorkspace` adapter over the Calendar MCP server,
  selected by configuration. With no MCP configuration the fake stays in use, so
  local development, CI and tests are unchanged.
- OAuth for the organizer account: a one-time CLI that obtains a refresh token, and
  access-token refresh at runtime.
- Interviews: create the event with a Meet link on invite and reschedule, delete it
  on cancel and in the existing compensation and orphan-retry paths, read the
  interviewer's busy times for validation, slot suggestions and the month calendar.
- Fewer calendar calls when suggesting slots: busy times are read once per day range
  instead of once per 30-minute candidate slot.
- Probation tasks: an all-day event per task on the organizer calendar with the
  trainee as attendee, kept in step with task create, edit and delete by a worker.

Excluded:

- Service accounts and domain-wide delegation.
- Letting the LLM choose calendar actions (tool-calling).
- Candidate as an attendee (candidates keep getting the Meet link by email as now).
- Two-way sync: changes made directly in Google Calendar are not read back.
- Migrating events from the fake calendar.

Dependencies and constraints:

- A Google Cloud project with the Google Calendar API (`calendar-json.googleapis.com`)
  and Calendar MCP API (`calendarmcp.googleapis.com`) enabled, and an OAuth client with
  "Use this client for an AI-powered agent" selected. Without that box Google rejects
  the token.
- Scopes: `calendar.events` and `calendar.events.readonly`.
- Reading another person's busy times works only when that calendar is shared with
  the organizer account (at least free/busy). This must be true for every interviewer.
- The organizer account must be a real Google account; seeded `@sis.hust.edu.vn`
  accounts work only if those mailboxes exist in Google.

## Requirements and Expected Behavior

### Configuration

New settings (all empty by default):

| Setting | Meaning |
| --- | --- |
| `GOOGLE_CALENDAR_MCP_URL` | MCP endpoint, normally `https://calendarmcp.googleapis.com/mcp/v1` |
| `GOOGLE_OAUTH_CLIENT_ID`, `GOOGLE_OAUTH_CLIENT_SECRET` | OAuth client of the organizer account |
| `GOOGLE_OAUTH_REFRESH_TOKEN` | Refresh token from the authorise CLI |
| `GOOGLE_CALENDAR_TIMEOUT_SECONDS` | Per-call timeout, default 10 |

`build_google_workspace` returns `McpGoogleWorkspace` when the URL and all three
OAuth values are set; the fake when none are set; and fails at startup when only some
are set (a partial configuration is a mistake, not a fallback).

### Authorise CLI

`uv run python -m app.cli google-authorize` opens the consent page for the scopes
above with a loopback redirect, exchanges the code (`access_type=offline`,
`prompt=consent`) and prints the refresh token once. It never writes the token to disk
or logs.

### Interview calendar

- **Invite** (`invitation_service.invite`): `create_event` calls the MCP tool
  `create_event` with the interview start and end in `Asia/Ho_Chi_Minh`, the summary
  `Phỏng vấn – <job title>`, the interviewer as attendee, `addGoogleMeetUrl: true`
  and `notificationLevel: NONE` (the app already sends its own emails). The returned
  event `id` becomes `google_event_id`; `conferenceData.videoEntryPoint.uri` becomes
  `meet_link`. No candidate name, email or phone goes to Google.
- **Reschedule**: unchanged flow (new event, then cancel the old one); both calls go
  through MCP.
- **Cancel**: `cancel_event` calls `delete_event`. A missing event (already deleted)
  counts as success. Every existing failure path keeps its behaviour: compensation,
  `orphaned_calendar_events` retry with backoff, HR reminder.
- **Busy times**: `free_busy(emails, start, end)` calls `list_events` with
  `calendarId` = each email, `startTime`/`endTime`, following `nextPageToken`. It
  returns the intervals of events that are not `cancelled` and not marked free
  (`availability`). All-day events count as busy for their whole day in company time.
- When a calendar cannot be read (no sharing, network, token error), the adapter
  raises `GoogleWorkspaceError`; existing code already turns that into 503
  `calendar_unavailable` or a failed slot check. It never treats an unreadable
  calendar as free.
- **Fewer calls**: `InterviewScheduler.free_slots` reads busy times once for the
  whole range and checks each candidate slot against that list. `validate` for a
  single slot still asks the calendar right before booking, so a slot freed or taken
  in the meantime is detected.

### Probation task calendar

- Each live task has an all-day event from `starts_on` to the due day (company time,
  inclusive), summary `Thử việc: <task title>`, description with the due time and a
  link to `/app/trainee`, the trainee as attendee, `notificationLevel: NONE`.
- Task create, edit and delete never call Google. A worker job, every 60 seconds,
  syncs tasks of `ONGOING` probations:
  - no event yet → `create_event`;
  - task changed since last sync (title, description, `starts_on`, `due_at`) →
    `update_event`;
  - task deleted, or probation concluded → `delete_event`, then clear the stored id.
- A failed call is logged and retried on the next run; task actions are never blocked
  or rolled back by Google failures.
- With the fake configuration the job writes to the fake calendar like interviews do.

### MCP protocol handling

- JSON-RPC 2.0 `tools/call` over Streamable HTTP POST with
  `Accept: application/json, text/event-stream`, the MCP protocol-version header and
  `Authorization: Bearer <access token>`. Both a JSON body and an SSE stream response
  are read.
- A tool result with `isError: true`, a JSON-RPC error, HTTP 4xx/5xx or a timeout
  raises `GoogleWorkspaceError` with a short code; tool arguments and responses are
  not logged.
- If the server asks for user approval (elicitation), the adapter declines and raises
  `GoogleWorkspaceError("approval_required")`. The first implementation task checks
  with a real account that `create_event`, `list_events` and `delete_event` on events
  the organizer owns do not require approval; if `delete_event` does, the spec is
  updated before continuing (fallback: switch to `/mcp/v1self` and cancel by updating
  the event instead).
- Access tokens are cached in memory until 60 seconds before expiry; a 401 refreshes
  once and retries once.

## Design and Alternatives

- **Backend adapter (chosen)** keeps calendar calls deterministic and testable behind
  the existing `IGoogleWorkspace` seam; the services do not change except the
  scheduler's batching. **LLM tool-calling** was rejected: hard to test, and it would
  let the model change calendars without a human approving, unlike every other agent.
- **MCP over HTTP with `httpx` (chosen)** matches the LLM adapter: one small JSON-RPC
  client, mocked with `httpx.MockTransport` in tests. The official `mcp` Python SDK
  was considered; it adds a dependency and session handling the stateless server
  does not need. Calling the Calendar REST API directly would be simpler but is not
  what the task asks for.
- **One organizer account (chosen)** works with a personal Google account for the
  demo. Domain-wide delegation would write straight to each person's calendar and read
  busy times without sharing, but needs a Workspace admin.
- **Worker sync for probation tasks (chosen)** keeps task endpoints fast and immune to
  Google outages, and repairs missed calls automatically. Calling Google inside the
  task endpoints would need compensation like the interview flow for every edit.

Layers: `integrations/google_workspace/mcp_client.py` (JSON-RPC and token),
`mcp_workspace.py` (`IGoogleWorkspace` mapping), `integrations/factories.py`
(selection), `core/interview_scheduler.py` (batched busy check),
`modules/probation/calendar_sync.py` with repository queries in
`modules/probation/repository.py`, `worker.py` (job), `cli.py` (authorise command).

`IGoogleWorkspace` gains three methods for the task sync, implemented by both the fake
and the MCP adapter:

```python
async def create_all_day_event(self, email, first_day, last_day, title, description) -> str
async def update_all_day_event(self, event_id, first_day, last_day, title, description) -> None
# cancel_event is reused for deletion
```

## API Contract and Errors

No new HTTP routes and no change to request or response schemas. Existing errors keep
their codes: 503 `calendar_unavailable` when the calendar cannot be read, 409
`slot_conflict` when the slot is busy, and the existing compensation behaviour when
event creation or cancellation fails.

## Storage and Migration

Migration `0022_probation_task_calendar`:

- `probation_tasks.calendar_event_id text NULL`
- `probation_tasks.calendar_synced_version integer NULL` — the task `version` the
  event reflects; a sync is due when it differs from `version` or the id is missing.
- Partial index on tasks that need a sync.

Existing tasks start unsynced and get events on the first worker runs. Downgrade drops
the columns; events already created in Google stay there and must be removed by hand.
Interviews need no migration (`google_event_id`, `meet_link` already exist).

## Acceptance Criteria and Verification

1. With no MCP settings, the app behaves exactly as today (fake calendar); the full
   backend suite passes unchanged.
2. Partial MCP settings fail startup with a clear message (unit test).
3. Adapter unit tests with `httpx.MockTransport` cover: `create_event` arguments and
   Meet-link mapping, `list_events` pagination and busy filtering (cancelled, free,
   all-day), `delete_event` including already-deleted, tool error, JSON-RPC error,
   SSE response, timeout, 401 refresh-and-retry, approval request declined.
4. Scheduler test: suggesting slots over a week calls `free_busy` once per range,
   not once per slot; a busy interval still blocks the slots it overlaps.
5. Probation sync tests (integration, PostgreSQL): create, edit, delete and
   conclusion lead to create, update and delete calls; a failing call is retried on
   the next run; task endpoints succeed while the calendar fails.
6. Migration `0022` upgrade → downgrade → upgrade.
7. Manual check with a real organizer account (opt-in, not in CI): invite creates an
   event with a working Meet link on the interviewer's calendar; reschedule moves it;
   cancel removes it; a busy event on the interviewer's calendar shows a red dot and
   blocks the slot; a new probation task appears on the trainee's calendar within a
   minute and disappears when deleted.
8. `ruff check`, `ruff format --check`, backend `pytest`; frontend untouched.
9. Docs: `.env.example`, `docs/guides/local-development.md` (Google setup and
   authorise CLI), `docs/architecture/overview.md`, `docs/TIEN_DO_DU_AN.md`.
