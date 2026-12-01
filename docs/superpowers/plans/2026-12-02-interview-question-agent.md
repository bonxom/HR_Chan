# Interview Question Agent Implementation Plan

## Goal and References

Implement the [interview question agent design](../specs/2026-12-02-interview-question-agent-design.md),
following the [testing conventions](../../engineering/conventions/testing.md).

## Constraints and Dependencies

This work builds on `feat/ai-job-draft`, which provides the shared LLM adapter and
`app.state.screening_llm`. Integration tests need `TEST_DATABASE_URL` migrated to
`0010`.

## Task 1: Context, scrubbing and normalization

- [ ] Write `tests/unit/test_interview_prep_context.py`.
- [ ] Implement `modules/interviews/prep_schemas.py` and the pure functions in
  `modules/interviews/prep_service.py`.

## Task 2: Adapter `interview_questions`

- [ ] Add cases to `tests/unit/test_screening_adapter.py`.
- [ ] Implement the method in `integrations/llm/openai_compatible.py` and add the
  prompt version to `integrations/llm/screening.py`.

## Task 3: Table, service and endpoints

- [ ] Write `tests/integration/test_interview_prep_api.py` and add the new routes to
  the route list in `tests/integration/test_api.py`.
- [ ] Add migration `0010_interview_prep.py`, the `InterviewPrep` model,
  `InterviewPrepService` and the three routes.

## Task 4: Frontend panel

- [ ] Write `InterviewPrepPanel.test.tsx` and add `api.test.ts` cases.
- [ ] Implement the types, the API functions, `InterviewPrepPanel.tsx`, and mount the
  panel in `InterviewProfileModal`.

## Final Verification and Handoff

- Backend: full `pytest` against `127.0.0.1`, plus `ruff check` and `ruff format --check`.
- Frontend: `vitest run`, `tsc --noEmit`, `vite build`.
- Run once with Gemini.
- Update `docs/TIEN_DO_DU_AN.md`.
