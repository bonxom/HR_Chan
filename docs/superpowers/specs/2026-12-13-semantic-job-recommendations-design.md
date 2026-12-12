# Semantic Job Recommendations (UC2.03) Design

## Goal and Context

UC2.03 used to be a step inside the apply form (`ApplyModal`). It matched keywords from a
CV that had already been uploaded against the open postings, which caused three problems:

- It could not handle synonyms or match English text against Vietnamese text.
- Long postings were scored lower than short ones.
- It never used `job_postings.embedding`, even though that column already had an HNSW
  index for OPEN postings.

The new design keeps suggestions in the CV upload form but runs a semantic pipeline. On
the job board the candidate presses "Tải CV lên", fills in contact details, uploads a CV,
optionally describes the job they want, and presses **"Việc làm phù hợp"**. The upload
creates the submission as before; the form then lists suggested postings with a fit
level, reasons and missing requirements. Choosing one and pressing "Gửi mã xác thực"
continues the formal application (UC2.05). With a preselected job (from a job detail
page) the form keeps "Tải CV lên" and skips suggestions.

Actor: an anonymous candidate. No account is needed.

## Flow

1. **Intake and validation.** `POST /api/v1/candidates/submissions` (unchanged) checks
   size up to 5 MB, PDF/DOCX from content, a readable text layer, ClamAV and Turnstile,
   then stores the CV encrypted. It returns the submission capability.
2. **Request.** `POST /api/v1/public/job-matches` takes JSON
   `{submission_id, submission_token, needs?}` (`needs` at most 1000 characters). A
   per-IP limit of 20 per hour is committed first; an invalid or expired capability is
   403 `invalid_submission`. The CV is read from the encrypted store and its text
   extracted in memory only, then merged with `needs`. Nothing new is stored or logged.
3. **PII removal.** The typed name, email and phone are removed wherever they appear.
   `strip_cv_header` drops header lines that look like a name, plus lines labelled with
   personal data such as date of birth, address or gender, and replaces full dates.
   `scrub_pii` removes other emails, phone numbers and links.
4. **Agent Rewrite.** `rewrite_job_query` (operation `job_query_rewrite`) returns
   `skills`, `roles`, `experience_years`, `seniority`, preferred locations and work
   modes, and a `search_text`.
5. **Search.** The query text is embedded (operation `query_embedding`). The search
   `ORDER BY embedding <=> :q LIMIT 10` runs over OPEN postings whose deadline has not
   passed. Results under `MIN_SIMILARITY` are dropped and at most 5 are kept. Each
   result gets a fit level: `HIGH` (≥ 0.7), `MEDIUM` (≥ 0.5) or `LOW`.
6. **Explain.** One `explain_job_matches` call (operation `job_match_explain`) covers all
   the kept postings. It receives each posting's title, requirements, description and
   criterion names with their mandatory flag, labelled `J1..J5`. Weights, minimum scores
   and job IDs are not sent. It returns up to 3 reasons and up to 3 missing items per
   posting. If this step fails, the suggestions are still returned without explanations.
7. **Response.** `{status, items[]}`:
   - `ok`: the semantic suggestions.
   - `no_match`: nothing reached `MIN_SIMILARITY`.
   - `fallback`: any AI, budget or configuration failure, or no posting has been
     indexed yet.

   `no_match` and `fallback` return the 10 newest open postings without a fit level.
   Similarities and thresholds never appear in the response.

## Indexing

The worker job `embed-open-jobs` runs every `JOB_EMBEDDING_INTERVAL_SECONDS` (default
120). It embeds OPEN postings that have no embedding yet (operation `job_embedding`).

The text it embeds holds the title, department, work mode, location, criterion names,
requirements and description. A vector is written only if the posting's `version` and
current criteria set are unchanged since it was read.

`JobPostingService` sets `embedding = NULL` when a text field changes (title,
department, description, requirements, work mode, location) or a new criteria version
becomes current. The next sweep then re-embeds the posting.

## AI Usage Metering

All four new operations go through the AI usage budget:

- **Migration `0014`** adds the operations and an execution source `PUBLIC`. A `PUBLIC`
  call is an anonymous candidate call and must have no `actor_id`.
- **Shared lifecycle.** The reserve, dispatch and settle/release steps were moved out of
  the chat adapter into `integrations/llm/metered.py`. The chat adapter and the new
  embedding adapter both use it.
- **Embedding adapter.** It uses a static capability (`profile="embedding"`,
  `input_ceiling=EMBEDDING_MAX_INPUT_TOKENS`, `output_cap=1`) and settles on
  `prompt_tokens`. Input is cut to 4000 characters so it stays under the ceiling.

## Configuration

| Variable | Default | Meaning |
|---|---|---|
| `EMBEDDING_MODEL` | empty | Uses `BASE_URL`/`API_KEY`; the model must support `dimensions=1536`. Empty means the page always falls back. |
| `EMBEDDING_MAX_INPUT_TOKENS` | 8192 | Metered input ceiling per embedding request. |
| `EMBEDDING_TIMEOUT_SECONDS` | 10 | Per-request deadline. |
| `JOB_EMBEDDING_INTERVAL_SECONDS` | 120 | Worker sweep interval. |

## Frontend

- **Apply form.** Without a preselected job, `ApplyModal` shows an optional "Mong muốn
  công việc" textarea and the submit button "Việc làm phù hợp".
- **Suggestions.** After the upload, `MatchResults` shows radio cards with the fit label
  (Rất phù hợp / Phù hợp / Có thể phù hợp), "Vì sao phù hợp", "Cần bổ sung" and a
  "Xem chi tiết" link (new tab). "Xem tất cả vị trí đang tuyển" switches to the full list.
- **Fallback.** `no_match` and `fallback` show a short notice with the open postings; a
  request error shows the full list; 403 asks to upload the CV again.
- **Apply.** Choosing a posting and pressing "Gửi mã xác thực" continues the OTP flow.

## Removed

The keyword matcher was removed: `modules/recommendations/` (router, service, matching,
repository, schemas), `POST /api/v1/recommendations` and their tests.

## Testing

All tests use fake LLMs and fake embeddings. No real provider is called.

- **Unit tests.** PII removal and header stripping, query parsing and query text, fit
  levels, `job_text`, explanation envelopes, the embedding adapter (dimensions, invalid
  vectors, 5xx, budget denial, metering lifecycle) and `PUBLIC` context rules.
- **Integration tests.**
  - Semantic ranking with explanations and no leaked scores.
  - The CV is scrubbed and not stored.
  - Only OPEN postings with a valid deadline are returned.
  - `no_match`, and each fallback cause.
  - Explanation failure still returns suggestions.
  - Validation, an infected CV, and the rate limit.
  - Worker indexing.
  - Edits clear vectors.
  - A `PUBLIC` usage row is recorded.
- **Frontend tests.** `ApplyModal`: the request body, labels, reasons, choosing and
  sending the OTP, fallback, show-all, errors, 403, and no suggestions with a
  preselected job.

## Known Limits

- **Thresholds.** The fit thresholds are fixed. Similarity scales differ between
  embedding models, so the thresholds need tuning once a real model is chosen.
- **Gemini.** While capability discovery reports Gemini as not ready (the AI usage
  issue), the Rewrite step is blocked by the budget, so the page falls back to the open
  postings.
