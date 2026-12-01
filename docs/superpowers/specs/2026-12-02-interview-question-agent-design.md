# Interview Question Agent Design

## Goal and Context

Interviewers read the CV and the AI criterion comments in the interview profile modal
and write their own questions. This feature generates a personalized question set for
each interview. Its inputs are the parsed CV (`cv_submissions.parsed_data`), the job
description and requirements, and the criteria the AI scored low or could not support
with evidence (`applications.ai_result`). The interviewer can keep private notes and
regenerate the set.

Actors: the assigned interviewer generates, regenerates and writes notes. HR can view
them only. Admin and other interviewers have no access.

## Scope

Included:

- Table `interview_preps` (migration `0010`), one row per interview.
- `GET`, `POST /generate` and `PUT /notes` under `/api/v1/interviews/{id}/prep`.
- A panel in the interview profile modal.

Excluded: question history, audit events for generation, editing individual questions.

## Requirements and Expected Behavior

- Three groups, each with 1–5 questions: `project_experience`, `skill_gaps` and
  `scenarios`. Every question has a `look_for` hint and an optional related criterion.
- Focus criteria are those with a score below 60, no evidence quote, or an unmet
  mandatory floor.
- **PII:** the provider never receives the candidate's name, email or phone. Free text
  is scrubbed of emails, phone numbers (9–15 digits), URLs and the candidate's name
  (diacritic-insensitive). Company and school names are kept so questions stay
  concrete. Name scrubbing matches the full name and runs of two or more name parts,
  plus the given name only when capitalized. Single parts are not scrubbed everywhere,
  because Vietnamese name syllables are also common words.
- Without a parsed CV the agent still works from the JD and the criteria, and flags
  `cv_profile_available=false`.
- Regenerating replaces the questions and keeps the notes. It is allowed only while the
  interview has no result and is not cancelled. The UI asks before replacing.
- Notes use optimistic concurrency: `version` 0 means no row yet, and a stale version
  returns 409.
- The LLM call times out after at most 60 seconds. Generation is limited to 10 per
  account per hour.

## Design and Alternatives

Router → `InterviewPrepService` → `OpenAICompatibleScreeningLLM.interview_questions`.
Context building, scrubbing and normalization are pure functions in `prep_service.py`.
Access reuses `InterviewService._visible_row`. The service rolls back its read
transaction before calling the provider, so no transaction stays open during the call.

Considered and rejected: storing every generated version (a larger UI for little
value), and anonymizing company names (makes the questions vague).

## API Contract and Errors

| Method & path | Who | Result |
| --- | --- | --- |
| `GET /interviews/{id}/prep` | HR or the assigned interviewer | `PrepOut` with `questions`, `notes`, `model`, `generated_at`, `version`, `can_edit` |
| `POST /interviews/{id}/prep/generate` | Assigned interviewer | `PrepOut` |
| `PUT /interviews/{id}/prep/notes` (`notes`, `version`) | Assigned interviewer | `PrepOut` |

Errors: 403 `forbidden`, 404 `interview_not_found`, 409 `interview_closed` /
`version_conflict`, 429 `rate_limited`, 502 `ai_invalid_output`, 503
`ai_not_configured` / `ai_unavailable`.

## Storage and Migration

`interview_preps` columns:

- `interview_id` (PK, FK to `interviews`)
- `questions` (jsonb object or NULL)
- `notes` (text, at most 5000 characters)
- `model`
- `generated_at`
- `generated_by` (FK to `accounts`)
- `updated_at`
- `version`

The migration only adds a table and needs no data backfill. Downgrade drops the table.

## Acceptance Criteria and Verification

- Unit tests cover scrubbing, focus selection, missing profile, normalization and the
  adapter.
- Integration tests cover each permission and error row above, keeping notes on
  regenerate, the provider never receiving PII, and migration up/down.
- Frontend tests cover the panel states, the regenerate confirmation and the 409 on
  notes.
- Manual check: an interviewer generates questions with Gemini.
