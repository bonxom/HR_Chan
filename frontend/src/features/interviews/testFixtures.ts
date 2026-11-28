import type { InterviewJson } from "./types";

export function interviewJson(overrides: Partial<InterviewJson> = {}): InterviewJson {
  return {
    id: 1,
    application_id: 11,
    job_id: 3,
    job_title: "Kỹ sư Backend",
    candidate_name: "Trần Thị B",
    candidate_email: "b@example.test",
    interviewer_id: "00000000-0000-0000-0000-000000000001",
    interviewer_name: "Dev HR",
    start_at: "2026-12-03T02:00:00+00:00",
    end_at: "2026-12-03T03:00:00+00:00",
    status: "SCHEDULED",
    meet_link: "https://meet.google.com/abc-defg-hij",
    reschedule_note: null,
    decline_reason: null,
    needs_manual_calendar_fix: false,
    auto_scheduled: false,
    ...overrides,
  };
}
