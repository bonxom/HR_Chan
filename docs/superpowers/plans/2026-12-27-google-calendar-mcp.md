# Google Calendar MCP Implementation Plan

## Goal and References

Spec: [Google Calendar MCP design](../specs/2026-12-27-google-calendar-mcp-design.md).
Conventions: [backend](../../engineering/conventions/backend.md),
[database](../../engineering/conventions/database.md),
[testing](../../engineering/conventions/testing.md).

Outcome: with MCP settings present, interview events (with Meet links) and probation
task events are created, moved and removed on Google Calendar through
`calendarmcp.googleapis.com`; without them the fake calendar keeps working unchanged.

Branch `feat/google-calendar-mcp` from `main` (`58a991e`).

## Constraints and Dependencies

- Unchanged: HTTP routes and schemas, the frontend, `FakeGoogleWorkspace` behaviour
  for existing tests, the interview compensation and orphan-retry logic.
- Task 0 needs a real organizer account set up by the user (Google Cloud project,
  both APIs enabled, OAuth client with the "AI-powered agent" box, refresh token).
  Tasks 1–7 can proceed with mocks while that is pending; Task 8 needs it again.
- Integration tests need the Docker PostgreSQL (`TEST_DATABASE_URL`).
- No new dependency: `httpx` is already used by the LLM adapter.

## Task 0: Spike with a real account

Files: `backend/scripts/google_mcp_spike.py` (not committed), user-supplied
credentials in the shell environment only.

- [ ] Refresh an access token and call `tools/list` on `/mcp/v1`; record the protocol
  version header and response format (JSON or SSE).
- [ ] Call `create_event` (with `addGoogleMeetUrl`), `list_events` on a shared
  interviewer calendar, `update_event` and `delete_event` on the organizer's event.
- [ ] Record whether any call asks for approval (elicitation) and the exact result
  shapes (event id, `conferenceData.videoEntryPoint.uri`, error payloads).
- Done when: all four calls succeed without approval, or the user is told and the
  spec is updated before Task 2 continues (fallback `/mcp/v1self`).

## Task 1: Settings and authorise CLI

Files: `backend/src/app/core/config.py`, `backend/src/app/cli.py`,
`backend/.env.example`; tests `backend/tests/unit/test_config.py`,
`backend/tests/unit/test_cli_google_authorize.py`.

- [ ] Tests: the four settings parse; `client_secret`/`refresh_token` are `SecretStr`;
  a partial set (URL without token, and so on) raises a validation error; none set is
  valid. CLI builds the consent URL with both scopes, `access_type=offline`,
  `prompt=consent`, exchanges the code via a mocked token endpoint and prints the
  refresh token without logging it.
- [ ] Run `uv run pytest tests/unit/test_config.py tests/unit/test_cli_google_authorize.py -q`
  → fails (settings and command missing).
- [ ] Add settings with a model validator; add `google-authorize` subcommand
  (loopback `http.server` on a free port, `webbrowser.open`, code exchange with `httpx`).
- [ ] Rerun → Green; `uv run ruff check . && uv run ruff format --check .`.

## Task 2: MCP JSON-RPC client and token cache

Files: `backend/src/app/integrations/google_workspace/mcp_client.py`; test
`backend/tests/unit/test_google_mcp_client.py`.

Supplies `GoogleMcpClient.call_tool(name, arguments) -> dict` to Task 3.

- [ ] Tests with `httpx.MockTransport`: request is JSON-RPC 2.0 `tools/call` with the
  bearer token and headers; JSON and SSE responses both return `structuredContent`
  (or parsed text content); `isError`, JSON-RPC error, 4xx/5xx and timeout raise
  `GoogleWorkspaceError` with a short code; 401 refreshes once and retries once;
  token reused until 60 s before expiry; an elicitation request is declined and
  raises `approval_required`; arguments and responses never appear in logs.
- [ ] Run `uv run pytest tests/unit/test_google_mcp_client.py -q` → fails (module missing).
- [ ] Implement the client (shared `httpx.AsyncClient`, `asyncio.Lock` around refresh).
- [ ] Rerun → Green; ruff.

## Task 3: `McpGoogleWorkspace` adapter for interviews

Files: `backend/src/app/integrations/google_workspace/mcp_workspace.py`,
`client.py` (protocol), `backend/src/app/integrations/factories.py`; tests
`backend/tests/unit/test_google_mcp_workspace.py`,
`backend/tests/unit/test_factories.py`.

- [ ] Tests (client stubbed): `create_event` sends summary `Phỏng vấn – <title>`,
  local times with `timeZone: Asia/Ho_Chi_Minh`, interviewer attendee,
  `addGoogleMeetUrl: true`, `notificationLevel: NONE`, and maps id and Meet link; a
  response without a Meet link raises. `free_busy` pages through `list_events` per
  email and drops cancelled and free events; all-day events cover the whole company
  day. `cancel_event` calls `delete_event`; a not-found error counts as success.
  `update_event` sends start and end. Factory returns the MCP adapter when configured
  and the SQLite fake otherwise.
- [ ] Run `uv run pytest tests/unit/test_google_mcp_workspace.py tests/unit/test_factories.py -q`
  → fails.
- [ ] Implement the adapter and factory selection.
- [ ] Rerun → Green; run the existing interview suites unchanged:
  `uv run pytest tests/integration/test_interviews*.py tests/integration/test_application_review.py -q`.

## Task 4: Batched busy check in the scheduler

Files: `backend/src/app/core/interview_scheduler.py`; test
`backend/tests/unit/test_interview_scheduler.py` (or the existing scheduler test file).

- [ ] Tests: `free_slots` over five working days calls `free_busy` once; slots
  overlapping a busy interval are excluded, others kept; `validate` for a single slot
  still calls `free_busy` for that slot; a `GoogleWorkspaceError` still propagates.
- [ ] Run the targeted test → fails (called once per slot today).
- [ ] Read busy intervals once for `[first opening, last closing]` of the range and pass
  them to an internal `_check(interviewer, start, now, busy)` shared with `validate`.
- [ ] Rerun → Green; rerun reschedule-suggestion and schedule-calendar tests.

## Task 5: All-day events in both adapters

Files: `client.py` (`IGoogleWorkspace`, `FakeGoogleWorkspace`), `sqlite_fake.py`,
`mcp_workspace.py`; tests in the two adapter test files.

- [ ] Tests: `create_all_day_event` / `update_all_day_event` on the fake store the days
  and appear as busy for the trainee; on the MCP adapter they send `allDay: true`,
  first day and the day after the last day, attendee, description,
  `notificationLevel: NONE`.
- [ ] Run targeted tests → fail; implement; rerun → Green.

## Task 6: Migration 0022 and task model

Files: `backend/alembic/versions/0022_probation_task_calendar.py`,
`backend/src/app/modules/probation/models.py`; test
`backend/tests/integration/test_migrations.py` (existing pattern) or a new
`test_probation_task_calendar_migration.py`.

- [ ] Test: upgrade adds `calendar_event_id`, `calendar_synced_version` (both NULL for
  existing rows) and the partial index; downgrade to `0021` removes them; upgrade again.
- [ ] Run → fails; write migration and model columns; rerun → Green.

## Task 7: Probation calendar sync worker

Files: `backend/src/app/modules/probation/calendar_sync.py`,
`backend/src/app/modules/probation/repository.py`, `backend/src/app/worker.py`; test
`backend/tests/integration/test_probation_calendar_sync.py`.

- [ ] Tests (PostgreSQL, fake adapter with failure switches): a new task gets an event
  and `calendar_synced_version = version`; editing title, description, start or due
  updates it once; deleting the task deletes the event and clears the id; concluding
  the probation deletes events of its remaining tasks; a failing call leaves the row
  pending and the next run succeeds; task endpoints still succeed while the adapter
  fails; tasks of other probations are untouched.
- [ ] Run `uv run pytest tests/integration/test_probation_calendar_sync.py -q` → fails.
- [ ] Implement repository queries (pending tasks with trainee email, mark synced,
  clear id), the sync service (bounded batch, per-task error isolation, no task
  content in logs) and a 60-second worker job built from `build_google_workspace`.
- [ ] Rerun → Green; rerun `tests/integration/test_probation*.py`.

## Task 8: Manual check with the real account

- [ ] Configure the four settings locally, run API, worker and frontend.
- [ ] Check every item of acceptance criterion 7 in the spec: invite (event and Meet
  link on the interviewer's calendar), reschedule, cancel, busy red dot and blocked
  slot, probation task appears and disappears within a minute.
- [ ] Record the results in the PR description.

## Final Verification and Handoff

From `backend/`:

```sh
uv run ruff check . && uv run ruff format --check .
TEST_DATABASE_URL=postgresql+asyncpg://hr_chan:local_dev_only@127.0.0.1:5432/hr_chan_test uv run pytest -q
uv run alembic upgrade head && uv run alembic downgrade 0021 && uv run alembic upgrade head
```

Frontend is unchanged, so its suites are not rerun.

Documentation: `backend/.env.example`, `docs/guides/local-development.md` (Google
Cloud setup, authorise CLI, calendar sharing), `docs/architecture/overview.md`
(calendar adapter and probation sync job), `docs/TIEN_DO_DU_AN.md`. Review the diff,
check links, commit without the user's `team.jpg`, open the PR.
