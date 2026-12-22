# Probation Plan Agent Design

Revised 2026-12-22: the agent now plans from documents the manager uploads, and the
trainee works from a calendar. The first version (job description, recruitment
results and fixed phases) is replaced.

## Goal and Context

Department managers assign probation tasks one at a time in `/app/manager`. This
feature lets the manager hand the agent a plan document, reference documents and a
completion deadline; the agent schedules tasks day by day, the manager edits and
approves, and the trainee follows the tasks on a calendar.

1. The manager uploads one plan file, up to three reference files and the date by
   which everything must be done.
2. The agent reads the files and proposes tasks, each with a start day, a due day and
   acceptance criteria, inside the time limit. It links every task to the reference
   files that the task relies on.
3. The manager edits the draft, removes tasks and assigns the rest in one action. The
   linked reference files become attachments of those tasks, so the trainee can read
   them.
4. The trainee's screen shows a calendar. Days with scheduled tasks carry a red dot.
   Choosing a day lists that day's tasks with each task's own deadline. Finished
   tasks can be reopened to see the submission and the review: green when passed,
   red when failed.

Actors: the department manager who owns an ongoing probation, and its trainee. HR,
Admin and other managers have no access to the draft or the files.

## Scope

Included:

- `POST /manager/probations/{id}/plan-draft` (multipart): read the files, ask the LLM.
- `POST /manager/probations/{id}/tasks/batch`: create the approved tasks together.
- A start day on every probation task (`starts_on`, migration `0020`), also in the
  single-task create and edit forms.
- Calendar on the trainee screen.
- AI usage operation `probation_plan` (migration `0019`) and the
  `PROBATION_PLAN_ASSIGNED` email.

Excluded:

- Storing the plan file, or storing anything for a draft. Files are read in memory
  while drafting; a reload loses an unassigned draft. Reference files are stored only
  when a task that links them is assigned.
- Showing the plan file to the trainee.
- Job description and recruitment results as AI input.
- Numeric scores: reviews stay Pass/Fail with a comment.
- A calendar on the manager screen.

## Requirements and Expected Behavior

**Step 1, input.**

- Plan file: required, exactly one. Reference files: optional, at most three.
- Formats: PDF or DOCX, detected from the content, each at most 10 MB, scanned with
  the probation file scanner. Unreadable, infected or text-less files are refused with
  422 `invalid_file` naming the file.
- Text budget sent to the LLM: 30,000 characters from the plan and 30,000 in total
  from the references. Longer text is cut and the response flags `truncated=true`.
- The trainee's name and email are scrubbed from the text with `scrub_tree`.
- Deadline: a date, required, from the first schedulable day to the probation
  `end_date`; the form defaults to `end_date`. Otherwise 422 `invalid_deadline`.
- The first schedulable day is today (UTC+7) when it is a working day before 17:00,
  otherwise the next working day. If it is after `end_date`, 409
  `probation_no_time_left`.

**Step 2, draft.** The LLM returns 1–30 tasks. Every task has a title, a description,
1–5 acceptance criteria, a start day, a due day and the numbers of the reference files
it relies on (possibly none). The server:

- trims lengths (title 200, description 1500, each criterion 300);
- clamps both days into [first schedulable day, deadline], moves a start day that is
  not a working day forward and a due day that is not a working day back, and sets the
  due day to the start day when it ends up earlier;
- sets the due time to 17:00 UTC+7 on the due day;
- drops reference numbers that do not exist and duplicates;
- sorts tasks by start day, then due day.

Output that cannot be parsed, or has no task, returns 502 `ai_invalid_output`.

**Step 3, approve and assign.** The manager can edit every field, drop tasks and
regenerate (the UI asks before replacing an edited draft and locks the draft while a
new one is generated). Each task shows its linked reference files as checkboxes the
manager can change. Assigning sends the selected tasks (1–30) and the reference files
the browser still holds to the batch endpoint as multipart:

- Every task passes the single-task rules: title 1–200; start day not before today
  (UTC+7); due time in the future, not before the start day and not after the end of
  the probation; at most 5 criteria of 300 characters. One invalid task rejects the
  whole batch with 422 `invalid_task` and the task's position.
- Each linked reference file is checked and scanned like any task attachment, then
  stored once per task that links it, so removing it from one task never affects
  another. A task keeps the limit of 5 attachments. A reference number without a file,
  or a file over 10 MB or infected, rejects the whole batch; files already stored are
  removed.
- The stored description is the edited description, then a `Tiêu chí nghiệm thu:`
  list, within the 5000-character limit.
- All tasks are created in one transaction with one `probation.task_created` audit
  event each. The trainee receives one `PROBATION_PLAN_ASSIGNED` email listing every
  task with its start day and due time.

Generation is limited to 10 per account per hour. The LLM call times out after at
most 90 seconds. The read transaction is closed before the provider call.

**Start day on tasks.** `starts_on` is on every task. The single-task form shows it
with today as the default; an API call that omits it gets today on create and keeps
the current value on edit. A new or changed start day must not be before today, and
never after the due day. Existing tasks get the day they
were created (UTC+7), or their due day if that is earlier.

**Trainee calendar.**

- Month grid, Monday first, opening on the current month with today selected; the
  trainee can move between the months of the probation.
- A red dot marks every weekday (Monday–Friday) that falls inside some task's start
  day to due day, and every task's due day. Holidays are not known to the browser,
  so a holiday inside a task also carries a dot.
- Choosing a day lists the tasks active on it, ordered by due time, each with its
  deadline and status. Status colors: green for Passed, red for Failed, neutral for
  not submitted, waiting for review or overdue.
- Opening a task shows its description, attachments (including linked reference
  files, downloadable as today), the submission (link or file)
  and, once reviewed, the result and the reviewer's comment. Submitting and
  resubmitting follow the existing rules.
- The full task list stays below the calendar.

## Design and Alternatives

Router (`task_router.py`) → `ProbationPlanService` (`plan_service.py`) →
`OpenAICompatibleScreeningLLM.probation_plan`. Text extraction reuses the CV
extractor in `candidates/documents.py` with the probation file limits; scanning reuses
the probation scanner, and storing reference files reuses the task attachment store.
The browser keeps the reference files between drafting and assigning, so the server
holds no draft state and never has unassigned files to clean up. Scheduling (clamping to working days) is a pure function in
`plan_service.py`. The batch endpoint reuses `ProbationTaskService` validation.

Considered and rejected:

- Letting the LLM set due times: it ignores working days and the deadline.
- Storing reference files when drafting and pointing the batch at them: needs a
  table, expiry and a cleanup job for drafts that are never assigned.
- One stored copy shared by every task: removing the attachment from one task would
  delete the file for the others.
- Showing only due days on the calendar: a task that runs several days would look
  empty until its deadline.

## API Contract and Errors

| Method & path | Who | Result |
| --- | --- | --- |
| `POST /manager/probations/{id}/plan-draft` (multipart: `plan_file`, `reference_files[]`, `deadline`) | Owning manager | `PlanDraftOut`: `tasks[]` (`title`, `description`, `acceptance_criteria[]`, `starts_on`, `due_at`), `deadline`, `files[]` (name, characters read), `truncated`, `model`, `generated_at`; each task also has `reference_indexes[]` (0-based positions in `reference_files[]`) |
| `POST /manager/probations/{id}/tasks/batch` (multipart: `payload` JSON with `tasks[]`: `title`, `description`, `acceptance_criteria[]`, `starts_on`, `due_at`, `reference_indexes[]`; and `reference_files[]` in the same order as when drafting) | Owning manager | 201, `items[]` of created tasks with their attachments |
| Task create, edit and read | As today | Add `starts_on` |

Errors: 404 `probation_not_found` (also another manager's probation), 409
`probation_concluded` / `probation_no_time_left`, 413 for a file over 10 MB, 422
`invalid_file` / `invalid_deadline` / `invalid_task`, 429 `rate_limited`, 502
`ai_invalid_output`, 503 `ai_not_configured` / `ai_unavailable` / scanner unavailable.

## Storage and Migration

- `0019` widens the `ai_usage_calls` operation check with `probation_plan`; downgrade
  deletes those usage rows.
- `0020` adds `probation_tasks.starts_on DATE NOT NULL` with a default of today in
  UTC+7, backfilled from `created_at` in UTC+7 capped at the due day; downgrade drops
  the column. The start-before-due rule lives in the service, because rows written
  outside it (tests, data fixes) may carry a due time already past.

## Acceptance Criteria and Verification

- Unit tests: first schedulable day, clamping to working days and the deadline, text
  budget and truncation, normalization, description composition.
- Integration tests: permissions and every error row, file type, size and scan
  refusals, the provider receiving the file text but not the trainee's name, batch
  all-or-nothing (including stored files removed on failure), reference files
  attached to the linked tasks only and one copy per task, the trainee downloading
  them, start-day rules on single and batch tasks, one email per batch,
  migration backfill.
- Frontend tests: upload form and deadline, draft edit and regenerate, changing a
  task's reference files, assign with the files; trainee
  calendar dots, day selection, deadline shown per task, green and red results,
  reopening a reviewed task.
- Manual check: a manager uploads a plan and assigns it with the configured LLM; the
  trainee sees the tasks on the calendar and opens a linked reference file.
