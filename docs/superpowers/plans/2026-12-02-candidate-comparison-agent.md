# Candidate Comparison Agent Implementation Plan

## Goal and References

Implement the [candidate comparison agent design](../specs/2026-12-02-candidate-comparison-agent-design.md),
following the [testing conventions](../../engineering/conventions/testing.md).

## Constraints and Dependencies

This work builds on `feat/interview-question-agent`, which provides `get_llm`, the
shared adapter and `ConfirmDialog`. No migration is needed.

## Task 1: Shared PII module

- [ ] Move the scrubbing helpers to `app/core/pii.py` and keep
  `test_interview_prep_context.py` green.

## Task 2: Context and normalization

- [ ] Write `tests/unit/test_candidate_compare.py`.
- [ ] Implement `applications/compare_schemas.py` and the pure functions in
  `applications/compare_service.py`.

## Task 3: Adapter

- [ ] Add `compare_candidates` cases to `tests/unit/test_screening_adapter.py`.
- [ ] Implement the adapter method and its prompt version.

## Task 4: Endpoint

- [ ] Write `tests/integration/test_candidate_compare_api.py` and add the route to
  the route list in `test_api.py`.
- [ ] Implement `ApplicationCompareService` and `POST /applications/compare`.

## Task 5: Frontend

- [ ] Add the pipeline tests (selection, request, modal) and the `api.test.ts` cases.
- [ ] Implement the types, the API, the pipeline selection and
  `CandidateComparisonModal.tsx`.

## Final Verification and Handoff

- Backend: full `pytest`, `ruff check`, `ruff format --check`.
- Frontend: `vitest run`, `tsc --noEmit`, `vite build`.
- Run one comparison with Gemini.
- Update `docs/TIEN_DO_DU_AN.md`.
