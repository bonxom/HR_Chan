# Reschedule Assistant Agent Design

## Goal and Context

When a candidate asks to reschedule through `/r/{token}`, they leave a free-text
`reschedule_note`, such as "bận sáng T3, rảnh chiều T4-T5". Today HR reads the note,
opens the reschedule modal, picks a date range and scans the free slots by hand.

This agent works in three steps:

1. It extracts available and unavailable windows from the note.
2. It ranks the interviewer's real free slots against those windows and returns the
   top 3.
3. It drafts a short message to the candidate. HR edits the message and confirms in
   one click. The message is included in the reschedule email.

Actor: HR only. The interviewer's free time comes from `InterviewScheduler`, which
covers working hours, holidays, the earliest allowed day, other interviews and
Google free/busy.

## Scope

Included:

- `POST /api/v1/interviews/{id}/reschedule-suggestions`.
- An optional `message` on `POST /interviews/{id}/reschedule`.
- An optional `{hr_message}` in the `INTERVIEW_RESCHEDULED` email (migration `0011`).
- A "Cần xử lý đổi lịch" view (`view=reschedule`) and an assist modal.

Excluded: storing extraction results (suggestions are computed on demand, so they
always use the current calendar), changing the candidate's response flow, and
automatic confirmation without HR.

## Requirements and Expected Behavior

- Suggestions are available only for interviews in `RESCHEDULE_REQUESTED` that have a
  note and are still manageable. Otherwise the endpoint returns 409
  `not_reschedule_requested`.
- The note is scrubbed of the candidate's name, email and phone before it is sent.
  The model receives today's date and weekday (company time), the working hours and
  the earliest allowed day.
- Windows outside `[today, today+21 days]`, with invalid times or with start ≥ end
  are dropped. A window without times means the whole day.
- Slots that overlap an unavailable window are removed. Slots fully inside an
  available window rank first (`preferred`), then by time. If the candidate gave
  available windows and no slot fits them, the earliest slot is returned as
  `fallback`. If the candidate gave no available window, slots are `neutral`. At
  most 3 slots are returned, each with a Vietnamese reason written by code.
- The draft message has 1–3 sentences and no concrete time. HR can edit it, up to 500
  characters. Confirming uses the existing reschedule endpoint, which keeps its
  version and slot-conflict checks. An empty message leaves the email unchanged.
- The template update applies only to the unedited default template.

## Design and Alternatives

- Router → `RescheduleAssistService` → `OpenAICompatibleScreeningLLM.extract_reschedule`.
- `normalize_windows` and `rank_slots` are pure functions, and ranking is done in
  code rather than by the model.
- `InterviewScheduler.free_slots` generalizes `suggest`, which keeps its limit of 5.

Considered and rejected:

- Extracting in the worker and storing the result. Rejected because the slots would go
  stale and it needs a migration plus a worker job.
- Letting the model pick slots. Rejected because the model cannot see the calendar.

## API Contract and Errors

`POST /interviews/{id}/reschedule-suggestions` (HR) returns `summary`, `message`,
`model`, `windows[]` (`date`, `start`, `end`, `kind`) and `slots[]` (`start_at`,
`end_at`, `match`, `reason`).

| Status | Code |
| --- | --- |
| 403 | not HR |
| 404 | `interview_not_found` |
| 409 | `not_reschedule_requested` |
| 429 | `rate_limited` |
| 502 | `ai_invalid_output` |
| 503 | `ai_not_configured`, `ai_unavailable`, `calendar_unavailable` |

`RescheduleIn` gains `message` (optional, at most 500 characters).

## Storage and Migration

Migration `0011` changes the `INTERVIEW_RESCHEDULED` body to include `{hr_message}`
and adds it to `required_vars`. It changes the row only when the body still equals
the old default. Downgrade restores the old default under the same condition. No
table changes.

## Acceptance Criteria and Verification

- Unit tests cover window normalization, ranking, PII scrubbing and the adapter.
- Integration tests cover the suggestion endpoint (ranking against the real
  scheduler, every error row and no PII sent), the `reschedule` view, the email with
  and without a message, and migration up/down.
- Frontend tests cover the tab, the panel content, one-click confirmation with the
  edited message, choosing another slot and the error states.
- Manual check: run one request with Gemini and confirm the email in Mailpit.
