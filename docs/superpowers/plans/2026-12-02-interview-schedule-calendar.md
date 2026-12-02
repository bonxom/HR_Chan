# Interview Schedule Calendar Implementation Plan

## Goal and References

Implement the [interview schedule calendar design](../specs/2026-12-02-interview-schedule-calendar-design.md),
following the [testing conventions](../../engineering/conventions/testing.md).

## Constraints and Dependencies

- Builds on `feat/reschedule-assistant-agent`, which provides `InterviewScheduler.free_slots`.
- No migration.
- The invite and reschedule endpoints stay unchanged.

## Task 1: Schedule endpoints

- [ ] Write `tests/integration/test_interview_schedule_api.py` and add the routes to
  the route list in `test_api.py`.
- [ ] Implement `interviews/schedule_service.py`, the schemas and the two routes.

## Task 2: SchedulePicker

- [ ] Add picker tests through the reschedule flow in `InterviewCalendar.test.tsx`,
  and API tests in `interviews/api.test.ts`.
- [ ] Implement the types, the API and `SchedulePicker.tsx`. Use it in `RescheduleModal`.

## Task 3: Invite flow

- [ ] Rewrite the invite tests in `ApplicationReviewModal.test.tsx` around the calendar.
- [ ] Use `SchedulePicker` in `InvitePanel`.

## Final Verification and Handoff

- Backend: full `pytest`, plus `ruff`.
- Frontend: `vitest`, `tsc`, `vite build`.
- Manual check in the app.
- Update `docs/TIEN_DO_DU_AN.md`.
