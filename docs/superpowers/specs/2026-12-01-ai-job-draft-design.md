# AI Job Draft Design

## Goal and Context

HR creates postings by hand in `JobFormModal`, writing the description, requirements,
benefits and a criteria set whose weights must total 100 and whose mandatory criteria
need a `min_score`. Writing this from scratch is slow and the criteria format is easy
to get wrong. This feature lets HR enter a short brief and receive an AI-generated
draft that pre-fills the form. HR still reviews, edits, saves or publishes through the
existing `POST /api/v1/jobs` flow.

Actor: HR (employee with the `HR` role). Admin and other roles have no access.

## Scope

Included:

- `POST /api/v1/jobs/draft`: generate, validate and normalize a draft; nothing is stored.
- An "AI draft" panel in the create-posting modal that fills the job fields and the
  criteria editor after confirmation when the form already has content.

Excluded: editing an existing posting with AI, interviewer selection, the auto-invite
threshold (kept on the system default), salary figures, audit records, and new
configuration. The feature reuses the screening LLM settings `BASE_URL`, `API_KEY`
and `MODEL`.

## Requirements and Expected Behavior

- HR supplies a title, a level, key skills, an active department, a work mode and
  optional notes.
- The response contains Vietnamese `description`, `requirements` and `benefits`, plus
  3–8 criteria with unique names, integer weights totalling exactly 100,
  `min_score` (0–100) for mandatory criteria only, and the model name.
- The server normalizes AI output it can safely correct: it drops duplicate names,
  rescales weights to 100, defaults a missing mandatory floor to 50, removes floors
  from optional criteria and truncates text to the posting limits. Output that remains
  invalid is rejected.
- The frontend fills title, department and work mode from the brief and the text and
  criteria from the draft. It keeps headcount, deadline, location and the selected
  interviewers, and asks before overwriting entered content.
- The LLM call for this interactive request times out after at most 60 seconds.

## Design and Alternatives

Router → `JobDraftService` → `OpenAICompatibleScreeningLLM.draft_job`. The
service owns rate limiting, the department lookup, normalization (a pure function)
and error mapping. The adapter reuses the bounded JSON transport and the
prompt-injection-safe envelope.

Alternatives considered: a separate LLM configuration (rejected for now, since one
provider is configured), and persisting drafts (rejected, because the existing create
flow already stores drafts).

## API Contract and Errors

`POST /api/v1/jobs/draft` (HR only, `Cache-Control: no-store`)

Request `JobDraftIn`: `title` (1–200), `level` (1–50), `key_skills` (1–500),
`department_id`, `work_mode` (1–50), `notes` (≤1000, optional). Unknown fields
are rejected.

Response `JobDraftOut`: `description`, `requirements`, `benefits`, `criteria[]`
(`name`, `description`, `is_mandatory`, `weight`, `min_score`), `model`.

| Status | Code | Meaning |
| --- | --- | --- |
| 401/403 | — | Not signed in or not HR |
| 422 | validation | Invalid brief, or unknown/inactive department (`department_id`) |
| 429 | `rate_limited` | More than 20 drafts per HR per hour |
| 502 | `ai_invalid_output` | Provider output could not be normalized into a valid draft |
| 503 | `ai_not_configured` | LLM settings missing |
| 503 | `ai_unavailable` | Provider timeout, network error or rejection |

## Storage and Migration

Not applicable. Nothing new is persisted; only the existing `auth_rate_limits`
counter is used.

## Acceptance Criteria and Verification

- Unit: normalization rules, and the adapter's request/response handling through
  `httpx.MockTransport`.
- Integration (`TEST_DATABASE_URL`): HR success with an injected fake LLM, plus
  each error row in the table above.
- Frontend (Vitest): panel request and errors; modal fill and overwrite confirmation;
  publish sends the filled payload.
- Manual: with a real provider, generate and publish a posting from `/app/hr/jobs`.
