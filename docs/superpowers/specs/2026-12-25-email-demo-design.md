# Gmail Delivery and Demo Company Accounts

## Goal and Context

The user requested direct implementation of real email delivery for Project III using
three existing mailboxes. Gmail API sends every business email from the configured
system account. A second Gmail mailbox receives company aliases, while candidates
retain their own email addresses. The supplied request authorizes implementation
after a short plan.

The existing FastAPI application uses SQLAlchemy/PostgreSQL, a transactional outbox,
SMTP delivery, account password links, and application OTPs. The React frontend uses
the authentication API. Calendar and Meet currently use a local simulation.

## Requirements and Design

- Add Gmail API delivery to both existing email factories. Send MIME messages with
  UTF-8 text and HTML over HTTPS using only the gmail.send scope. Cache access tokens,
  refresh expired tokens, and translate transport failures into existing outbox errors.
- Keep SMTP and domain-based provisioning available. Alias mode accepts only the
  exact configured Gmail base plus an alphanumeric tag. Normalize case and whitespace
  while preserving the entire tag. Existing database roles determine permissions.
- Serialize account administration and use a PostgreSQL sequence to allocate trainee
  addresses. Accepting an offer in alias mode writes the account, probation, decision,
  audit, and outbox messages in one transaction under the existing response locks.
- Send the candidate a welcome message with the company address, department, job,
  start date, and configured frontend links. Employee setup uses the recovery page.
- In alias mode, public employee recovery creates a random six-digit password OTP,
  bound to account identity and credential state, with configured expiry, resend quotas,
  five wrong attempts, and single-use completion. Verification also checks that the
  corresponding outbox message reached SENT. The existing Admin invitation flow
  remains the entry point for the first administrator.
- Application submission queues one confirmation after successful OTP validation.
- Seed alias employees additively, preserving existing IDs, roles, states and passwords.
  Seeded employees receive independent random credentials and set their own passwords
  through OTP recovery. Initial Admin creation uses bootstrap-admin.
- Production links use FRONTEND_URL and PUBLIC_BASE_URL. Secrets remain in backend
  environment configuration. Live delivery is a deliberate operator test.

## API Contract

POST /api/v1/auth/password/recovery keeps HTTP 202 and the generic accepted response.
Alias mode adds method=otp for every account lookup result. Existing quotas apply.

POST /api/v1/auth/password/complete-otp accepts email, code, and new_password.
Success returns 204. Invalid, expired, exhausted, undelivered or ineligible codes
return 400 invalid_password_otp. The endpoint requires a trusted origin. Validation
responses never echo OTP or password inputs. Successful completion revokes sessions.

## Storage and Migration

Migration 0021 adds trainee_alias_number. Migration 0022 adds nullable delivery_id
on otp_codes referencing email_outbox with ON DELETE SET NULL. Existing rows and
account addresses are retained. The existing RESET_PASSWORD OTP purpose is reused.
Outbox payload encryption protects the pending code, and OTP validation stores its
keyed hash. Migration verification uses a dedicated disposable database.

## Acceptance and Verification

Cover the user's TC01–TC20 through Gmail HTTP unit tests, database-backed application,
account, offer, OTP, seed, outbox and concurrency tests, plus frontend auth tests.
Run Ruff, backend pytest, frontend Vitest and production build. Gmail credentials,
inbox receipt, real Google Meet and real Calendar remain external verification limits.
