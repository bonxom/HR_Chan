# AI Job Draft Implementation Plan

## Goal and References

Implement the [AI job draft design](../specs/2026-12-01-ai-job-draft-design.md)
following the [testing conventions](../../engineering/conventions/testing.md).

## Constraints and Dependencies

Reuse the screening LLM settings and the `POST /jobs` create flow. Add no migration.
Integration tests need `TEST_DATABASE_URL` (the Docker Compose database).

## Task 1: Draft contract and normalization

- [ ] Test `tests/unit/test_job_draft_normalize.py`: weight rescaling, floors,
  duplicates, truncation and invalid output.
- [ ] Implement `modules/recruitment/draft_schemas.py` and `normalize_draft` in
  `modules/recruitment/draft_service.py`.

## Task 2: Adapter `draft_job`

- [ ] Test the new cases in `tests/unit/test_screening_adapter.py` (valid JSON, bad
  JSON, 5xx, data envelope, per-call timeout).
- [ ] Implement `draft_job` in `integrations/llm/openai_compatible.py`, with its
  prompt version in `integrations/llm/screening.py`.

## Task 3: Endpoint and wiring

- [ ] Test `tests/integration/test_job_draft_api.py` against the status table in the spec.
- [ ] Implement `JobDraftService.draft`, the `POST /jobs/draft` route, the
  `screening_llm` app state in `main.py`, and `get_job_draft_llm` in `core/adapters.py`.

## Task 4: Frontend

- [ ] Test `generateJobDraft` in `features/jobs/api.test.ts`, the panel in
  `AiDraftPanel.test.tsx`, and the modal fill in `HrJobManagement.test.tsx`.
- [ ] Implement the types, `api.ts`, `AiDraftPanel.tsx`, `criteriaDraftFromAi` in
  `CriteriaEditor.tsx`, and the `JobFormModal.tsx` integration.

## Final Verification and Handoff

- `backend`: `uv run pytest` (unit, plus integration with `TEST_DATABASE_URL`),
  `uv run ruff check .`, `uv run ruff format --check .`
- `frontend`: tests, lint, typecheck and build scripts from `package.json`.
- Update `docs/TIEN_DO_DU_AN.md` and review the diff.
