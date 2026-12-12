# Semantic Job Recommendations: Implementation Plan

Spec: [2026-12-13-semantic-job-recommendations-design.md](../specs/2026-12-13-semantic-job-recommendations-design.md).
Branch: `feat/semantic-job-recommendations`, from `main`. TDD throughout, with fake LLMs
and embeddings only.

1. **Metering for anonymous calls.**
   - Migration `0014`: the `PUBLIC` source and four operations, with a downgrade.
   - `valid_call_context` shared by the context manager and `reserve`.
   - Admin AI usage labels and the source filter.
2. **Shared metering lifecycle.** Extract `run_metered` from `_complete`. Existing
   adapter tests must stay green.
3. **Embedding adapter.** `OpenAICompatibleEmbeddingClient`, settings,
   `build_embedding_client`, `app.state.embedding_client`, `get_embedding_client`.
4. **Pure rules.** `strip_cv_header`, `build_query_context`, `parse_query`,
   `query_text`, `job_text`, `fit_level`, `explanation_context`,
   `normalize_explanations`.
5. **LLM agents.** `rewrite_job_query` and `explain_job_matches`, with their prompt
   versions and protocol entries.
6. **Repository and indexing.**
   - Snapshot rows (`JobRow`), `semantic_search`, `newest_open_jobs`, `criteria_for`.
   - Guarded `store_embedding`.
   - `index_open_jobs` and the `embed-open-jobs` worker job.
   - Clear `embedding` on text or criteria changes.
7. **Service and router.** `POST /api/v1/public/job-matches` with the upload
   capability, reading the stored CV in memory, and the fallback paths.
8. **Remove the keyword matcher.** Backend module, route and tests.
9. **Frontend.** In `ApplyModal` without a preselected job: the "Mong muốn công việc"
   field, the "Việc làm phù hợp" button, `MatchResults` after the upload, show-all and
   fallback. Delete `features/recommendations`.
10. **Docs.** `.env.example` and `TIEN_DO_DU_AN.md`.
11. **Verification.** `alembic upgrade`/`downgrade` on the test DB, full `pytest`, ruff,
    `vitest`, `tsc` and `vite build`.
