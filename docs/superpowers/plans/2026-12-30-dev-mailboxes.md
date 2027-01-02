# Development mailbox implementation plan

Spec: [approved design](../specs/2026-12-30-dev-mailboxes-design.md).

1. Add failing unit tests for DEV_EMAIL_BASE validation and persona resolution,
   and integration coverage for login to an existing mapped account without
   changing its identity or creating duplicate fixtures.
2. Add config validation and a shared resolver in accounts/dev_fixtures.py;
   use it in auth/service.py and domain-mode seeding in cli.py. Account email
   validation accepts these exact five aliases only while dev login is enabled.
3. Run targeted tests and Ruff; document the optional setting and its boundaries.
4. Back up the five existing local identities, update their email addresses with
   expected-old-value checks, configure the local environment, restart API and
   verify all five dev logins preserve IDs. Preserve manual provisioning mode.

The user's approval covers implementation and the five local account changes.
No commit, deployment, or changes to unrelated accounts are included.

## Verification performed

- Red: new resolver import failed before implementation; integration tests showed
  login creating a different account ID and seeding using the legacy addresses.
  The Admin email validation test also failed before its exact-alias exception.
- Initial targeted run: 30 passed. Final rules tests: 8 passed. The final combined
  rerun of affected tests and environment failures: 29 passed, one Windows symlink
  privilege failure in the unrelated CV migration test.
- Full backend run on the dedicated test database: 1852 passed, 5 skipped,
  4 setup errors from the Windows shared temporary directory. Rerunning those
  errors with a unique workspace temporary directory passed three; the CV test
  still cannot create a symlink (WinError 1314). The whole suite is not claimed
  fully green on this machine.
- Ruff check passed; format check passed for all 414 Python files; diff whitespace
  check passed (Git emitted existing CRLF conversion warnings).
- Local verification: all five dev logins preserve their original IDs; Admin can
  save the four employee profiles without changing data or queuing mail; manual
  trainee provisioning API and the real Google calendar month/day APIs return
  successfully, including the two existing interviews on the checked day.
- Two explicit live mail probes were accepted by Gmail. The queued probe was
  delivered by the existing worker in about 1.54 seconds with one attempt; the
  queue was empty afterwards. Gmail acceptance does not prove inbox placement.
- The local account email backup is in ignored backend/.local storage. Production
  domain allowlists, unrelated fixture accounts, passwords and roles were retained.
