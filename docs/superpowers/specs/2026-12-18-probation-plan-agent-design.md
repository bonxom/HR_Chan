# Probation Plan Agent Design

## Goal and Context

Department managers assign probation tasks one at a time in `/app/manager`. This
feature drafts a whole onboarding plan for a trainee so the manager only edits and
approves it. The flow has three steps:

1. The system gathers the job description, the probation duration and the points to
   develop that the recruitment round found.
2. The agent proposes probation tasks per phase (weeks 1–2, month 1, month 2), each
   with clear acceptance criteria.
3. The manager sees the draft on the probation screen, edits it, approves it and
   assigns the selected tasks to the trainee in one action.

Actors: the department manager who owns an ongoing probation. HR, Admin, other
managers and the trainee have no access to the draft.

## Scope

Included:

- `POST /manager/probations/{id}/plan-draft`: build the context and ask the LLM.
- `POST /manager/probations/{id}/tasks/batch`: create the approved tasks together.
- AI usage operation `probation_plan` (migration `0019`).
- Email template `PROBATION_PLAN_ASSIGNED`: one email for the whole batch.
- Draft panel on the manager probation screen.

Excluded: storing drafts (a reload loses an unassigned draft, like the job draft
agent), attachments in the batch (added per task afterwards), a separate acceptance
criteria column (criteria are written into the task description).

## Requirements and Expected Behavior

**Step 1, context.** For the probation's application:

- Job: title, description, requirements and department name.
- Duration: start date, end date, number of days and the phase windows below.
- Points to develop:
  - AI screening criteria that scored below 60, had no evidence quote or missed a
    mandatory floor (same rule as the interview question agent).
  - Interview criteria rated 3 or lower on the 1–5 scale, with the interviewer
    comment of each non-no-show result.
- Strong areas: screening and interview criteria that no round found weak, so tasks
  can build on them.

The provider never receives the trainee's name, email or phone. Free text (comments,
explanations, job text) is scrubbed with the shared `scrub_tree`. With no screening
result and no interview evaluation the agent still works from the job and the
duration, and the response flags `focus_available=false`.

**Phase windows** are computed by the server from `start_date` and `end_date`
(inclusive days counted from 1):

| Key | Label | Days |
| --- | --- | --- |
| `week_1_2` | Tuần 1–2 | 1–14 |
| `month_1` | Tháng 1 | 15–30 |
| `month_2` | Tháng 2 | 31 to the end of the probation |

Windows are clipped to `end_date`. A window that starts after `end_date` is dropped,
and so is a window that ended before today. When no window remains the request is
refused with 409 `probation_no_time_left`.

**Step 2, draft.** The LLM returns 1–5 tasks for each requested phase. Every task has
a title, a description, 1–5 acceptance criteria and an optional `focus_area` naming
the point it develops. The server trims lengths (title 200, description 1500, each
criterion 300) and drops phases it did not ask for. Due dates are not chosen by the
LLM: each task's suggested due time is 17:00 (UTC+7) on the last working day of its
window, or the next working day when that is already past, never after `end_date`.

**Step 3, approve and assign.** The manager can edit every field, drop tasks and
regenerate (the UI asks before replacing an edited draft). Assigning sends the
selected tasks (1–20) to the batch endpoint:

- Every task passes the same rules as a single task (title 1–200, due time in the
  future and not after the end of the probation). One invalid task rejects the whole
  batch with 422 `invalid_task` and the index of the task.
- The stored description is the edited description, then an
  `Tiêu chí nghiệm thu:` list. The composed text must fit the 5000-character limit.
- All tasks are created in one transaction. Each gets the usual
  `probation.task_created` audit event. The trainee receives one
  `PROBATION_PLAN_ASSIGNED` email listing the tasks instead of one email per task.

Generation is limited to 10 per account per hour. The LLM call times out after at
most 60 seconds. The read transaction is closed before the provider call.

## Design and Alternatives

Router (`task_router.py`) → `ProbationPlanService` (`plan_service.py`) →
`OpenAICompatibleScreeningLLM.probation_plan`. Phase windows, context building,
normalization and description composition are pure functions in `plan_service.py`.
The batch endpoint reuses `ProbationTaskService` validation and ownership checks.

Considered and rejected:

- Letting the LLM pick due dates: it invents dates that break the probation rules.
- Storing drafts in a table: more state and a migration for little value; the draft
  is short-lived.
- A new acceptance criteria column: touches every task screen and the trainee view;
  writing the criteria into the description shows them everywhere already.

## API Contract and Errors

| Method & path | Who | Result |
| --- | --- | --- |
| `POST /manager/probations/{id}/plan-draft` | Owning manager | `PlanDraftOut`: `phases[]` (`key`, `label`, `starts_on`, `ends_on`, `tasks[]`), `focus_areas[]`, `focus_available`, `model`, `generated_at` |
| `POST /manager/probations/{id}/tasks/batch` (`tasks[]`: `title`, `description`, `acceptance_criteria[]`, `due_at`) | Owning manager | 201, `items[]` of created tasks |

Errors: 404 `probation_not_found` (also another manager's probation), 409
`probation_concluded` / `probation_no_time_left`, 422 `invalid_task`, 429
`rate_limited`, 502 `ai_invalid_output`, 503 `ai_not_configured` / `ai_unavailable`.

## Storage and Migration

Migration `0019` only widens the `ai_usage_calls` operation check with
`probation_plan`. Downgrade deletes those usage rows and restores the old check. The
email template is seeded at startup like the others.

## Acceptance Criteria and Verification

- Unit tests: phase windows (short, 60-day and long probations, past windows), due
  time suggestion, context building and PII scrubbing, normalization, description
  composition.
- Integration tests: each permission and error row, the provider never receiving
  PII, batch all-or-nothing, one email per batch, audit per task.
- Frontend tests: generate, edit, drop a task, regenerate confirmation, assign.
- Manual check: a manager drafts and assigns a plan with the configured LLM.
