# Extended LLM Screening Timeout Limit

## Goal and Context

`Settings.llm_timeout_seconds` in [config.py](../../../backend/src/app/core/config.py)
and `OpenAICompatibleScreeningLLM` in
[openai_compatible.py](../../../backend/src/app/integrations/llm/openai_compatible.py)
cap each provider request at 10 seconds, while
[screening_service.py](../../../backend/src/app/modules/applications/screening_service.py)
bounds the entire attempt (`parse_cv` + `score_cv`) to `ATTEMPT_TIMEOUT_SECONDS = 60`
and [screening_repository.py](../../../backend/src/app/modules/applications/screening_repository.py)
leases claims for `CLAIM_LEASE_SECONDS = 180`. Reasoning or slower local/hosted LLM
providers can exceed 10 seconds, so `LLM_TIMEOUT_SECONDS=1800` (30 minutes) fails
startup validation.

## Scope

Included:

- Raise the configurable `llm_timeout_seconds` upper limit from `10` to `1800` seconds
  while keeping `10.0` as the default.
- Scale the screening attempt timeout and claim lease duration proportionally when
  `llm_timeout_seconds > 10` so slow provider calls are not cancelled mid-flight or
  re-claimed by another worker.
- Update `.env.example`, development docs, and unit tests.

Excluded:

- Database migrations (existing `ai_claim_expires_at` is `timestamptz`).
- Changes to non-LLM timeouts (ClamAV, Turnstile, SMTP).

## Requirements and Expected Behavior

- `LLM_TIMEOUT_SECONDS` accepts any finite float `0 < value <= 1800`, defaulting to `10.0`.
- Values `<= 0`, `> 1800`, `NaN`, or `inf` fail Pydantic validation on `Settings` and
  `ValueError` on `OpenAICompatibleScreeningLLM`.
- When `llm_timeout_seconds <= 10`, `ScreeningService` keeps `ATTEMPT_TIMEOUT_SECONDS`
  (60s) and `claim_due` keeps `CLAIM_LEASE_SECONDS` (180s).
- When `llm_timeout_seconds > 10`, `ScreeningService` uses an attempt budget of
  `2 * llm_timeout_seconds + PERSISTENCE_RESERVE_SECONDS` (for `parse_cv`, `score_cv`,
  and final DB persistence), and `screen_due_batch` passes a lease duration strictly
  greater than that attempt budget (`max(CLAIM_LEASE_SECONDS, ceil(attempt_budget + 120))`).

## Design and Alternatives

Add pure helper functions `attempt_timeout_seconds(settings)` in
`screening_service.py` and `claim_lease_seconds(settings)` in
`screening_repository.py` (used by `applications/worker.py`). Alternative: hardcode
`ATTEMPT_TIMEOUT_SECONDS = 3610` and `CLAIM_LEASE_SECONDS = 3730` globally; rejected
because existing 10s-default screening runs and concurrency tests expect the tighter
60s/180s bounds unless a longer LLM timeout is configured.

## API Contract and Errors

Not applicable: internal worker and configuration bounds only; HTTP APIs are unchanged.

## Storage and Migration

Not applicable: no schema or migration changes.

## Acceptance Criteria and Verification

- Unit tests verify `1800` is accepted and `1800.01` is rejected in both `Settings` and
  `OpenAICompatibleScreeningLLM`, and verify attempt/lease scaling for `10` vs `1800`.
- Backend Ruff lint/format checks and full `pytest` suite pass.
