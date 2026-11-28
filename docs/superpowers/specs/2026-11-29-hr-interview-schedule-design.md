# HR interview schedule

## Goal and Context

HR invites candidates from the pipeline and candidates confirm, decline or request
a new slot at `/r/{token}` ([candidate responses](2026-11-25-candidate-responses-design.md)).
The `interviews` table holds those bookings, but no API lets HR read them. The HR
schedule screen (`/app/hr/interviews`) still used `mockStore`, the HR overview
dropped its "upcoming interviews" panel, and HR could not see reschedule requests
or their notes.

The outcome is a read-only HR view of the interview schedule backed by the real
data, with no schema change.

## Scope

Included:

- `GET /api/v1/interviews` for the HR role.
- The HR schedule screen and the HR overview "Phỏng vấn sắp tới" panel on that API.
- Removing the MOCK marker from the HR "Lịch phỏng vấn" navigation item.

Excluded (Group 3; the rescheduling flow still has two source variants, see
[interview response boundary](../../business/implementation-notes.md#interview-response-boundary)):
HR rescheduling, cancelling and recording interview results, and the Interviewer
screens. The schedule screen states that these actions are not supported yet.

## Requirements and Expected Behavior

- Only HR can list interviews; other accounts get 403, anonymous requests 401.
- Each item carries the candidate, posting and interviewer names needed to act
  without opening another screen, plus Meet link, reschedule note, decline reason
  and the manual calendar fix flag.
- Filters: any set of statuses, a start-time window, ascending or descending start
  order, pagination with a total.
- The screen offers tabs: upcoming (scheduled or confirmed from now), reschedule
  requests, cancelled, and all; the reschedule tab shows how many requests wait.
- The overview panel shows the next five active interviews (including reschedule
  requests) and fails independently of the other panels.

## Design and Alternatives

`modules/interviews` gains router → service → repository following the review
API (`modules/applications/review_*`). The repository joins `interviews` with
`applications`, `candidates`, `job_postings` and the interviewer `accounts` row in
one query plus a count. Each request records one `interview.listed` audit event,
like `application.listed`.

Alternative: extend `GET /applications` with interview fields. Rejected because an
application has many interviews over time and the schedule is ordered by start
time, not by application.

## API Contract and Errors

`GET /api/v1/interviews`

| Query | Type | Rule |
| --- | --- | --- |
| `status` | repeated `InterviewStatus` | optional |
| `start_from`, `start_to` | datetime with offset | optional; naive values and `from > to` → 422 |
| `order` | `asc` \| `desc` | default `asc`, by `start_at` then `id` |
| `page`, `page_size` | int | `page ≥ 1`, `1 ≤ page_size ≤ 100`, default 20 |

200 `{items, total, page, page_size}`; item fields: `id, application_id, job_id,
job_title, candidate_name, candidate_email, interviewer_id, interviewer_name,
start_at, end_at, status, meet_link, reschedule_note, decline_reason,
needs_manual_calendar_fix, auto_scheduled`. `Cache-Control: private, no-store`.
401 without a session, 403 without the HR role, 422 for invalid filters.

## Storage and Migration

Not applicable: read-only over existing tables. The audit `action` column is
`String(64)`, so the new `interview.listed` value needs no migration.

## Acceptance Criteria and Verification

- Integration tests (`backend/tests/integration/test_interview_schedule.py`,
  dedicated test database): auth, joined fields, ordering, status/time filters,
  pagination, invalid filters, cache header and audit event.
- Vitest: API client mapping and query string; schedule tabs, reschedule note,
  calendar flag, empty and error states; overview panel data, empty and error states;
  MOCK markers.
- Ruff, full pytest, frontend typecheck, build and tests.
