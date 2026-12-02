# Interview Schedule Calendar Design

## Goal and Context

When HR invites a candidate (`InvitePanel`) or reschedules an interview
(`RescheduleModal`), they pick a "from/to" date range, press "Tìm khung giờ" and
get a short list of free slots. HR cannot see which days the interviewer is already
busy, or with what.

This change replaces that picker with a month calendar:

- Days with an interview or a busy block show a red dot.
- Clicking a day shows the interviewer's schedule for that day.
- On a bookable day, HR picks a free slot.

Invitation and rescheduling still go through the existing endpoints, so their
validation, version and slot-conflict checks are unchanged.

Actor: HR only.

## Scope

Included:

- Two read-only endpoints:
  - `GET /api/v1/interviews/schedule/month`
  - `GET /api/v1/interviews/schedule/day`
- A shared `SchedulePicker` component used by both screens.

Excluded:

- Changes to the invite and reschedule endpoints.
- The AI suggestion modal, which keeps its own top-3 list. Its "Chọn giờ khác" button
  now opens the calendar.

The old `/interview-slots` and `/slots` endpoints stay for API compatibility.

## Requirements and Expected Behavior

**Month view.** For an interviewer and a month, every day reports three fields:

- `working`: a weekday that is not a holiday;
- `selectable`: working and on or after the earliest allowed day, using
  `InterviewScheduler.earliest`;
- `events`: the number of the interviewer's active interviews (scheduled, confirmed
  or reschedule requested) plus Google busy blocks starting that day.

A Google busy block with exactly the same start and end as one of the interviewer's
interviews is the interview's own calendar event, so it is not counted twice.

**Day view.**

- Lists the events in time order:
  - interviews as "Phỏng vấn {candidate} – {job}" with their status;
  - busy blocks as "Bận (lịch Google)".
- On a selectable day, also lists every free slot of that day, using
  `InterviewScheduler.free_slots` (up to 40). Non-selectable days have no slots.

**UI.**

- Monday-first month grid with previous/next month navigation.
- Non-working days and days before the earliest day are dimmed. Busy days show a red
  dot with the event count.
- Clicking any day opens its detail.
- Picking a slot sets the selection.
- After `slot_conflict`, the picker reloads the day.

**Errors.**

| Status | Code | Cause |
| --- | --- | --- |
| 403 | — | Caller is not HR |
| 404 | `interviewer_not_found` | Unknown account, or the account has no `INTERVIEWER` role |
| 422 | — | Malformed month or date |
| 503 | `calendar_unavailable` | Google calendar error |

## Design and Alternatives

`InterviewScheduleService` (`interviews/schedule_service.py`) reads interviews from
the database and Google free/busy over one range, then groups them by company-time
date. The free slots come from the existing scheduler.

Considered and rejected:

- Asking the old slot endpoints for one day at a time. Rejected because they return
  at most 5 slots and no busy detail.
- A third-party calendar library. Rejected because none is installed and a small grid
  is enough.

## API Contract and Errors

`GET /interviews/schedule/month?interviewer_id=<uuid>&month=YYYY-MM` returns
`month`, `earliest_date` and `days[]`. Each day has `date`, `working`, `selectable`
and `events`.

`GET /interviews/schedule/day?interviewer_id=<uuid>&date=YYYY-MM-DD` returns `date`,
`working`, `selectable`, `events[]` and `slots[]`.

- Each event has `start_at`, `end_at`, `kind` (`interview` or `busy`), `title` and
  `status`.
- Each slot has `start_at` and `end_at`.

## Storage and Migration

Not applicable.

## Acceptance Criteria and Verification

**Integration tests:**

- month flags and counts, with no double counting of interview events;
- day events, slots excluding busy times, and no slots before the earliest day;
- 403, 404, 422 and 503.

**Frontend tests** for the picker, the invite flow and the reschedule flow:

- red dots and dimmed days;
- day detail;
- selecting a slot sends the original `start_at`;
- reload after a slot conflict.

**Manual check:** open the invite and reschedule screens in the app.
