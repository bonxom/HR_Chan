"""Serialization helpers for probation tasks and probation rows."""

from app.core.clock import company_today
from app.modules.probation.task_policy import conclusion_state

CRITERIA_HEADING = "Tiêu chí nghiệm thu:"


def compose_description(description: str | None, criteria: list[str]) -> str | None:
    """Stored task description: the text, then the acceptance criteria as a list."""
    parts = []
    text = (description or "").strip()
    if text:
        parts.append(text)
    if criteria:
        parts.append("\n".join([CRITERIA_HEADING, *(f"- {item}" for item in criteria)]))
    return "\n\n".join(parts) or None


def attachment_out(attachments):
    return [
        {
            "index": index,
            "file_name": item["file_name"],
            "size_bytes": item["size_bytes"],
            "mime_type": item["mime_type"],
        }
        for index, item in enumerate(attachments or [])
    ]


def submission_out(task, submission):
    if submission is None:
        return None
    return {
        "content_link": submission.content_link,
        "file_name": submission.file_name,
        "size_bytes": submission.size_bytes,
        "mime_type": submission.mime_type,
        "note": submission.note,
        "submitted_at": submission.submitted_at,
        "late": submission.submitted_at > task.due_at,
        "revision": submission.revision,
        "result": submission.result.value if submission.result is not None else None,
        "review_comment": submission.review_comment,
        "reviewed_at": submission.reviewed_at,
    }


def task_out(task, submission):
    return {
        "id": task.id,
        "title": task.title,
        "description": task.description,
        "due_at": task.due_at,
        "starts_on": task.starts_on,
        "created_at": task.created_at,
        "version": task.version,
        "attachments": attachment_out(task.attachments),
        "submission": submission_out(task, submission),
    }


def summary(rows, now):
    """UC4.06: counts over live tasks; a task past due without submission is overdue."""
    result = {
        "total": 0,
        "passed": 0,
        "failed": 0,
        "pending_review": 0,
        "not_submitted": 0,
        "overdue": 0,
        "late": 0,
    }
    for task, submission in rows:
        result["total"] += 1
        if submission is None:
            result["not_submitted"] += 1
            if task.due_at < now:
                result["overdue"] += 1
            continue
        if submission.submitted_at > task.due_at:
            result["late"] += 1
        if submission.result is None:
            result["pending_review"] += 1
        elif submission.result.value == "PASS":
            result["passed"] += 1
        else:
            result["failed"] += 1
    return result


def probation_out(row, task_rows, now, holidays=frozenset()):
    probation = row.Probation
    counts = summary(task_rows, now)
    return {
        "id": probation.id,
        "trainee_id": probation.trainee_id,
        "trainee_name": row.trainee_name,
        "trainee_email": row.trainee_email,
        "job_title": row.job_title,
        "department_name": row.department_name,
        "start_date": probation.start_date,
        "end_date": probation.end_date,
        "status": probation.status.value,
        "concluded_at": probation.concluded_at,
        "conclusion_note": probation.conclusion_note,
        "version": row.version,
        "summary": counts,
        "conclusion": conclusion_state(probation, counts, company_today(now), holidays),
    }
