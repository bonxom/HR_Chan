# Admin AI Usage and Shared Budget Implementation Plan

> **For agentic workers:** Use `superpowers:executing-plans` to implement this plan
> task by task after the user approves implementation. Steps use checkboxes for
> tracking. Delegation requires separate user authorization.

**Goal:** Give Admin real AI usage reporting and editable prices, enforcing one
USD 100 monthly budget across interactive AI calls and background screening.

**Architecture:** Meter each provider attempt in the shared LLM transport. A
PostgreSQL ledger reserves budget before dispatch and settles usage independently
of recruitment transactions. Protected Admin APIs serve settings and reports;
screening treats budget denial as a pause.

**Tech Stack:** Existing Python 3.12+, FastAPI, SQLAlchemy async, PostgreSQL,
Alembic, HTTPX, pytest, React, TypeScript, TanStack Query, Tailwind, Vitest and
Playwright. No new production dependency is planned.

**Spec:** [Admin AI Usage and Shared Budget Design](../specs/2026-12-08-admin-ai-usage-budget-design.md).
The user's request to write this plan follows review of that spec; this plan does
not authorize implementation or changes to a database.

## Goal and References

Read the spec and [workflow](../../engineering/workflow.md), then the
[backend](../../engineering/conventions/backend.md),
[database](../../engineering/conventions/database.md),
[frontend](../../engineering/conventions/frontend.md), and
[testing](../../engineering/conventions/testing.md) conventions before execution.
Use the [local-development guide](../../guides/local-development.md) for dedicated
test databases and the [authentication guide](../../guides/authentication.md) for
browser-test credentials and sessions.

## Global Constraints

- One shared budget: USD 100 per calendar month in `Asia/Ho_Chi_Minh`; no carry-over.
- Default USD / 1,000,000 tokens: ordinary input `0.30`, cache read `0.006`, cache
  write `0.30`, output `1.20`. Exact provider/model overrides fall back to default.
- Prices are internal Admin prices. Snapshot rates at admission; never reprice old
  calls or claim invoice equivalence.
- Reserve without assuming cache hits. Initial verified DeepSeek text profile:
  input ceiling `1048576`, output cap `16384`, output parameter `max_tokens`.
  Compatibility alone does not certify a provider's bounds.
- USD is `NUMERIC(24,12)`; rates are `NUMERIC(18,6)`; JSON money is decimal strings.
  Round charges upward once to 12 decimal places; never calculate accounting in
  JavaScript floating point.
- Do not store/expose prompts, completions, CVs, candidate identities, business
  resource IDs, provider URLs or credentials in usage records.
- Every actual attempt is independently metered. Unknown dispatched usage consumes
  a provisional charge; blocked/definitively unsent attempts cost zero.
- Keep budget/accounting errors outside existing provider-retry mappings. Paused
  screening stays pending and does not exhaust its provider attempts.
- No commits, pushes, deployments, database resets or application-database
  migrations without authorization. Preserve existing work, including the spec.
- Do not modify unused AI Protocols, the deterministic recommender, legacy mock
  system settings, unrelated recruitment rules or lockfiles without an identified
  dependency change.

## Constraints and Dependencies

Execute Tasks 1–9 in order; Tasks 10–12 consume their contracts; Task 13 validates
the completed flow. Review each task's diff and Green evidence before proceeding.
There is no intermediate deployment: transport enforcement and worker pause
handling must land together before production activation.

Before application edits, use an isolated workspace if required by the repository
workflow and inspect its current instructions. Do not create isolation or run
application tests just to write this plan.

Identify tooling gaps at execution start:

- Use `uv` for the backend and `pnpm` for the frontend. The local executable is
  `python3`, not `python`; commands under `uv run python` use the project interpreter.
- Integration tests require an explicitly verified, migrated `TEST_DATABASE_URL`.
  Existing fixture cleanup uses `TRUNCATE ... CASCADE`; only a dedicated test
  database may be used. Migrations are separate reviewed operations.
- Browser global setup truncates account data and starts the normal worker, whose
  startup runs retention work. Verify the dedicated browser database and all E2E
  variables before running it; never start that worker against existing user data.
- Browser tests currently lack a controlled HTTP AI provider. Task 13 supplies a
  test-only local provider and server launcher. Do not use real provider keys.
- Existing test completions often omit `usage`; fake LLMs bypass the transport.
  Update them explicitly. They must not establish a production bypass.
- Shared cursors currently contain only timestamp and UUID. Add filter binding
  locally for AI usage; do not change existing pagination contracts.

## File Structure and Responsibilities

Paths in task file lists are repository-relative. Paths in shell commands assume
the working directory stated in the task.

New backend module `backend/src/app/modules/ai_usage/`:

| File | Responsibility |
| --- | --- |
| `__init__.py` | Package boundary; no startup queries |
| `contracts.py` | Immutable accounting values, operation/status enums and domain errors |
| `rules.py` | Decimal pricing, period boundaries, usage normalization and reservations |
| `models.py` | Five tables, accounting constraints and indexes from the spec |
| `seeds.py` | Explicit idempotent policy/default-price seeding for tests/operators |
| `repository.py` | Locking and lifecycle SQL; no transaction commits |
| `metering.py` | Reservation, dispatch, settlement and recovery transactions |
| `service.py` | Admin settings writes, optimistic versions and atomic audit |
| `reporting.py` | Safe projections, aggregates, filter-bound cursors and report snapshots |
| `schemas.py` | Admin input/output DTOs and filters |
| `router.py` | Admin authorization, HTTP status/headers and DI |

New LLM files `backend/src/app/integrations/llm/metering.py` and `capabilities.py`
hold the narrow metering Protocol/scoped context and trusted runtime capability
resolution respectively. They must not depend on HTTP routers or business sessions.

New frontend folder `frontend/src/features/admin/ai-usage/` contains `types.ts`,
`api.ts`, `queries.ts`, `format.ts`, `AiUsagePage.tsx`, `UsageFilters.tsx`,
`UsageCharts.tsx`, `UsageHistory.tsx` and `BudgetPricingForm.tsx`. Keep tests next to
these files. Render charts with React/SVG and Tailwind; no chart dependency is needed.

## Task 1: Accounting Values, Cache Normalization and Capability Rules

**Files**

- Create: `backend/src/app/modules/ai_usage/__init__.py`, `contracts.py`, `rules.py`.
- Create: `backend/src/app/integrations/llm/metering.py`, `capabilities.py`.
- Modify: `backend/src/app/core/config.py`, `backend/.env.example`.
- Test: `backend/tests/unit/test_ai_usage_rules.py`, `test_ai_usage_context.py`,
  `test_ai_usage_capabilities.py`.

**Interfaces**

- Produce frozen `PriceRates(input_rate, cache_read_rate, cache_write_rate,
  output_rate)` with Decimal fields; `UsageCounts(input_tokens, output_tokens,
  ordinary_input_tokens, cache_read_tokens, cache_write_tokens, cache_detail)` with
  nullable integer counts and `COMPLETE/PARTIAL/UNKNOWN` cache detail.
- Produce `CallContext(execution_source, actor_id)`, `Capability(profile,
  input_ceiling, output_cap, output_parameter, ready)`, `Reservation(id,
  period_start, reserved_usd, rates, capability)` and `Operation`, `TransportStatus`,
  `ChargeBasis` enums matching the spec. `AiBudgetDenied`,
  `AiBudgetUnverifiable`, `AiAccountingUnavailable` inherit one `AiUsageError`
  domain exception and carry the spec's code/status/message.
- Produce `normalize_usage(raw: object, *, writes_are_separate: bool) ->
  UsageCounts | None`, `calculate_cost(usage: UsageCounts, rates: PriceRates) ->
  Decimal`, `reservation_cost(capability: Capability, rates: PriceRates) -> Decimal`,
  `month_bounds(now: datetime) -> tuple[date, datetime, datetime]`.
- Produce context manager `ai_call_context(context: CallContext)` and
  `current_ai_call_context() -> CallContext`; absent/invalid context fails closed.
  The metering Protocol declares the Task 4–5 methods exactly.

- [ ] **Red:** add the following test and cases for missing/partial/native cache
  counters, duplicate cache aliases, conflicting totals, booleans, Decimal
  fractions, negative/nonfinite values, zero input ratio, and company midnight.

  ```python
  def test_cache_is_a_subset_of_input():
      rates = PriceRates(Decimal('.30'), Decimal('.006'), Decimal('.30'), Decimal('1.20'))
      usage = normalize_usage({
          'prompt_tokens': 10000,
          'completion_tokens': 500,
          'prompt_tokens_details': {'cached_tokens': 8000, 'cache_write_tokens': 0},
      }, writes_are_separate=True)
      assert usage.input_tokens == 10000
      assert usage.ordinary_input_tokens == 2000
      assert calculate_cost(usage, rates) == Decimal('0.001248000000')
  ```

- [ ] Run from `backend/`: `uv run pytest tests/unit/test_ai_usage_rules.py tests/unit/test_ai_usage_context.py tests/unit/test_ai_usage_capabilities.py -q`.
  Observe missing-feature Red, not dependency/configuration failure.
- [ ] **Green:** normalize only allowlisted integer counters; derive disjoint
  subsets and validate provider alias agreement. Apply this complete-breakdown
  calculation and the spec's maximum-rate fallback for unknown remainder:

  ```python
  amount = (
      ordinary * rates.input_rate
      + cached * rates.cache_read_rate
      + written * rates.cache_write_rate
      + output * rates.output_rate
  ) / Decimal(1_000_000)
  return amount.quantize(Decimal('0.000000000001'), rounding=ROUND_CEILING)
  ```

  Add `llm_budget_profile` (`unverified` default / `deepseek_flash_text`),
  `llm_budget_input_ceiling` (1048576), `llm_budget_output_cap` (16384), and
  `llm_budget_output_parameter` (`max_tokens` / `max_completion_tokens`) to Settings.
  An unverified profile is not ready; do not infer readiness from the selected
  default prices or URL. Document operator verification in safe `.env.example`
  comments. Validate positive bounds and reject unsupported profile/parameter
  combinations. The initial DeepSeek profile has no separate cache-write category.
- [ ] Rerun the targeted tests; add an asyncio test with overlapping contexts and
  a cancellation to prove restoration/no actor leakage. Review rules without
  provider I/O or database access.

**Done:** pure pricing and calendar behavior is Green; unsupported capabilities
cannot be mistaken for an unlimited budget.

## Task 2: Persistent Ledger, Additive Migration and Test Fixtures

**Depends on:** Task 1 values and enums.

**Files**

- Create: `backend/src/app/modules/ai_usage/models.py`, `seeds.py`.
- Create: `backend/alembic/versions/0012_ai_usage_budget.py`.
- Modify: `backend/alembic/env.py`,
  `backend/src/app/modules/applications/models.py`, `backend/tests/conftest.py`.
- Test: `backend/tests/integration/test_ai_usage_schema.py`.
- Create test helper: `backend/tests/integration/ai_usage_support.py`.

**Interfaces**

- Produce ORM `AiUsagePolicy`, `AiPriceRevision`, `AiPriceOverride`, `AiBudgetPeriod`,
  `AiUsageCall`, mapped to the five spec tables; add nullable application
  `ai_budget_waiting_since`.
- Produce `seed_ai_usage_policy(session: AsyncSession) -> None`, with no commit.
- The shared `usage_env` fixture exposes `sessions`, `provider_key`, `provider_alias`,
  `model`, `worker_context`, `capability`, `now`, `admin_id`, and `initial_version`.
  Use a deterministic fixed clock, synthetic provider and separately committed
  sessions. Seed no calls unless a test asks for them.

- [ ] **Red:** assert the seeded policy's monthly limit and default price, empty
  call history, unique periods/overrides, numeric/state checks and null waiting
  marker. Add a test preserving existing application/account rows across upgrade
  on a dedicated database. Run `uv run pytest tests/integration/test_ai_usage_schema.py -q`
  from `backend/`; record missing-model/schema behavior.
- [ ] **Green:** implement models with exact columns/constraints from the spec.
  Store tracking start on the seeded policy, anomaly acknowledgement metadata on
  periods, and the original reservation separately from outstanding accounting.
  Use nullable actor FKs with `ON DELETE SET NULL`; never cascade delete history.
  Ensure revisions have one valid scope shape and rates contain no NaN/infinity.

  ```python
  # Monetary counters use the same database precision on calls and periods.
  charged_usd = mapped_column(Numeric(24, 12), nullable=False, server_default='0')
  # Existing applications need no backfill or new lifecycle enum.
  ai_budget_waiting_since = mapped_column(DateTime(timezone=True), nullable=True)
  ```

- [ ] Add migration revision `0012`, parent `0011` (recheck head at execution).
  Seed immutable default constants directly in migration SQL; do not import mutable
  application defaults into historical migrations. Register model metadata in
  `alembic/env.py`. Extend test cleanup/seeding explicitly so cascading account
  truncation cannot leave missing policy or leaked budget between tests.
- [ ] Review offline SQL with `uv run alembic upgrade 0011:0012 --sql` before any
  application. After target verification and authorization, migrate only the
  dedicated test database and rerun schema tests. Confirm downgrade SQL is never
  executed against retained data. No startup migration or startup policy commit.

**Done:** seeded policy and empty ledger are usable in isolated tests; prior data
is preserved and seed reruns do not overwrite Admin edits.

## Task 3: Admin Budget/Price Mutations and Audit

**Depends on:** Tasks 1–2.

**Files**

- Create: `backend/src/app/modules/ai_usage/schemas.py`, `repository.py`, `service.py`.
- Modify: `backend/src/app/modules/audit/schemas.py`.
- Test: `backend/tests/unit/test_ai_usage_schemas.py`,
  `backend/tests/integration/test_ai_usage_settings.py`.

**Interfaces**

- Define the spec's settings/budget/price update and read DTOs, with fields named
  `input_rate`, `cache_read_rate`, `cache_write_rate`, `output_rate` and
  `monthly_limit_usd`; input bodies forbid extras and require `expected_version`.
- `AiUsageAdminService(sessions)` produces `get_settings()`,
  `update_budget(actor_id, payload)`, `update_default_price(actor_id, payload)`,
  `upsert_override(actor_id, payload)`, `remove_override(actor_id, payload)` and
  `acknowledge_anomaly(actor_id, payload, capability)` returning the spec DTOs.
- Repository `lock_policy(session)`, `lock_period(session, period_start)`,
  `get_or_create_period(session, now, limit)` and `resolve_price(session,
  provider_key, model)` never commit. A missing policy raises accounting unavailable.

- [ ] **Red:** test USD/rate bounds, unknown fields, version conflicts, decrease
  below commitments, seed idempotence, exact override/fallback, immutable old
  revisions, and mutation rollback when audit fails. Run from `backend/`:
  `uv run pytest tests/unit/test_ai_usage_schemas.py tests/integration/test_ai_usage_settings.py -q`.
- [ ] **Green:** own transactions in the Admin service. Lock policy then period,
  compare version before writes, create revisions, and append the four spec audit
  actions using allowlisted `changes` metadata. Budget mutation follows:

  ```python
  committed = period.usage_charged_usd + period.provisional_charged_usd + period.reserved_usd
  if payload.monthly_limit_usd < committed:
      raise AppError('Hạn mức thấp hơn ngân sách đã sử dụng hoặc đang giữ.', 409,
                     'ai_budget_below_committed')
  period.limit_usd = payload.monthly_limit_usd
  policy.monthly_limit_usd = payload.monthly_limit_usd
  policy.version += 1
  ```

  Acknowledgement requires restored capability readiness, clears the period flag
  without removing charges and increments the same policy version. No edit can
  rewrite an admitted call's prices.
- [ ] Rerun the targeted tests with independently committed concurrent updates;
  exactly one identical expected-version update succeeds. Check the audit view
  contains safe settings only and no new sensitive metadata allowlist.

**Done:** settings changes are persistent, optimistic, audited and atomic.

## Task 4: Atomic Admission and Dispatch Ownership

**Depends on:** Tasks 1–3.

**Files**

- Create: `backend/src/app/modules/ai_usage/metering.py`.
- Modify: `backend/src/app/modules/ai_usage/repository.py`.
- Test: `backend/tests/integration/test_ai_usage_admission.py`,
  `test_ai_usage_concurrency.py`; modify `ai_usage_support.py`.

**Interfaces**

- `MeteringService(sessions)` implements `reserve(*, context: CallContext,
  operation: Operation, provider_key: str, provider_alias: str, model: str,
  capability: Capability, deadline: datetime) -> Reservation` and
  `mark_dispatched(reservation: Reservation) -> bool`.
- Add fixture `meter = MeteringService(usage_env.sessions)`; helper
  `admit(meter, usage_env)` calls `reserve` with worker context, `Operation.CV_PARSE`,
  the environment's provider/model/capability and `deadline=now+60 seconds`.
- `read_period(sessions, period_start)` in test support returns a detached period
  snapshot, not an ORM object bound to an open transaction.

- [ ] **Red:** set the test limit to one default reservation, then race admissions:

  ```python
  results = await asyncio.gather(admit(meter, usage_env), admit(meter, usage_env),
                                 return_exceptions=True)
  assert sum(isinstance(item, Reservation) for item in results) == 1
  assert sum(isinstance(item, AiBudgetDenied) for item in results) == 1
  ```

  Include equality, zero limit, missing policy/DB, absent actor context, missing
  price override, first-of-month creation race and price edit during admission.
  Run `uv run pytest tests/integration/test_ai_usage_admission.py tests/integration/test_ai_usage_concurrency.py -q`.
- [ ] **Green:** implement short transactions in policy → period → call order.
  Under the lock, resolve rates, calculate reservation and store either a reserved
  attempt with snapshot or a zero-charge blocked row. Commit the blocked row before
  raising the denial outside the transaction. Use the clock after acquiring the
  policy lock to select the month; do not use a stale pre-lock month.

  ```python
  available = period.limit_usd - period.usage_charged_usd - period.provisional_charged_usd - period.reserved_usd
  if reservation_usd <= available and not period.accounting_anomaly:
      period.reserved_usd += reservation_usd
      call.transport_status = TransportStatus.RESERVED
  else:
      call.transport_status = TransportStatus.BLOCKED
      call.charge_basis = ChargeBasis.ZERO
  ```

  `mark_dispatched` updates only a live `RESERVED` call, under the same lock order,
  and commits before returning true. False prevents sending; the unique attempt
  cannot dispatch twice. No locks survive either method.
- [ ] Rerun targeted tests and assert database period totals equal the sum of
  outstanding call reservations, including with API/worker services constructed
  separately. Assert blocked calls never count as dispatched.

**Done:** multiple processes cannot admit more than the shared available budget.

## Task 5: Settlement, Provisional Charges and Recovery

**Depends on:** Task 4.

**Files**

- Modify: `backend/src/app/modules/ai_usage/metering.py`, `repository.py`.
- Test: `backend/tests/integration/test_ai_usage_settlement.py`,
  `test_ai_usage_recovery.py`, `test_ai_usage_concurrency.py`.

**Interfaces**

- Add `settle(reservation: Reservation, *, usage: UsageCounts | None,
  transport_status: TransportStatus, error_code: str | None, duration_ms: int) -> None`,
  `release_unsent(reservation: Reservation, *, error_code: str) -> None`,
  `recover_expired(now: datetime) -> int`, `screening_admission_available(now:
  datetime) -> bool` to `MeteringService` and the narrow metering Protocol.
- Screening availability is a conservative global check against the active
  configured call profile and prices, not an admission token or lock held over work.

- [ ] **Red:** settle a dispatched call twice and verify one charge; finalize missing
  usage and verify the reservation becomes provisional without freeing balance:

  ```python
  reservation = await admit(meter, usage_env)
  assert await meter.mark_dispatched(reservation)
  await meter.settle(reservation, usage=None, transport_status=TransportStatus.UNKNOWN,
                     error_code='provider_timeout', duration_ms=60000)
  period = await read_period(usage_env.sessions, reservation.period_start)
  assert period.reserved_usd == 0
  assert period.provisional_charged_usd == reservation.reserved_usd
  ```

  Add tests for pre-dispatch expiry, dispatch-transition race, late usage replacing
  provisional, settlement/recovery race, DB failure, cancellation and previous-month
  settlement. Run `uv run pytest tests/integration/test_ai_usage_settlement.py tests/integration/test_ai_usage_recovery.py tests/integration/test_ai_usage_concurrency.py -q`.
- [ ] **Green:** update call and period in one transaction. Release only definitely
  unsent calls. Under row-state checks, replace reservation with usage or provisional
  cost; an already-usage-settled UUID is a no-op. When replacing provisional with
  late usage, subtract the previous provisional amount first. Preserve original
  period, rate snapshot and reservation amount.

  ```python
  if call.charge_basis == ChargeBasis.USAGE:
      return
  if call.charge_basis == ChargeBasis.PROVISIONAL and usage is None:
      return
  if call.charge_basis == ChargeBasis.RESERVED:
      period.reserved_usd -= call.reserved_usd
  elif call.charge_basis == ChargeBasis.PROVISIONAL:
      period.provisional_charged_usd -= call.charged_usd
  if usage is None:
      call.charged_usd = call.reserved_usd
      call.charge_basis = ChargeBasis.PROVISIONAL
      period.provisional_charged_usd += call.charged_usd
  else:
      call.charged_usd = calculate_cost(usage, reservation.rates)
      call.charge_basis = ChargeBasis.USAGE
      period.usage_charged_usd += call.charged_usd
  ```

  Recovery scans IDs without locking first, then locks policy/period/call in order,
  rechecks lease/state and finalizes at most 100 expired calls per sweep. Admission
  invokes recovery before its own transaction; worker recovery runs independently.
  Both token-bound violations and monetary overruns set the period anomaly flag
  while preserving full calculated cost. DB settlement failures propagate an
  accounting error; committed reservations remain durable.
- [ ] Rerun targeted tests. Check the ledger reconciliation query for every period:
  outstanding reserved, usage-derived and provisional sums match counters. Verify
  recovery can be repeated without refunds or duplicate charges.

**Done:** interruption cannot turn possibly paid usage into free budget.

## Task 6: Meter Every Bounded Transport Attempt

**Depends on:** Tasks 1, 4–5.

**Files**

- Modify: `backend/src/app/integrations/llm/openai_compatible.py`, `metering.py`,
  `capabilities.py`.
- Create test helper: `backend/tests/unit/ai_usage_support.py`.
- Test: `backend/tests/unit/test_screening_adapter.py`, `test_ai_usage_transport.py`.

**Interfaces**

- Adapter constructor requires a metering Protocol implementation and capability
  profile in production. `_complete` receives an explicit `Operation` from each
  public adapter method; return types remain unchanged.
- Test helper `RecordingMeter` implements all Protocol methods, records ordered
  events/reservations, and can fail reserve/dispatch/settle. It is never imported
  by application code. Existing standalone adapter tests inject it explicitly.

- [ ] **Red:** use MockTransport to assert no HTTP request on admission denial,
  explicit output cap, correct six operation labels, paid invalid JSON settlement,
  timeout/oversized/non-200 provisional settlement and context isolation.

  ```python
  def handler(request):
      body = json.loads(request.content)
      assert body['max_tokens'] == 16384
      return httpx.Response(200, json={
          'usage': {'prompt_tokens': 10, 'completion_tokens': 2},
          'choices': [{'finish_reason': 'stop',
                       'message': {'role': 'assistant', 'content': 'invalid-json'}}],
      })
  ```

  Assert the recording meter receives known usage before the invalid-content
  exception. Run `uv run pytest tests/unit/test_screening_adapter.py tests/unit/test_ai_usage_transport.py -q`.
- [ ] **Green:** build the existing prompt, enter the privacy filter, reserve and
  commit dispatch, then issue HTTP only on dispatch success. Add the capability's
  output parameter to the request. Parse the response envelope and extract usage
  before inspecting choices/content; classify content errors without discarding
  usage. Finalize in bounded cancellation-aware cleanup with a separate metering
  session; do not retry a provider call from settlement code.

  ```python
  if not await meter.mark_dispatched(reservation):
      raise AiAccountingUnavailable()
  payload[capability.output_parameter] = capability.output_cap
  # Response envelope usage is settled before parsing message['content'].
  ```

  Never catch `AiUsageError` as `ScreeningProviderError`. Store bounded reported
  model identifiers only, reject unsafe metadata rather than persisting arbitrary
  response strings, and keep HTTPX/HTTPCore privacy filtering intact.
- [ ] Rerun targeted transport tests. Test cancellation during response reading and
  accounting I/O; prove the call remains reserved or conservatively charged and
  no sensitive sentinel appears in captured logs.

**Done:** the shared transport covers all real paid calls once, with explicit bounds.

## Task 7: API/Worker Wiring and Trusted Actor Context

**Depends on:** Task 6.

**Files**

- Modify: `backend/src/app/integrations/factories.py`, `backend/src/app/main.py`,
  `backend/src/app/worker.py`, `backend/src/app/modules/recruitment/draft_service.py`,
  `backend/src/app/modules/applications/compare_service.py`,
  `backend/src/app/modules/applications/screening_service.py`,
  `backend/src/app/modules/interviews/prep_service.py`,
  `backend/src/app/modules/interviews/reschedule_assist.py`.
- Test: `backend/tests/integration/test_ai_usage_feature_coverage.py`;
  modify `test_job_draft_api.py`, `test_candidate_compare_api.py`,
  `test_interview_prep_api.py`, `test_reschedule_assist_api.py` in the same folder.
- Modify tests: `backend/tests/unit/test_application_worker_jobs.py`,
  `test_screening_worker.py`; create `test_ai_usage_lifecycle.py`.

**Interfaces**

- `build_screening_llm(settings, *, meter)` injects metering and capability resolution
  without contacting a provider. Missing AI config still returns `None`.
- API stores `app.state.ai_usage_meter` and an Admin service built from its session
  factory. Worker constructs its own meter against that same database.
- Each of the four interactive services wraps the exact LLM await in
  `ai_call_context(CallContext('API', actor_id))`; screening uses `('WORKER', None)`.

- [ ] **Red:** integration tests call each existing feature with a real shared
  adapter + MockTransport + persistent meter. Verify correct source/actor,
  provider/model fallback and usage surviving business rollback. Add missing-profile
  tests that fail at call time while health/OpenAPI remain available.
  Run `uv run pytest tests/integration/test_ai_usage_feature_coverage.py tests/unit/test_ai_usage_lifecycle.py -q`.
- [ ] **Green:** inject the independent meter in lifespan/factories. Scope actor
  context only around calls and reset it in `finally`. Do not derive identities
  from request bodies or a candidate email. Update existing fake tests to assert
  their received context explicitly rather than silently pretending to meter them.

  ```python
  with ai_call_context(CallContext(execution_source='API', actor_id=actor_id)):
      raw = await self.llm.draft_job(brief, timeout=timeout)
  ```

  Add `_AiUsageRecoverySweeper` using the existing sweeper lifecycle, interval 60
  seconds, bounded recovery and shutdown draining. Run it on worker startup only
  against the configured operational database; this is not a migration or purge.
  Keep all existing worker jobs, timeout behavior and shutdown cleanup intact.
- [ ] Rerun coverage/lifecycle tests and the four existing feature API files.
  Check startup code neither seeds policy nor opens a new database dependency for
  `/health`; missing policy is a call-time accounting error.

**Done:** API and worker use shared durable accounting with authentic attribution.

## Task 8: Screening Pause/Resume and Safe Pending-State DTO

**Depends on:** Tasks 5 and 7.

**Files**

- Modify: `backend/src/app/modules/applications/screening_service.py`,
  `screening_repository.py`, `worker.py`, `schemas.py`, `review_service.py`.
- Test: `backend/tests/integration/test_ai_usage_screening_pause.py`,
  `test_screening_claims.py`, `test_screening_processing.py`,
  `test_screening_concurrency.py`; modify `backend/tests/unit/test_screening_worker.py`.

**Interfaces**

- Add `pause_for_ai_budget(session, claim, now)` repository update guarded by live
  claim token, lease, pending status; service commits it and returns `False`.
- Extend `claim_due(..., exclude_ids: set[int] | None = None)`; batches remember
  denied application IDs and do not reclaim them in that sweep.
- Add optional employee-safe DTO fields `ai_budget_waiting_since` and
  `ai_temporarily_unavailable` (boolean computed from current capability/accounting
  availability, not a new persisted failure code). Neither exposes money.

- [ ] **Red:** deny before parsing and between parser/scorer on attempt 3; assert
  pending state, no deadline, cached profile retained and attempt count restored.
  Verify increase/new month/settlement frees admission, stale owner cannot pause,
  and accounting errors do not become provider exhaustion. Run
  `uv run pytest tests/integration/test_ai_usage_screening_pause.py tests/unit/test_screening_worker.py -q`.
- [ ] **Green:** catch budget/accounting domain errors before provider failures.
  Reuse the live claim predicate; release claim, decrement its attempt increment
  with floor zero, set waiting marker, retain paid ledger entries and return without
  `_complete` or parse-failed side effects. Clear the marker on resumed processing.

  ```python
  row.ai_attempt_count = max(0, row.ai_attempt_count - 1)
  row.ai_claim_token = None
  row.ai_claim_expires_at = None
  row.ai_budget_waiting_since = now
  ```

  Batches perform a conservative availability check before new claims; do not use
  that read as a replacement for per-call admission. Generic accounting outages
  use the generic unavailable DTO flag; budget waiting uses the timestamp. Because
  the waiting timestamp records all admission pauses, display the generic flag
  first when it is true; do not mislabel an accounting outage as exhausted budget.
- [ ] Rerun targeted tests plus existing claim/processing/concurrency tests. Test
  the same application across enough sweeps to exceed the old attempt limit and
  prove budget waiting still does not trigger attempts-exhausted.

**Done:** budget enforcement delays screening without changing hiring outcomes.

## Task 9: Reporting Projections and Protected Admin HTTP API

**Depends on:** Tasks 2–5 and 7.

**Files**

- Create: `backend/src/app/modules/ai_usage/reporting.py`, `router.py`.
- Modify: `backend/src/app/modules/ai_usage/schemas.py`, `repository.py`,
  `backend/src/app/api/v1/router.py`, `backend/src/app/core/adapters.py`.
- Test: `backend/tests/integration/test_ai_usage_api.py`,
  `test_ai_usage_reports.py`, `backend/tests/unit/test_ai_usage_cursors.py`.

**Interfaces**

- Define `AiUsageFilters`, `AiUsageCallRead`, `AiUsageCallPageRead`,
  `AiUsageSummaryRead`, `AiBudgetRead` and complete nested grouping DTOs named in
  the spec. Safe call rows include applied prices; no arbitrary ORM serialization.
- `AiUsageReportingService(sessions)` exposes `budget()`, `summary(filters)` and
  `calls(filters, cursor, limit)`; reads use a consistent snapshot. Budget creation
  is a short explicit transaction before reporting, not a router commit.
- `get_ai_usage_admin_service(request)` and
  `get_ai_usage_reporting_service(request)` inject services. Register every spec
  endpoint under `/api/v1/admin/ai-usage` with `AdminPrincipal`.
- In `test_ai_usage_api.py`, define `admin_client`/`hr_client` AsyncClient fixtures
  using `create_app` and its lifespan, plus `admin_headers`/`hr_headers` obtained
  through the real login flow. Reuse `active_account_factory` and existing
  `test_job_draft_api.py` account/login patterns; do not bypass backend permission
  checks. The settings DTO includes runtime capability readiness resolved by the
  current process, separate from persisted policy values.

- [ ] **Red:** test anonymous/non-Admin access for all nine endpoints, no-store
  headers, decimal strings, stale settings, zero/provisional/null counts, partial
  cache coverage, 12-month validation, keyset ties and filter mismatch:

  ```python
  response = await hr_client.get('/api/v1/admin/ai-usage/calls', headers=hr_headers)
  assert response.status_code == 403
  response = await admin_client.get('/api/v1/admin/ai-usage/budget', headers=admin_headers)
  assert response.status_code == 200
  assert isinstance(response.json()['limit_usd'], str)
  assert response.headers['cache-control'] == 'private, no-store'
  ```

  Add seeded sentinel data in provider payloads and verify all safe DTOs omit it.
  Run `uv run pytest tests/integration/test_ai_usage_api.py tests/integration/test_ai_usage_reports.py tests/unit/test_ai_usage_cursors.py -q`.
- [ ] **Green:** assemble router → service → repository. Aggregate SQL by company
  day/operation/provider-model/actor, separating dispatched and blocked calls,
  provisional and known cost, known counters and unknown coverage. Use exact
  half-open filters and no join to candidate/business tables. Actor display names
  come from accounts at read time.

  ```python
  statement = statement.where(AiUsageCall.started_at >= filters.from_ts,
                               AiUsageCall.started_at < filters.to_ts)
  ```

  Encode cursor timestamp, UUID and SHA-256 digest of normalized filters as bounded
  URL-safe JSON. Validate all members, timezone and digest on decode; report 422
  locally without changing existing cursor errors. `GET /budget` stays unfiltered.
- [ ] Rerun API/report tests, audit visibility tests and unreachable-DB health test
  (`uv run pytest tests/unit/test_audit_visibility.py tests/integration/test_api.py -q`).
  Exercise settings writes through HTTP, including safe anomaly acknowledgement.

**Done:** Admin receives complete real data; employees cannot query usage or prices.

## Task 10: Admin Dashboard, Filters and Call History

**Depends on:** Task 9 HTTP contracts.

**Files**

- Create under `frontend/src/features/admin/ai-usage/`: `types.ts`, `api.ts`,
  `queries.ts`, `format.ts`, `AiUsagePage.tsx`, `UsageFilters.tsx`, `UsageCharts.tsx`,
  `UsageHistory.tsx`, `testUtils.tsx`, `api.test.ts`, `format.test.ts`,
  `AiUsagePage.test.tsx`.
- Modify: `frontend/src/routes/routes.tsx`,
  `frontend/src/shared/layouts/DashboardLayout.tsx`,
  `frontend/src/shared/layouts/DashboardLayout.test.tsx`,
  `frontend/src/routes/routes.test.tsx`.

**Interfaces**

- Type money/rates as strings; preserve DTO nulls. API functions
  `getAiUsageSettings(token)`, `getAiBudget(token)`, `getAiUsageSummary(token,
  filters)`, `listAiUsageCalls(token, filters, cursor)` use the shared HTTP client.
- Query keys are `['ai-usage','settings']`, `['ai-usage','budget']`,
  `['ai-usage','summary',filters]`, `['ai-usage','calls',filters]`. Page queries use
  `authorized(...)`, calls use TanStack infinite query and no mutation retry.
- Test helpers expose `renderAiUsage()`, `adminUsageRoutes(overrides)` and
  `usageBudgetFixture()`, `usageSummaryFixture()`, `usageCallFixture()` with complete
  schema-valid synthetic DTOs. Reuse existing auth/CSRF fixture patterns.

- [ ] **Red:** verify loading/error/empty states, null cache display, known and
  provisional separation, filtering and cursor pagination; changing filters does
  not filter/refetch the unfiltered budget card. Add navigation access tests.

  ```tsx
  stubFetch(adminUsageRoutes({
    'GET /api/v1/admin/ai-usage/calls': () => jsonResponse({
      items: [usageCallFixture({ cache_read_tokens: null })], next_cursor: null,
    }),
  }));
  renderAiUsage();
  expect(await screen.findByText('Không có dữ liệu cache')).toBeInTheDocument();
  ```

  From `frontend/` run `pnpm test -- src/features/admin/ai-usage src/shared/layouts/DashboardLayout.test.tsx src/routes/routes.test.tsx`.
- [ ] **Green:** add guarded `/app/admin/ai-usage` and an Admin-only navigation item.
  Render budget cards, applied report filters, daily SVG trends with accessible
  labels/data table, grouped totals and expandable price snapshots. Format money
  from strings to display tiny costs without changing ledger values; any number
  conversion is confined to plotting. Missing values stay visibly unknown.

  ```tsx
  <p>{call.cache_read_tokens === null
    ? 'Không có dữ liệu cache'
    : `${call.cache_read_tokens.toLocaleString('vi-VN')} token cache`}</p>
  ```

  Separate settings, budget and reporting query failures so one failed graph does
  not replace the whole screen. Show tracking start and company timezone. Tailwind
  only; no mocked production state or new CSS files.
- [ ] Rerun targeted behavioral tests and `pnpm run typecheck`.

**Done:** Admin can inspect real usage, and navigation does not grant employee access.

## Task 11: Editable Budget/Prices and Conflict Handling

**Depends on:** Tasks 3, 9–10.

**Files**

- Create: `frontend/src/features/admin/ai-usage/BudgetPricingForm.tsx`,
  `BudgetPricingForm.test.tsx`.
- Modify same folder: `api.ts`, `types.ts`, `queries.ts`, `AiUsagePage.tsx`,
  `api.test.ts`.

**Interfaces**

- Add `updateAiBudget`, `updateAiDefaultPrice`, `upsertAiPriceOverride`,
  `removeAiPriceOverride`, `acknowledgeAiUsageAnomaly` with token/body signatures
  matching Task 9 DTOs. Form props are `{ settings, budget, onSaved }`; use returned
  version on success rather than guessing the next version.

- [ ] **Red:** submit `$150`, assert literal decimal string plus current version,
  then verify updated budget. Cover default/override edit/delete, precision errors,
  limit-below-commitments, conflict reload and no retry on failed writes:

  ```tsx
  const user = userEvent.setup();
  await user.clear(screen.getByLabelText('Ngân sách tháng (USD)'));
  await user.type(screen.getByLabelText('Ngân sách tháng (USD)'), '150');
  await user.click(screen.getByRole('button', { name: 'Lưu ngân sách' }));
  expect(calls.find(call => call.method === 'PUT' && call.path.endsWith('/budget'))?.body)
    .toEqual({ monthly_limit_usd: '150', expected_version: 1 });
  ```

  Run `pnpm test -- src/features/admin/ai-usage/BudgetPricingForm.test.tsx src/features/admin/ai-usage/api.test.ts`.
- [ ] **Green:** use decimal text inputs; validate lexical precision without
  floating-point rounding. On conflict preserve entered values and offer reload;
  never overwrite silently. Invalidate settings, budget, summary and call keys
  after a successful change. Show capability readiness and anomaly controls only
  when their server-provided preconditions permit them.

  ```tsx
  mutationFn: (body: AiBudgetUpdate) => authorized(token => updateAiBudget(token, body)),
  retry: false,
  ```

- [ ] Rerun targeted tests; verify historical call price snapshots remain the old
  values after editing rates and default reset is an explicit form action.

**Done:** Admin can edit internal accounting without corrupting history or stale writes.

## Task 12: Employee AI Errors and Screening Waiting Indicator

**Depends on:** Tasks 7–9.

**Files**

- Create: `frontend/src/shared/utils/aiUsageError.ts`, `aiUsageError.test.ts`.
- Modify: `frontend/src/features/jobs/api.ts`, `AiDraftPanel.tsx`;
  `frontend/src/features/applications/api.ts`, `types.ts`, `display.tsx`,
  `ApplicationPipeline.tsx`, `ApplicationReviewModal.tsx`;
  `frontend/src/features/interviews/api.ts`, `InterviewPrepPanel.tsx`,
  `RescheduleAssistModal.tsx`.
- Test: create `frontend/src/features/jobs/AiDraftPanel.test.tsx`,
  `frontend/src/features/applications/CandidateComparisonModal.test.tsx`,
  `frontend/src/features/interviews/InterviewPrepPanel.test.tsx`,
  `RescheduleAssistModal.test.tsx`; modify existing application pipeline/review tests
  and the three feature `api.test.ts` files.

**Interfaces**

- `describeAiUsageError(error: unknown): string | null` recognizes only
  `ai_budget_exceeded`, `ai_budget_unverifiable`, `ai_accounting_unavailable`.
  Existing job/compare/prep error describers call it before generic status branches.
- Application DTO/types map the waiting/unavailable fields from Task 8; old
  fixtures explicitly initialize them to null/false.

- [ ] **Red:** for each interactive surface return the spec's 409 error and verify
  its specific message, no automatic regeneration, existing form/notes preserved
  and manual controls still usable. Test both pending indicators without dollars.
  Run `pnpm test -- src/shared/utils/aiUsageError.test.ts src/features/jobs/AiDraftPanel.test.tsx src/features/applications src/features/interviews`.
- [ ] **Green:** centralize only the three shared accounting messages and retain
  feature-specific provider/validation messages:

  ```ts
  const usageMessage = describeAiUsageError(error);
  if (usageMessage !== null) return usageMessage;
  ```

  Ensure comparison/reschedule query-driven AI calls disable automatic retry for
  these errors, and revisiting a failed result does not silently generate calls.
  Keep normal pending-list polling. Display budget waiting separately from generic
  AI unavailability; neither displays Admin-only cost details.
- [ ] Rerun targeted UI/API tests and typecheck. Verify manual job creation,
  interview scheduling and saved interview notes remain available after denial.

**Done:** people understand the pause and can continue manual work.

## Task 13: Full Flow, Documentation and Final Verification

**Depends on:** all prior tasks.

**Files**

- Create: `frontend/tests/e2e/ai-usage.spec.ts`,
  `frontend/tests/e2e/ai-provider.ts`,
  `frontend/tests/e2e/ai-usage-setup.ts`,
  `frontend/playwright.ai-usage.config.ts`.
- Modify: `frontend/tests/e2e/support.ts` only to reuse its existing verified DB,
  login and CLI helpers; keep other browser configurations unchanged.
- Modify docs: `README.md`, `docs/architecture/overview.md`,
  `docs/guides/local-development.md`, `docs/guides/prototype-quickstart.md`,
  `docs/TIEN_DO_DU_AN.md`.

- [ ] **Red:** implement a test-only local HTTP provider accepting the existing
  `/chat/completions` shape. Return valid job-draft JSON plus fixed usage, count
  requests and expose counts only on the local test harness. Its launcher starts
  a separate API pointed at the dedicated E2E DB, explicitly selects the verified
  text capability, and cleans up only its own processes.

  Use a separate Playwright config extending the current config, with the dedicated
  setup above. Verify all E2E database settings through the existing guard before
  global setup resets accounts. Stop if missing or mismatched; never silently
  substitute the application's database. Use real HTTP to the API/provider, not
  browser interception, for accounting assertions.

  ```ts
  test('admin budget blocks a real HR AI call', async ({ page }) => {
    await page.goto('/login');
    await page.getByLabel('Email công việc').fill(ADMIN_EMAIL);
    await page.getByLabel('Mật khẩu').fill(ADMIN_PASSWORD);
    await page.getByRole('button', { name: 'Đăng nhập', exact: true }).click();
    await page.goto('/app/admin/ai-usage');
    await expect(page.getByText('Chi phí theo đơn giá Admin')).toBeVisible();
  });
  ```

  Extend this test with UI budget save, a separate HR context, one successful
  draft, safe usage history and a second denied call. Set the limit to current
  committed charge before the denial; assert the local provider count does not
  increase. Restore the test policy in cleanup. Add direct non-Admin API denial.
- [ ] Run from `frontend/` after the separate test environment is verified:
  `pnpm exec playwright test --config=playwright.ai-usage.config.ts`.
  If it exposes missing integration behavior, preserve that failure as Red before
  fixing the relevant wiring, then rerun for Green. If the complete feature already
  passes, keep the regression coverage without manufacturing a failure or changing
  working application behavior. Never use a real provider or live budget as the fixture.
- [ ] Update the named docs to describe implemented status, route, capability
  activation, default prices, `$100` recurring policy, tracking start, conservative
  reservations, provisional charges, month rollover and screening pause/resume.
  Keep the agreed spec/plan as task records. Do not describe reports as implemented
  until their behavior is verified; documentation outside dedicated Vietnamese
  guides remains English.
- [ ] Run the final matrix below, review the complete diff and reconcile every spec
  acceptance criterion to the named tests. Fix failures in scope; record unavailable
  prerequisites and skipped integration/browser evidence explicitly.

**Done:** real browser/API/provider flow works on dedicated fixtures, documentation
matches implementation, and required checks have fresh evidence.

## Final Verification and Handoff

Spec acceptance coverage:

| Spec criterion | Tasks providing implementation and evidence |
| --- | --- |
| 1. Coverage and attribution | 6–8 and 13 |
| 2. Pricing and cache accounting | 1–3, 6 and 11 |
| 3. Concurrent admission | 4–5 |
| 4. Settlement and recovery | 5–7 |
| 5. Provider bounds | 1, 5–7 |
| 6. Month transitions | 1, 3–5 and 8 |
| 7. Worker behavior | 7–8 and 12 |
| 8. Authorization and privacy | 6–7, 9–10 and 13 |
| 9. Admin UI and employee errors | 10–13 |
| 10. Schema and audit | 2–5 and 9 |

From `backend/`, with `TEST_DATABASE_URL` already pointing to the verified migrated
test database:

```sh
uv run ruff check .
uv run ruff format --check .
uv run pytest
```

Inspect migration history and reviewed SQL separately; run `uv run alembic current`
and `uv run alembic check` only with `DATABASE_URL` explicitly bound to the approved
dedicated migrated database. A skipped database suite is not evidence for concurrent
budget enforcement or recovery. Never migrate the application database as a test.

From `frontend/`:

```sh
pnpm run typecheck
pnpm run build
pnpm test
pnpm exec playwright test --config=playwright.ai-usage.config.ts
```

Review authorization, decimals, cancellation, stale claims, month boundaries,
partial cache metadata, optimistic updates and preservation of unrelated code.
Run `git diff --check` and inspect new untracked files as well as tracked changes.
Check local documentation links and exact environment variable names. Do not run
the whole browser suite unless the dedicated environment and its destructive setup
are authorized; report precisely which browser tests actually ran.

Hand off changed files, Red/Green evidence, actual check results, remaining limits
and activation instructions. Do not commit, push, deploy or change retained data.
Implementation starts only after the user agrees to this plan, per the workflow.
The default execution path is inline with review checkpoints; offer delegated
execution only as an explicit choice, never spawn agents while merely planning.

For this plan-only change, verify spec coverage, interface consistency, file paths,
links, examples, placeholders and whitespace. Application tests, migrations and
browser launches are not part of writing the plan.
