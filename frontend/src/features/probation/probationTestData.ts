// Dữ liệu mẫu đúng dạng JSON backend trả về (test_probation_tasks.py), dùng chung cho test thử việc.
import type { ProbationDetailJson, SubmissionJson, TaskJson } from "./types";

export function taskJson(overrides: Partial<TaskJson> = {}): TaskJson {
  return {
    id: 31,
    title: "Đọc tài liệu kiến trúc",
    description: "Tóm tắt kiến trúc hệ thống.",
    due_at: "2026-12-20T10:00:00Z",
    starts_on: "2026-12-14",
    created_at: "2026-12-14T02:00:00Z",
    version: 1,
    attachments: [],
    submission: null,
    ...overrides,
  };
}

export function submissionJson(overrides: Partial<SubmissionJson> = {}): SubmissionJson {
  return {
    content_link: "https://git.example.com/pr/1",
    file_name: null,
    size_bytes: null,
    mime_type: null,
    note: null,
    submitted_at: "2026-12-15T03:00:00Z",
    late: false,
    revision: 1,
    result: null,
    review_comment: null,
    reviewed_at: null,
    ...overrides,
  };
}

export function probationJson(overrides: Partial<ProbationDetailJson> = {}): ProbationDetailJson {
  return {
    id: 7,
    trainee_id: "22222222-2222-4222-8222-222222222222",
    trainee_name: "Lê Thử Việc",
    trainee_email: "trainee@sis.hust.edu.vn",
    job_title: "Lập trình viên Backend",
    department_name: "Phòng Kỹ thuật",
    start_date: "2026-12-01",
    end_date: "2027-01-29",
    status: "ONGOING",
    concluded_at: null,
    conclusion_note: null,
    version: 4,
    summary: { total: 1, passed: 0, failed: 0, pending_review: 0, not_submitted: 1, overdue: 0, late: 0 },
    conclusion: {
      opens_on: "2027-01-23",
      can_conclude: false,
      blocked_reason: "Chỉ kết luận được từ ngày 23/01/2027.",
    },
    tasks: [taskJson()],
    ...overrides,
  };
}
