# Job recommendations for candidates (UC2.03)

## Goal and Context

UC2.03 ([candidate application](../../business/candidate-application.md#uc203-recommend-jobs))
asks the system to compare a freshly uploaded CV with the open postings and show the
best matches before the candidate applies. Until now `modules/recommendations/` was
an empty placeholder and the application form only offered the full job list.

This work is based on `main`. The first version is a deterministic keyword matcher
over the CV text layer: it needs no provider configuration, is reproducible and
explains its scores. It sits behind a `JobMatcher` protocol so an LLM matcher (the
screening provider already on `main`) can replace it without changing the API or UI.

## Scope

Included: `POST /api/v1/recommendations`, the keyword matcher, the recommendation step of the application form, tests and documentation.

Excluded: embeddings/pgvector, LLM scoring, an Admin screen for the threshold, and
offering talent-pool consent from the empty state.

## Requirements and Expected Behavior

- Only the holder of a valid, unexpired, clean submission capability gets results.
- At most five OPEN postings still accepting applications (BR18), each scoring at
  least the threshold, best first; equal scores sort by the nearer deadline.
- Each result shows title, department, location, deadline, score (0–100) and up to
  three short reasons; the candidate can open the posting or choose it to apply.
- No posting reaches the threshold → `no_match`; the CV cannot be read →
  `unavailable`. The form then shows the full job list with a short note.
- An expired capability asks the candidate to upload the CV again.
- With a preselected posting the form keeps the previous flow and does not ask for
  recommendations.

## Design and Alternatives

router → service → repository → matcher. The service reuses the application
capability check (`ApplicationService.verified_submission`), reads the CV from the
encrypted store with `unpack`, and extracts its text with the existing
`extract_cv_text` (`modules/candidates/documents.py`). The text stays in memory and is
never logged.

Matcher: weighted share of a posting's keywords found in the CV. Title and criterion
names weigh 3, requirements 2, description 1. Technical terms without Vietnamese
marks (Python, SQL, C#) count as single keywords; Vietnamese text counts as
two-syllable phrases after stripping marks, excluding function words and phrases
common to every posting ("kinh nghiệm", "thành thạo").

Alternatives: embeddings with pgvector need a model, a vector column population job
and a migration; LLM scoring needs a configured provider and costs one call per
request. Both can implement `JobMatcher` later.

## API Contract and Errors

`POST /api/v1/recommendations`, public, body `{submission_id, submission_token}`
(`extra="forbid"`).

200 `{status: "ok" | "no_match" | "unavailable", threshold, items}`; item
`{job_id, title, department, location, deadline, score, reasons}`;
`Cache-Control: no-store`. 403 `invalid_submission`; 422 invalid body; 429
`rate_limited` (30 requests per hour per IP).

Threshold: `system_settings.recommendation_threshold`, default 40 when absent.

## Storage and Migration

Not applicable: read-only. The threshold falls back to a default instead of a seed
migration, so the branch's migration chain is unchanged.

## Acceptance Criteria and Verification

- Unit: matcher normalization, ranking, reasons, noise words.
- Integration (dedicated test database): ranking and filtering of DRAFT, CLOSED and
  expired postings, top five, threshold setting, `no_match`, `unavailable`, invalid
  and expired capability, extra fields, rate limit, OpenAPI path inventory.
- Vitest: API mapping; form shows recommendations, applies to the chosen one, falls
  back on `no_match`/`unavailable`, re-upload on 403, no call with a preselected job.
- Ruff, full pytest, frontend typecheck, build and tests.
