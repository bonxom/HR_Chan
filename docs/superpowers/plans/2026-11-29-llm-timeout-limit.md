# Extended LLM Screening Timeout Implementation Plan

## Goal and References

Implement the approved [extended LLM timeout spec](../specs/2026-11-29-llm-timeout-limit-design.md)
following [backend conventions](../../engineering/conventions/backend.md) and
[testing conventions](../../engineering/conventions/testing.md).

## Constraints and Dependencies

- Default `llm_timeout_seconds` remains `10.0`, default attempt budget remains `60s`,
  and default claim lease remains `180s`.
- Existing test monkeypatches on `screening_service.ATTEMPT_TIMEOUT_SECONDS` must keep
  working when `llm_timeout_seconds <= 10`.

## Task 1: Settings and Adapter Timeout Bound (1800s)

- [x] Update `backend/tests/unit/test_screening_settings.py` and
  `backend/tests/unit/test_screening_adapter.py` to test `1800` (accepted) and
  `1800.01` (rejected).
- [x] Run targeted pytest; observe Red (`1800` fails while `le=10` is active).
- [x] Update `le=1800` in `backend/src/app/core/config.py` and `timeout <= 1800` in
  `backend/src/app/integrations/llm/openai_compatible.py`.
- [x] Rerun targeted pytest; observe Green.

## Task 2: Attempt Budget and Claim Lease Scaling

- [x] Add unit tests verifying `attempt_timeout_seconds` and `claim_lease_seconds`
  for `10.0` (`60` / `180`) and `1800.0` (`3610` / `3730`), and that `screen_due_batch`
  forwards the scaled lease to `claim_due`.
- [x] Run targeted pytest; observe Red (`ImportError` / missing helpers).
- [x] Add `attempt_timeout_seconds` in
  `backend/src/app/modules/applications/screening_service.py`, `lease_seconds` +
  `claim_lease_seconds` in `backend/src/app/modules/applications/screening_repository.py`,
  and wire it in `backend/src/app/modules/applications/worker.py`.
- [x] Rerun targeted pytest; observe Green.

## Task 3: Documentation and Final Verification

- [x] Update timeout notes in `backend/.env.example`,
  `docs/guides/local-development.md`, and `docs/business/implementation-notes.md`.
- [x] Run `uv run ruff check .`, `uv run ruff format --check .`, and full `uv run pytest`
  from `backend/`.
- [x] Restart `uvicorn` and `app.worker` to pick up `backend/.env`.
