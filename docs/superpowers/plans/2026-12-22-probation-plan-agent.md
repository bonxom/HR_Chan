# Probation Plan Agent Implementation Plan

Spec: [probation plan agent design](../specs/2026-12-18-probation-plan-agent-design.md).
Branch `feat/probation-plan-agent` (PR #26), on top of `feat/system-settings` (#25).

Each step is test first: write the failing test, make it pass, run ruff or tsc.

## Backend

1. **Start day.** Migration `0020` (`starts_on`, default and backfill) and the model
   column. `TaskIn`/`TaskUpdateIn` accept `starts_on`; `_validate` checks it;
   `task_out` returns it. Tests: migration backfill and downgrade, create and edit
   rules, existing task tests unchanged.
2. **Document text.** `candidates.documents.extract_text` (PDF/DOCX without the CV size
   limit) and `probation.files.check_upload` (size, type, scan, no storage), reused by
   `store_upload`.
3. **Draft.** Rewrite `plan_service.py`: first schedulable day, deadline check, text
   budget, scrubbing, LLM call, `schedule` (clamp to working days and the deadline),
   `normalize_plan` with `reference_indexes`. Remove the recruitment-data code from
   `plan_service.py` and `repository.py`. New `LlmPlan` and `PlanDraftOut`. Prompt
   `probation-plan-v2`. Router: multipart `plan_file`, `reference_files`, `deadline`.
   Tests: unit tests for the pure functions; integration tests for permissions, every
   error, file refusals, the text reaching the provider without the trainee's name.
4. **Batch.** Multipart `payload` + `reference_files`. Pre-check ownership and every
   task, scan each linked file once, store one copy per linking task, create tasks in
   one transaction, discard stored copies on failure. Email lists start day and due.
   Tests: attachments only on linked tasks, separate copies, all-or-nothing with
   cleanup, bad index, trainee download.

## Frontend

5. **Types and API.** `startsOn` on tasks; multipart `draftPlan` and `assignPlan`.
6. **Manager.** `PlanDraftDialog`: upload form (plan, up to three references,
   deadline), draft list sorted by start day with start, due and reference checkboxes,
   truncation notice. Task form gets "Ngày bắt đầu". Tests.
7. **Trainee calendar.** `ProbationCalendar`: month grid, red dots, day list with
   deadlines, green and red results, task detail with attachments and review. Tests.

## Finish

8. Architecture overview, full backend and frontend suites, manual run with the dev
   LLM, commit and update PR #26.
