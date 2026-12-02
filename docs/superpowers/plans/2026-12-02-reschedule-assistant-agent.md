# Reschedule Assistant Agent Implementation Plan

## Goal and References

Implement the [reschedule assistant design](../specs/2026-12-02-reschedule-assistant-agent-design.md)
following the [testing conventions](../../engineering/conventions/testing.md).

## Constraints and Dependencies

This work builds on `feat/candidate-comparison-agent`, which provides `app/core/pii.py`,
`get_llm` and the shared adapter. Integration tests need the test DB migrated to `0011`.

## Task 1: Windows and ranking

- [ ] Write `tests/unit/test_reschedule_assist.py`.
- [ ] Implement `interviews/reschedule_schemas.py` and the pure functions in
  `interviews/reschedule_assist.py`.

## Task 2: Adapter

- [ ] Add `extract_reschedule` cases to `test_screening_adapter.py`.
- [ ] Implement the method and its prompt version.

## Task 3: Endpoint, view, message and template

- [ ] Write `tests/integration/test_reschedule_assist_api.py` and update the route list
  in `test_api.py`.
- [ ] Implement `InterviewScheduler.free_slots`, `RescheduleAssistService`, the route,
  `InterviewView.RESCHEDULE`, `RescheduleIn.message`, migration `0011` and the seed.

## Task 4: Frontend

- [ ] Add the tab, panel and confirmation tests in `InterviewCalendar.test.tsx`, plus
  `api.test.ts` cases.
- [ ] Implement the types, the API, `RescheduleAssistModal.tsx`, the new view and the
  optional message in `RescheduleModal`.

## Final Verification and Handoff

- Backend: full `pytest`, `ruff check`, `ruff format --check`.
- Frontend: `vitest run`, `tsc --noEmit`, `vite build`.
- Run once with Gemini.
- Update `docs/TIEN_DO_DU_AN.md`.
