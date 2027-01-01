# Integrate published main with local Google Workspace work

The user authorized merging main into the local workspace while retaining the
existing Gmail, Calendar/Meet and development mailbox functionality.

## Preservation and compatibility

- Preserve published main history through `2fd92d7` and its security, UI, worker
  and Google Calendar MCP changes. Keep direct Google API support available.
- Explicit CALENDAR_PROVIDER wins: disabled, fake, google or mcp. A complete
  existing MCP configuration without this selector retains MCP behavior; missing
  configuration never silently enables simulation.
- Keep main's published migrations 0021 and 0022. The previously unpublished local
  alias, OTP delivery and calendar provenance migrations become 0023, 0024, 0025.
- Existing local databases with the old 0023 chain must not run normal upgrade
  until reconciled. The one-time reconciliation module verifies the database name
  and old schema, adds main's two migrations, compares contents of every old table
  and the alias sequence, then advances the version in one transaction.
- Restore the local fixture's outdated AI source constraint to the published 0014
  API/WORKER/PUBLIC contract. No existing business rows are rewritten.
- Direct API calendar recovery remains provider-bound. The upstream unscoped
  orphan queue is only processed by the legacy fake/MCP providers. Direct API
  probation task events are all-day and transparent, so they do not block all
  interview slots on the shared organizer calendar.

## Execution and verification

1. Preserve tracked/untracked changes and a PostgreSQL dump under ignored
   backend/.local storage; integrate in a detached worktree first.
2. Resolve textual conflicts and test combined provider interfaces. The new
   direct-API all-day test failed before compatibility methods were added.
3. Upgrade a clean isolated test database and rehearse reconciliation on a restored
   copy of the demo database. Verify wrong-target and repeated runs are rejected.
4. Run backend and frontend tests, lint, formatting and build. Inspect changes
   and preserve work created after the original snapshot.
5. Stop only this workspace's API/workers before taking the final database backup.
   Preserve the original working tree in a Git stash, fast-forward its branch to
   main, apply the reviewed integration patch, reconcile the verified local DB,
   and restart local services. Leave the stash and backups available.
6. Check API, login, database revision and existing records. No push or deployment.
