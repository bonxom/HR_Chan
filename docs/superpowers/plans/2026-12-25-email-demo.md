# Gmail Demo Implementation Plan

## Goal and References

Implement the [email demo design](../specs/2026-12-25-email-demo-design.md)
against the existing account and notification services. The user explicitly requested
direct implementation followed by verification and a Vietnamese setup guide.

## Implementation Tasks

- [x] Add Gmail transport in integrations/email/gmail.py, reuse MIME composition,
  extend both email factories and core/config.py, and verify provider failures,
  token refresh and Vietnamese content in tests/unit/test_gmail_api.py.
- [x] Add exact Gmail base validation in accounts/rules.py and use it in account
  creation, update, bootstrap and recovery. Update additive alias seeding in cli.py.
  Verify identity and rerun behavior in test_demo_company_alias.py and test_dev_seed.py.
- [x] Allocate sequence-backed aliases in probation/provisioning_service.py and
  call provisioning inside responses/probation_handler.py. Add migration 0021,
  personal onboarding template, and concurrent acceptance tests in test_probation_offer.py.
- [x] Reuse otp_codes for password setup with auth/recovery_otp.py, migration 0022,
  password API schemas and routes, and accounts/service.py. Add OTP recovery UI
  and test pending delivery, wrong/expired codes, account isolation and single use.
- [x] Queue APPLICATION_RECEIVED after submission verification and test replay
  behavior. Build CLI test links from FRONTEND_URL.
- [x] Remove OTP input echoes from validation failures and test the HTTP boundary.
- [x] Finish repository-wide verification and document actual results and limitations.

## Verification Commands

From backend, run .venv/Scripts/python -m pytest -q -p no:cacheprovider with
TEST_DATABASE_URL set only to the isolated test database. Run Ruff check and format
checks. Use pytest tests/integration/test_alias_password_otp.py for recovery and
tests/unit/test_gmail_api.py for transport. No test sends live Gmail.

From frontend, run npm.cmd test -- --maxWorkers=3 and npm.cmd run build.
Inspect git diff --check and new migration SQL. Check links and configuration examples
in docs/EMAIL_DEMO_SETUP.md. Record skipped external-service cases and environment
failures separately from passing application tests.
