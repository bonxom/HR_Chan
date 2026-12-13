# Admin AI Usage and Shared Budget Design

## Goal and Context

Give Admin a persistent view of AI token consumption, cache usage and internally
calculated USD costs, and stop new AI calls when the shared monthly budget cannot
cover them. The agreed initial budget is **USD 100 per month**, shared by all users,
AI features, API instances and workers.

Costs use Admin-managed prices rather than provider billing APIs. The default
prices are the DeepSeek Flash peak rates discussed with the user. Models without
an override use the default price table. This does not change the configured AI
provider or model.

Current implementation:

- All six real AI operations use `OpenAICompatibleScreeningLLM` in
  [openai_compatible.py](../../../backend/src/app/integrations/llm/openai_compatible.py).
  Its shared `_complete` transport currently discards response usage metadata and
  does not set an explicit output-token limit.
- The API and worker construct their own adapter instances through
  [factories.py](../../../backend/src/app/integrations/factories.py). In-memory
  counters cannot enforce a shared budget.
- [ScreeningService](../../../backend/src/app/modules/applications/screening_service.py)
  can call the parser and scorer separately, reuse a saved parsed profile and
  retry provider failures. Budget denial must not follow the existing terminal
  failure path into HR review.
- Admin accounts and audit APIs are real. The old `SystemSettings.tsx` uses mock
  data; this feature must have protected APIs and persisted settings of its own.
- The Admin business-data boundary forbids exposing CVs, scores and interview
  results. Usage records must contain operational metadata only.

This document specifies the proposed implementation for review. It does not
authorize implementation, commits, deployment or database changes. Follow the
[engineering workflow](../../engineering/workflow.md) and
[business access rules](../../business/system-administration.md).

## Scope

Included:

- One Admin-only AI Usage page, dashboard, filtered call history and budget/pricing
  controls.
- Persistent per-attempt usage and price snapshots, including cache counters.
- One monthly USD budget, atomic admission reservations, settlement, conservative
  accounting when usage is unknown and recovery after process interruption.
- Coverage of the following actual provider operations:

  | Operation key | Existing adapter method | Execution / attribution |
  | --- | --- | --- |
  | `cv_parse` | `parse_cv` | Worker; system actor |
  | `cv_score` | `score_cv` | Worker; system actor |
  | `job_draft` | `draft_job` | API; authenticated HR |
  | `candidate_compare` | `compare_candidates` | API; authenticated HR |
  | `interview_questions` | `interview_questions` | API; assigned interviewer |
  | `reschedule_extract` | `extract_reschedule` | API; authenticated HR |

Excluded: provider billing synchronization, invoice reconciliation, prepaid-credit
management, exchange rates, per-user/per-feature budgets, email alerts, exports,
prompt/response browsing, changing hiring decisions, and new AI features. The
deterministic job recommender makes no AI call and does not consume this budget.
Future integrations must enter the same budget boundary before making paid calls;
unused embedding/query Protocols are not implemented by this change.

## Requirements and Expected Behavior

### Calendar and budget policy

- Currency is always `USD`. The initial recurring monthly limit is `100.000000000000`.
- Use calendar months in `Asia/Ho_Chi_Minh` (UTC+7), matching company scheduling.
  Store timestamps in UTC and expose the period timezone explicitly. A period is
  half-open: local midnight on the first day through the next month's midnight.
- Each month has an independent ledger. There is no carry-over or deletion of
  prior usage. Create the new period lazily in the first admission/read transaction;
  uniqueness makes simultaneous first requests safe. No reset cron is required.
- Charge a call to the month in which it is admitted. A call finishing after
  midnight settles against its original month; old reservations never move into
  or consume the next month's limit.
- Admin updates the current limit and the recurring limit together. Existing
  closed periods remain unchanged. A zero limit pauses admission when there are
  no existing commitments. Reject a decrease below current settled charges plus
  outstanding reservations, including provisional charges, with a conflict.
- Never cancel calls already admitted just because prices or limits change.
  Increasing the limit takes effect on the next admission across all processes.

### Default and model-specific pricing

Use USD per **1,000,000 tokens**, not per request:

| Token category | Default rate |
| --- | ---: |
| Ordinary input | 0.30 |
| Cached input read | 0.006 |
| Cache-write input | 0.30 |
| Output | 1.20 |

The ordinary-input, cache-read and output defaults come from the
[official DeepSeek Flash peak price table](https://api-docs.deepseek.com/quick_start/pricing/),
checked on 2026-12-08. Using one fixed peak table is the agreed internal accounting
policy; it does not follow peak/off-peak hours or automatically track later price
changes. DeepSeek lists no separate write tier in that table: the internal
cache-write default equals ordinary input, without an extra write surcharge.

- Admin may replace the default table and create/update a complete override for an
  exact `(provider_key, requested_model)` pair. Removing an override restores
  fallback for future admissions. Neither a missing override nor an unfamiliar
  model name implies zero cost or blocks a call solely for lack of pricing.
- `provider_key` is a deterministic SHA-256 identifier of the adapter's normalized
  API root, including any routing path. APIs expose the opaque key and a safe
  server-assigned display alias, not the URL, credentials or headers.
- No wildcard or partial overrides. Every table has four finite, nonnegative
  decimal rates, at most six fractional digits, with maximum `1000000` per rate.
- Snapshot the complete resolved price table, its immutable revision ID and the
  requested model when reserving. Later Admin edits cannot reprice existing calls.
- Label totals **"Chi phí theo đơn giá Admin"**. They are internal charges and are
  not represented as the provider's actual invoice.

### Token and cache normalization

Persist nullable, nonnegative integer counts: total input, ordinary input,
cache-read input, cache-write input and output. Do not store arbitrary response
JSON. Reject booleans, negative/fractional/nonfinite numbers and conflicting totals
as invalid usage metadata, independently of whether the AI content is usable.

- For OpenAI-compatible Chat Completions, total input is `usage.prompt_tokens`,
  output is `usage.completion_tokens`; cache counters may be in
  `usage.prompt_tokens_details.cached_tokens` and `cache_write_tokens`.
- Support DeepSeek's native `usage.prompt_cache_hit_tokens` and
  `prompt_cache_miss_tokens`. Hit plus miss must match total input when both are
  present. Cache miss is the non-hit input category, not an extra charge. These
  fields are documented in the
  [DeepSeek Chat Completions contract](https://api-docs.deepseek.com/api/create-chat-completion/).
  If native and compatible cache-read fields coexist, require equal values and
  count them once. Use the capability profile to interpret absent cache-write
  fields: a provider with no separate write category has a known zero write count;
  an unspecified write category remains unknown.
- Normalize cache reads and writes as disjoint subsets of input. Ordinary input
  equals total input minus known read/write subsets. Do not add cache counters
  to total input, or reasoning tokens to output when already included in output.
- If cache details are absent but total input/output are valid, retain null cache
  counts, mark `cache_detail=UNKNOWN`, and price all input at the highest of the
  configured input/read/write rates. This prevents an unsupported cache breakdown
  from accidentally applying a discount. With full details use
  `cache_detail=COMPLETE`; with only one known subset use `PARTIAL`, charging the
  unknown remainder at the highest applicable input rate.
- Report confirmed cache-read tokens and `confirmed_cached_input / known_input`
  with a coverage indicator. Do not describe this lower-bound metric as a complete
  hit rate when responses lack cache metadata. A reported zero differs from null.
- Capture usage before checking completion finish reason, refusal or JSON content.
  A paid completion with invalid content still contributes its known cost. Later
  service validation or persistence failures cannot roll back the usage charge.
- A cached parsed CV reused inside the application makes no parser call and has
  no new provider usage row. Provider cache reuse still represents a real call.

Calculate known cost with decimal arithmetic:

```text
cost_usd = (
    ordinary_input * ordinary_input_rate
  + cache_read_input * cache_read_rate
  + cache_write_input * cache_write_rate
  + output * output_rate
) / 1_000_000
```

The formula applies to a complete breakdown. The conservative fallback above
applies to unknown subsets. Round once per charge upward to 12 decimal places;
sum stored charges without rounding to cents first. Return money as decimal
strings. Show sufficient precision for small call costs in the UI.

### Admission and concurrency

A price table alone cannot reserve a reliable upper bound: output is not known
before generation, and cache hits cannot be assumed. Add explicit token bounds to
the adapter before enabling enforcement.

- Use an adapter capability profile with an input-token upper bound and a
  provider-enforced maximum billable output, including reasoning where relevant.
  The initial text-only DeepSeek-compatible profile uses an input ceiling of
  `1048576` and an output cap of `16384` tokens per call. These are technical
  defaults for review, separate from the agreed dollar budget and price table.
- Send the output cap through the parameter supported by the configured provider
  (`max_tokens` for the initial DeepSeek-compatible profile). An OpenAI-compatible
  URL is not proof that it supports the same parameter, accounting semantics or
  context ceiling. An operator must select/verify a matching capability profile
  before enabling calls for another provider; unsupported capability settings
  fail closed with `ai_budget_unverifiable`, without disabling `/health`.
- Initially reserve against the full configured input ceiling rather than a
  guessed characters-to-tokens ratio. This is intentionally conservative and
  avoids requiring a tokenizer or another paid request. Provider context limits
  must enforce that ceiling; a future validated tokenizer may reduce reservations.
- Compute `reservation = (input_ceiling * max(input/read/write rates) +
  output_cap * output_rate) / 1_000_000`, rounded upward as above. With initial
  defaults this is approximately USD 0.334234 per call. A request can be denied
  while a smaller positive balance remains because its reservation does not fit.
- In a short PostgreSQL transaction, lock the current budget policy, get/create
  and lock the period row, read the effective price revision, then admit only if
  `charged_usd + reserved_usd + reservation <= limit_usd`.
- Commit the reservation and an attempt UUID before contacting the provider. Mark
  it dispatched in a separate short transaction before sending, conditional on
  its still-live reservation state and lease. A failed/expired transition must
  never send. No database lock or business transaction stays open during network
  work.
- Missing database/policy, failed reservation writes or absent trusted attribution
  must prevent dispatch. No production bypass or in-memory fallback is allowed.
- Each actual retry has a new attempt UUID and reservation; retrying a settlement
  for an existing attempt must never send another provider request or charge twice.
- Equality is allowed; calls that would exceed the available budget are denied.
  Record denied attempts as `BLOCKED` with zero charge and no provider dispatch.

This protects admission across concurrent calls under the selected capability
contract. It is not a guarantee about an external invoice, calls outside this
application or a provider violating its declared limits. If reported usage exceeds
its token bounds or calculated cost exceeds the reservation, record the full
internally calculated cost, flag the period for
an accounting anomaly and block new admissions until an operator fixes the profile
and Admin acknowledges the anomaly. Never truncate charges to hide an overrun.

### Settlement, interruption and missing usage

- Known usage atomically removes the reservation and adds its calculated charge to
  the original period. Terminal settlement is idempotent by attempt UUID.
- Once dispatch may have occurred, timeout, cancellation, non-200 response,
  oversized body, invalid/missing usage or process crash cannot prove zero cost.
  Convert the reservation to a **provisional charge** equal to its reserved upper
  bound; keep unknown token fields null. Display provisional charges separately
  from usage-derived charges while including both in budget consumption.
- A failure known to occur before dispatch releases the reservation with zero
  charge. Persisted `RESERVED` rows never marked dispatched are safe to release
  after their execution lease expires, since sending requires a committed dispatch
  marker. A crash after that marker is conservative provisional consumption.
- Persist a lease covering the adapter's enforced request deadline plus 60 seconds
  of settlement grace. A small recovery sweep finalizes expired dispatched rows as
  provisional; do not release them as free budget. Run recovery during admissions
  and in the worker so correctness does not depend on one process surviving.
- Late known usage may replace a provisional charge exactly once with the
  usage-derived charge under the same row locks. It adjusts the original period
  only. Recovery and normal settlement racing must not double count.
- If settlement fails after the provider responds, the durable reservation remains
  budget-consuming until recovery; raise `ai_accounting_unavailable` rather than
  silently treating the call as free. Preserve existing shutdown/cancellation
  behavior while attempting bounded settlement with a separate session.
- No manual refund/release of unknown charges or provider reconciliation is added
  in this version. The Admin page explains why provisional usage consumes budget.

### Background screening pause and resume

- Budget denial is a distinct domain outcome, not `ScreeningProviderError` and not
  a normal retryable provider fault. Interactive features return the budget error
  while preserving manual workflows and unsaved form input.
- Unverifiable capabilities or unavailable accounting also pause screening rather
  than taking the provider-failure path. If a provider call already occurred,
  retain its reservation/provisional charge independently of the screening claim;
  never refund it while releasing that claim. Retry admission on later sweeps.
- A worker encountering denial leaves the application `SCORING`, AI status
  `PENDING`, and retains any successfully parsed profile. It neither marks parsing
  failed nor starts an HR-review deadline solely because of budget denial.
- Release the owned screening claim and undo the claim's attempt increment in the
  same ownership-checked transaction when denial prevented the next provider call.
  Previously incurred provider costs are never undone. Budget waiting cannot
  consume the three existing provider-attempt slots or produce attempts-exhausted.
- Use a separate nullable `ai_budget_waiting_since` marker rather than overloading
  failure reasons. Blocked applications remain eligible for a later normal sweep;
  avoid a tight reclaim loop by skipping denied applications for the remainder of
  that sweep. While a period is globally blocked, skip new screening claims.
- On budget increase, reservation release, lower-cost settlement or a new month,
  the next normal screening sweep rechecks admission. No restart, queue reset or
  manual replay is required. Keep the existing screening interval.
- HR-facing pending status explains that screening is waiting for AI budget,
  without exposing dollar amounts or granting access to Admin usage APIs. Clear
  the marker when work resumes. For capability/accounting failure use a generic
  AI-temporarily-unavailable message instead of asserting budget exhaustion.
  Other worker duties continue normally.
- Worker attribution is `execution_source=WORKER`, `actor_id=null`; it must not be
  falsely assigned to HR or to an external candidate. Interactive attribution uses
  the authenticated employee account, never a client-supplied actor field.

### Admin experience and access

Add `/app/admin/ai-usage` and an **AI Usage** navigation item. Require Admin on all
usage/settings APIs; frontend guards are navigation aids only.

- Current-month budget cards: limit, known charges, provisional charges, reserved,
  available and next reset. Distinguish budget exhaustion, remaining balance too
  small for a call, accounting anomaly and accounting unavailability.
- Reporting filter defaults to the current month. Support explicit half-open
  timestamp range, operation, provider, model, actor, execution source and attempt
  status. Display time in company timezone. Limit a report range to 12 calendar
  months; future rows do not exist and are never synthesized as usage.
- Show daily cost/token trends and grouped totals by operation, model/provider and
  actor/system. Provide input, output, cache-read/write totals, cache coverage,
  actual dispatched-call count, provider-error count and blocked-attempt count.
  Denied calls are excluded from provider-call denominators; unknown usage is
  excluded from token averages and counted separately. Charts distinguish known
  and provisional cost.
- History is newest first with pagination: time, operation, actor/system,
  provider alias, requested/reported model, execution source, transport status,
  known token/cache counters, reserved amount, charged amount, charge basis,
  duration and allowlisted error code. A row can expand to show its applied price
  snapshot. The status describes the provider/adapter call; it does not imply a
  successful hiring action or business-data transaction.
- Budget and pricing forms show current values, defaults and optimistic versions.
  Save through real APIs; distinguish success, validation failure and concurrent
  change. Refetch affected queries after a save. Do not automatically retry writes.
- Usage reads expose no prompts, completions, CV text, candidate identities,
  application IDs, job titles, interview data, provider URLs, headers or API keys.
  Actor names are resolved from existing internal accounts; do not copy account
  personal details into usage rows. Follow account anonymization on later reads.
- Empty, loading, error and unavailable-cache states are distinct; never replace
  missing data with mock usage or zero cost.

## Design and Alternatives

### Components and data flow

Introduce `modules/ai_usage/` with router, schemas, service, repository, models and
pure pricing/normalization rules. The service owns reservation and settlement
transactions through an independent async session factory. The repository owns
queries and explicit row locks; routers perform HTTP/authorization/DI only.

Keep usage extraction at the shared `_complete` transport so all six operations
are metered once. Pass the operation explicitly from each adapter method. A scoped,
immutable call context supplies authenticated actor and execution source from the
feature service or worker. Async contexts must reset in `finally` and never leak
between requests. The LLM integration depends on a narrow metering Protocol; it
does not import FastAPI routers or use the feature's business session.

API and worker factories inject the same persistent metering implementation.
Adapters injected for tests must have explicit fake metering behavior; a fake must
not create a production bypass. The pricing fallback is independent of capability
validation: configuring a price never certifies a provider's token bounds.

```text
Authorized feature / worker context
  -> shared adapter method and bounded request profile
  -> metering service: reserve in PostgreSQL and commit
  -> commit dispatch marker -> provider request
  -> normalize usage -> settle in PostgreSQL
  -> validate AI content -> existing feature behavior
```

Transport parsing keeps the existing response-size limit and logging privacy
filter. Store allowlisted usage fields only. Provider-reported model names are
bounded metadata and cannot select a different price after admission.

All multi-row accounting paths use one lock order: policy, period, attempt. Price
edits serialize through the policy row as well. Recovery locks a policy/period
before locking its attempts, rather than locking a batch of attempts first.
Settled/provisional counters must reconcile to the attempt ledger.

Alternatives:

1. **PostgreSQL ledger with reservations (chosen):** shared enforcement, durable
   history and no new external service; requires lifecycle recovery and row locks.
2. **Log-only or in-memory counters:** simpler but cannot safely enforce a budget
   across workers, restarts and concurrent API processes.
3. **Provider billing APIs / external observability gateway:** useful for external
   invoice reconciliation, but provider-dependent and contrary to the chosen
   Admin-price accounting policy for this version.

## API Contract and Errors

All new endpoints are under `/api/v1/admin/ai-usage`, use `AdminPrincipal`, and
return `Cache-Control: private, no-store`. Existing employee feature permissions
remain in force; Admin receives no ability to invoke those features.

| Method / path | Contract |
| --- | --- |
| `GET /settings` | `AiUsageSettingsRead`: recurring limit, default price, active overrides, settings version, configured provider/model alias and capability readiness |
| `PUT /budget` | `AiBudgetUpdate`: `monthly_limit_usd`, `expected_version`; returns updated settings and current budget |
| `PUT /prices/default` | `AiPriceUpdate`: four rates and `expected_version`; creates a revision and returns updated settings |
| `PUT /prices/override` | `AiPriceOverrideUpdate`: provider key, model (1–200 chars), four rates and `expected_version`; upserts exact override |
| `DELETE /prices/override` | `AiPriceOverrideDelete`: provider key, model and `expected_version` in JSON body; returns updated settings with fallback restored |
| `GET /budget` | `AiBudgetRead`: period start/end, timezone, limit, usage-derived charge, provisional charge, reserved, available, known input/output/cache totals, unknown-usage count, accounting-anomaly flag and `blocked_reason` |
| `GET /summary` | Shared report filters; `AiUsageSummaryRead` with filtered totals plus `daily[]`, `by_operation[]`, `by_model[]` and `by_actor[]` |
| `GET /calls` | Shared filters, opaque cursor and `limit` (1–100, default 25); `AiUsageCallPageRead` with safe call records and `next_cursor` |
| `POST /acknowledge-anomaly` | `AiAnomalyAcknowledge`: period start and `expected_version`; permitted only after capability readiness is restored; records acknowledgement, returns current budget |

Read and update DTOs reject unknown input fields. `expected_version` is a positive
integer for the singleton settings row. All money/rates are canonical decimal
strings; monthly limits allow up to 12 fractional digits and range from zero
through `1000000` USD. Query `from` and `to` are timezone-aware timestamps with
`from < to`; omitted bounds default to the current month. `actor_id` is an optional
UUID, `execution_source` distinguishes `API`/`WORKER`, and status/operation filters
use documented enums. Cursors bind the validated filters and sort by
`(started_at DESC, id DESC)`; malformed or mismatched cursors are 422.

`AiUsageCallRead` exposes only the safe fields described in Admin history,
including four applied rates and their revision ID. Summary buckets use company
dates and one consistent database snapshot. Aggregate null counters as unknown,
not as known zeros. The current-period budget card is not narrowed by report
actor/model filters; historical filtered totals have separate labels.

| Status | Code | Meaning |
| --- | --- | --- |
| 401 / 403 | Existing auth codes | Missing session / not Admin for management endpoints |
| 422 | FastAPI validation shape | Invalid money, rate, filter, range, model or cursor |
| 409 | `ai_settings_conflict` | Settings changed since the supplied version |
| 409 | `ai_budget_below_committed` | Proposed current limit is below charges plus reservations |
| 409 | `ai_budget_exceeded` | AI feature cannot reserve enough budget; provider is not called |
| 503 | `ai_budget_unverifiable` | Provider capability profile cannot enforce the required bounds |
| 503 | `ai_accounting_unavailable` | Durable admission/settlement unavailable or accounting anomaly prevents admission |

Use the existing `error.code` / `error.message` envelope for domain errors. Budget
denial message: `Ngân sách AI hiện không đủ cho yêu cầu này. Vui lòng liên hệ quản
trị viên hoặc thử lại sau.` It reveals no dollar amounts to employees. Check this
code before generic 409/503 handlers in all four interactive AI feature UIs.
Budget exceptions must not be swallowed by existing provider-error mappings.
Existing provider errors and feature response shapes otherwise remain unchanged.

## Storage and Migration

New persisted records, using SQLAlchemy models imported by Alembic:

| Table | Required fields / constraints |
| --- | --- |
| `ai_usage_policy` | Singleton ID, USD currency, recurring monthly limit, active default price revision, optimistic version, updated timestamp and Admin actor |
| `ai_price_revisions` | UUID, scope (`DEFAULT` / `OVERRIDE`), nullable provider key/model for default or exact pair for override, four decimal rates, created timestamp/actor; immutable revisions |
| `ai_price_overrides` | Unique provider key/model pair pointing at its active revision; delete the pointer, never historical revisions |
| `ai_budget_periods` | Local first-of-month primary key, UTC start/end, limit, usage-derived charge, provisional charge, reserved amount, anomaly flag and acknowledgement metadata |
| `ai_usage_calls` | Attempt UUID, period FK, started/dispatched/finished timestamps, execution lease expiry, operation, source, nullable actor UUID, provider key/alias, requested/reported model, price revision FK plus four rate snapshots, input ceiling/output cap, reserved amount, charge, nullable normalized counters, cache-detail state, charge basis, transport status, bounded duration and allowlisted error code |

Use `NUMERIC(24,12)` for USD and `NUMERIC(18,6)` for rates, `BIGINT` for counters,
timezone-aware timestamps and database constraints for finite/nonnegative values,
valid states, singleton identity and unique period/override keys. Actor references
must preserve usage history if an account is anonymized/deleted; never cascade
delete accounting rows. No FKs to CVs, applications or interviews are needed.

Transport states: `RESERVED`, `DISPATCHED`, `SUCCEEDED`, `FAILED`, `UNKNOWN`,
`BLOCKED`. Charge bases: `RESERVED`, `USAGE`, `PROVISIONAL`, `ZERO`.
Only in-flight states contribute to `reserved_usd`; `USAGE` and `PROVISIONAL`
contribute to their respective period charges. `BLOCKED` and definitively unsent
failures use `ZERO`. Terminal charge transitions require an idempotent
ownership/state check. Preserve original reserved amount on settled rows for
history, without counting it as outstanding.

Add `applications.ai_budget_waiting_since` as a nullable timestamp; no new
application-status enum or change to hiring transitions is required. Index calls
by `(started_at, id)`, `(period, charge_basis)`, `(operation, started_at)`,
`(actor_id, started_at)`, `(provider_key, requested_model, started_at)` and recovery
lease for in-flight rows. Use SQL aggregation; no materialized reporting system.

Use a new additive migration, seed the singleton and initial default price revision
without replacing any existing system settings, and create no fabricated usage.
Capture begins after activation; historic API spend cannot be reconstructed from
existing screening attempt counts. Show the tracking start in the Admin UI.
No retention purge, data reset or automatic startup migration is included.

Budget/price edits and anomaly acknowledgement append existing audit records in
the same transaction (`ai_usage.budget_updated`, `ai_usage.price_updated`,
`ai_usage.price_override_removed`, `ai_usage.anomaly_acknowledged`), target type
`ai_usage`, with safe before/after settings in `changes`. No per-call payloads go
into audit metadata. Price and budget history remains separate from CV history.

## Acceptance Criteria and Verification

1. **Coverage and attribution:** exercise all six adapter methods; every dispatched
   call has one row, correct operation/source/actor and independent price snapshot.
   Parser cache reuse creates no parser charge; retries create separate attempts.
2. **Pricing:** initial USD 100 and rates match this document; default fallback and
   exact override precedence work. Cache subsets and reasoning tokens are not
   double counted. Verify decimal rounding, tiny charges, null/partial cache
   metadata, native DeepSeek fields, invalid totals and immutable historical prices.
3. **Concurrent admission:** independent committed API/worker sessions compete for
   less than two reservations; exactly one dispatches. Test equality, zero limit,
   insufficient remaining balance and price/budget edits racing with admission.
4. **Settlement and recovery:** test known usage, paid invalid AI content, timeout,
   cancellation, oversized response, missing usage, pre-dispatch failure, process
   lease expiry, settlement DB failure and late usage. Race recovery with normal
   settlement and repeat both; period totals must equal the ledger without double
   charges or released dispatched unknowns.
5. **Bounds:** outgoing calls carry the enforced output cap. Unsupported profiles
   never dispatch. Reserve the worst input category without assuming a cache hit.
   Over-bound usage records the full charge and blocks further admission until
   profile repair and audited acknowledgement; no silent budget overrun claim.
6. **Month transitions:** company-time boundary, lazy period creation races,
   previous-month settlement and no carry-over. Test recurring-limit changes and
   rejection of decreases below commitments.
7. **Worker behavior:** deny before parser and between parser/scorer, including the
   last allowed screening claim. Keep pending status/profile, restore claim attempt
   count, avoid parse-failed/HR-review/attempt-exhausted side effects and tight
   loops. Increasing budget and rolling the month resume on normal sweeps; unrelated
   worker duties continue.
8. **Authorization/privacy:** anonymous 401 and non-Admin 403 for every management
   endpoint, employee feature authorization unchanged, client actor spoofing
   rejected, no cross-request context leak. Seed sensitive sentinel strings in
   provider bodies and confirm absence from usage APIs, stored usage and logs.
9. **Admin UI:** loading/empty/error states, filters, cursor paging, known versus
   provisional amounts, unknown cache, chart totals, defaults/override changes,
   conflict reload, and budget card independence from filters. All interactive AI
   surfaces show budget errors while retaining user input and manual actions.
10. **Schema and audit:** additive migration preserves records; exact uniqueness,
    numeric/state checks, indexes and same-transaction settings audit are verified
    against a dedicated migrated test database. Settlement survives business
    transaction rollback and stale screening ownership.

Use pure unit tests for normalization/pricing and `httpx.MockTransport` for bounded
transport responses and dispatch counts; no paid provider calls are required.
Integration and concurrency tests need `TEST_DATABASE_URL` for a dedicated migrated
PostgreSQL database. Frontend behavior uses Vitest/Testing Library; add a Playwright
flow for Admin settings/history plus a denied HR call against the real API with a
controlled provider. Existing injected LLM tests must be updated explicitly for
metering and for responses that previously omitted usage.

Before implementation handoff, run the checks required by the
[testing conventions](../../engineering/conventions/testing.md): backend Ruff and
pytest, frontend typecheck/build/behavioral tests, migration review and relevant
browser flows. Update the architecture overview and operational guides during
implementation to document capability configuration, provisional charges and
screening pause/resume. Report skipped checks with their actual prerequisites.

For this spec-only change, verify content, local relative links, examples and
whitespace, including the untracked spec file. Application tests and migrations
are not needed because no executable configuration or code is changed. User
approval of this written spec is required before producing an implementation plan.
