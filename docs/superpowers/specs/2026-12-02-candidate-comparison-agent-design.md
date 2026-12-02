# Candidate Comparison Agent Design

## Goal and Context

To compare candidates for the same posting, HR opens each application in the review
modal one at a time. This agent compares 2–5 applications at once. The inputs are the
applications' parsed CVs and AI criterion scores, with PII removed. The agent returns
strengths and weaknesses for each candidate, an assessment of the mandatory criteria,
and a suggested interview priority with reasons. HR still decides whether to invite or
reject, using the existing review modal.

Actor: HR only.

## Scope

Included:

- `POST /api/v1/applications/compare`.
- A job filter, row selection and a compare action in the application pipeline.
- A result modal that links to each review modal.

Excluded: storing comparisons (nothing is persisted, so there is no migration),
changing any application status, and comparing across postings.

## Requirements and Expected Behavior

- The request must contain 2–5 distinct ids. Every application must belong to the
  same posting, be in `PENDING_HR_REVIEW`, and have a valid saved AI result.
- Candidates are labelled `A`–`E` in the order HR selected them. The provider sees
  only labels. Every candidate's name, email and phone is scrubbed from all free text
  of the whole group, so one candidate's name cannot leak through another's CV.
- Mandatory criterion results (score, floor, met) shown to HR come from the saved AI
  result, not from the comparison model. The model only writes text and the ranking.
- The output is accepted only when every sent label appears exactly once and the
  ranks are exactly 1..n. Text and list lengths are clipped.
- Each comparison records `APPLICATION_VIEWED` once per application.
- Errors and limits match the other agents: 10 comparisons per HR per hour, and a
  provider call capped at 60 seconds.

## Design and Alternatives

Router → `ApplicationCompareService` → `OpenAICompatibleScreeningLLM.compare_candidates`.
`build_compare_context` and `normalize_comparison` are pure functions. PII scrubbing
moves to `app/core/pii.py`, which the interview prep agent also uses.

Considered and rejected: persisting comparison history (HR chose an on-demand view),
and taking mandatory results from the model (stored data is authoritative).

## API Contract and Errors

Request `CompareIn`: `application_ids` (2–5 distinct ids).

Response `CompareOut`: `job_id`, `job_title`, `model`, `generated_at`, `summary`,
and `candidates[]`. Each candidate has `application_id`, `full_name`, `label`,
`rank`, `rank_reason`, `ai_total_score`, `recommendation`, `mandatory[]`
(`name`, `score`, `min_score`, `met`), `strengths[]`, `weaknesses[]` and
`mandatory_assessment`. Candidates are sorted by `rank`.

| Status | Code |
| --- | --- |
| 403 | not HR |
| 404 | `application_not_found` |
| 409 | `not_pending_review`, `not_scored` |
| 422 | invalid ids, `mixed_jobs` |
| 429 | `rate_limited` |
| 502 | `ai_invalid_output` |
| 503 | `ai_not_configured`, `ai_unavailable` |

## Storage and Migration

Not applicable. Nothing is stored beyond the audit events and the rate-limit counter.

## Acceptance Criteria and Verification

- Unit tests cover the context (labels, cross-candidate PII), the normalization rules
  and the adapter.
- Integration tests cover each error row, ordering, label mapping, audit events and
  that the provider never receives PII.
- Frontend tests cover the selection rules, the request ids and the modal content.
- Manual check: run one comparison with Gemini.
