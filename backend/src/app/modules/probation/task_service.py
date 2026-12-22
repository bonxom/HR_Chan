"""Probation tasks (UC4.01–UC4.04): manager list/detail, create, update, delete, attachments.

Every write locks the probation row first (the conclusion takes the same lock), then the
task row; it runs in one transaction with its email and audit event. Files are written to
storage before the transaction and removed again if it fails; replaced or removed files are
deleted only after the commit.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from urllib.parse import urlsplit

from sqlalchemy import select, text

from app.core import clock
from app.core.exceptions import AppError
from app.core.interview_scheduler import COMPANY_TZ
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.interviews.models import PassFail
from app.modules.notifications.schemas import TemplateCode
from app.modules.notifications.service import NotificationService
from app.modules.probation import files, repository
from app.modules.probation.models import ProbationStatus, ProbationTask, TaskSubmission
from app.modules.settings.models import Holiday

TITLE_MAX = 200
DESCRIPTION_MAX = 5000
DELETE_REASON_MAX = 500
LINK_MAX = 500
NOTE_MAX = 1000
REVIEW_COMMENT_MAX = 2000
RESULT_LABELS = {"PASS": "Đạt", "FAIL": "Không đạt"}
CONCLUSION_WINDOW_WORKING_DAYS = 5  # BR60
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


@dataclass(frozen=True)
class SubmissionForm:
    link: str | None = None
    note: str | None = None
    revision: int | None = None
    data: bytes | None = None
    file_name: str | None = None
    remove_file: bool = False


def not_found():
    return AppError("Không tìm thấy đợt thử việc hoặc task", 404, "not_found")


def display_time(value: datetime) -> str:
    return value.astimezone(COMPANY_TZ).strftime("%d/%m/%Y %H:%M")


def end_of_probation(end_date) -> datetime:
    """Last moment a task may be due: end of ``end_date`` in company time (BR57)."""
    return datetime.combine(end_date, time.max, tzinfo=COMPANY_TZ)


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


def company_today(now: datetime) -> date:
    return now.astimezone(COMPANY_TZ).date()


def is_working_day(day: date, holidays) -> bool:
    return day.weekday() < 5 and day not in holidays


def working_days_before(day: date, count: int, holidays) -> date:
    """The working day ``count`` working days before ``day`` (weekends, holidays skipped)."""
    counted = 0
    while counted < count:
        day -= timedelta(days=1)
        if is_working_day(day, holidays):
            counted += 1
    return day


def next_working_day(day: date, holidays) -> date:
    day += timedelta(days=1)
    while not is_working_day(day, holidays):
        day += timedelta(days=1)
    return day


def conclusion_opens_on(end_date: date, holidays) -> date:
    """BR60: the working day ``CONCLUSION_WINDOW_WORKING_DAYS`` working days before the end."""
    return working_days_before(end_date, CONCLUSION_WINDOW_WORKING_DAYS, holidays)


def conclusion_state(probation, counts, today, holidays):
    opens_on = conclusion_opens_on(probation.end_date, holidays)
    if probation.status != ProbationStatus.ONGOING:
        reason = "Đợt thử việc đã kết luận"
    elif today < opens_on:
        reason = f"Chỉ kết luận được từ ngày {opens_on.strftime('%d/%m/%Y')}"
    elif counts["pending_review"]:
        reason = f"Còn {counts['pending_review']} bài nộp chưa được đánh giá"
    else:
        reason = None
    return {"opens_on": opens_on, "can_conclude": reason is None, "blocked_reason": reason}


async def load_holidays(session):
    return set(await session.scalars(select(Holiday.holiday_date)))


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


class ProbationTaskService:
    def __init__(self, session, settings):
        self.session = session
        self.settings = settings

    # ---- reads ---------------------------------------------------------------------

    async def list_for_manager(self, manager_id):
        now = clock.utcnow()
        rows = await repository.manager_probations(self.session, manager_id)
        tasks = await repository.tasks_with_submissions(
            self.session, [row.Probation.id for row in rows]
        )
        by_probation = {}
        for task, submission in tasks:
            by_probation.setdefault(task.probation_id, []).append((task, submission))
        holidays = await load_holidays(self.session)
        return {
            "items": [
                probation_out(row, by_probation.get(row.Probation.id, []), now, holidays)
                for row in rows
            ]
        }

    async def detail(self, probation_id=None, *, manager_id=None, trainee_id=None):
        row = await repository.probation_row(
            self.session, probation_id, manager_id=manager_id, trainee_id=trainee_id
        )
        if row is None:
            raise not_found()
        task_rows = await repository.tasks_with_submissions(self.session, [row.Probation.id])
        holidays = await load_holidays(self.session)
        result = probation_out(row, task_rows, clock.utcnow(), holidays)
        result["tasks"] = [task_out(task, submission) for task, submission in task_rows]
        return result

    async def attachment(self, task_id, index, storage, *, manager_id=None, trainee_id=None):
        task, _probation = await self._owned_task(task_id, manager_id, trainee_id, lock=False)
        attachments = task.attachments or []
        if not 0 <= index < len(attachments):
            raise not_found()
        item = attachments[index]
        data = await files.read_file(storage, item["storage_key"])
        return data, item["file_name"], item["mime_type"]

    async def submission_file(self, task_id, storage, *, manager_id=None, trainee_id=None):
        task, _probation = await self._owned_task(task_id, manager_id, trainee_id, lock=False)
        submission = await repository.submission_for(self.session, task.id)
        if submission is None or submission.storage_key is None:
            raise not_found()
        data = await files.read_file(storage, submission.storage_key)
        return data, submission.file_name, submission.mime_type

    # ---- trainee: submit (UC4.09, UC4.10) ------------------------------------------

    async def submit(self, task_id, trainee_id, form, *, storage, scanner):
        """Create or replace the submission; ``form`` is a ``SubmissionForm``."""
        link, note = self._validate_submission(form)
        await self._check_submittable(task_id, trainee_id, form.revision)
        stored = None
        if form.data is not None:
            stored = await files.store_upload(
                form.data, form.file_name, storage=storage, scanner=scanner
            )
        now = clock.utcnow()
        old_key = None
        try:
            task, probation, submission = await self._submittable(
                task_id, trainee_id, form.revision
            )
            keep_file = submission is not None and stored is None and not form.remove_file
            if link is None and stored is None and not (keep_file and submission.storage_key):
                raise AppError("Vui lòng nộp link hoặc tệp bài làm", 422, "submission_empty")
            if submission is None:
                submission = TaskSubmission(task_id=task.id, revision=1)
                self.session.add(submission)
            else:
                submission.revision += 1
                if not keep_file:
                    old_key = submission.storage_key
            submission.content_link = link
            submission.note = note
            submission.submitted_at = now
            if stored is not None:
                submission.storage_key = stored.storage_key
                submission.file_name = stored.file_name
                submission.size_bytes = stored.size_bytes
                submission.mime_type = stored.mime_type
            elif not keep_file:
                submission.storage_key = None
                submission.file_name = None
                submission.size_bytes = None
                submission.mime_type = None
            await self.session.flush()
            await self._notify_manager(probation, task, submission)
            await self._audit(AuditAction.PROBATION_TASK_SUBMITTED, trainee_id, task)
            await self.session.refresh(submission)
            result = task_out(task, submission)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            if stored is not None:
                await files.discard(storage, [stored.storage_key])
            raise
        if old_key is not None:
            await files.discard(storage, [old_key])
        return result

    # ---- manager: review (UC4.05) --------------------------------------------------

    async def review(self, task_id, manager_id, payload):
        comment = (payload.comment or "").strip() or None
        if comment is not None and len(comment) > REVIEW_COMMENT_MAX:
            raise AppError("Nhận xét tối đa 2.000 ký tự", 422, "invalid_review")
        if payload.result == "FAIL" and comment is None:
            raise AppError("Đánh giá Không đạt bắt buộc có nhận xét", 422, "invalid_review")
        try:
            task, probation = await self._owned_task(task_id, manager_id, None, lock=True)
            submission = await repository.submission_for(self.session, task.id, lock=True)
            if submission is None:
                raise AppError("Task chưa có bài nộp", 409, "no_submission")
            if submission.result is not None:
                raise AppError("Bài nộp đã được đánh giá", 409, "already_reviewed")
            if submission.revision != payload.revision:
                raise AppError("Bài nộp đã được thay, vui lòng xem lại", 409, "submission_changed")
            submission.result = PassFail(payload.result)
            submission.review_comment = comment
            submission.reviewed_by = manager_id
            submission.reviewed_at = clock.utcnow()
            await self.session.flush()
            trainee = await self.session.get(repository.Account, probation.trainee_id)
            await NotificationService(self.settings).enqueue(
                self.session,
                template_code=TemplateCode.PROBATION_TASK_REVIEWED,
                to=trainee.email,
                user_id=trainee.id,
                vars={
                    "full_name": trainee.full_name,
                    "task_title": task.title,
                    "result": RESULT_LABELS[payload.result],
                    "comment": comment or "(không có)",
                    "task_url": self._url("/app/trainee"),
                },
            )
            await self._audit(AuditAction.PROBATION_TASK_REVIEWED, manager_id, task)
            result = task_out(task, submission)
            await self.session.commit()
            return result
        except Exception:
            await self.session.rollback()
            raise

    # ---- writes --------------------------------------------------------------------

    async def create_task(self, probation_id, manager_id, payload):
        now = clock.utcnow()
        try:
            probation = await self._writable_probation(probation_id, manager_id)
            title, description, starts_on = self._validate(payload, probation, now)
            task = ProbationTask(
                probation_id=probation.id,
                title=title,
                description=description,
                attachments=[],
                due_at=payload.due_at,
                starts_on=starts_on,
                created_by=manager_id,
            )
            self.session.add(task)
            await self.session.flush()
            await self._notify_trainee(TemplateCode.PROBATION_TASK_ASSIGNED, probation, task)
            await self._audit(AuditAction.PROBATION_TASK_CREATED, manager_id, task)
            await self.session.refresh(task)
            result = task_out(task, None)
            await self.session.commit()
            return result
        except Exception:
            await self.session.rollback()
            raise

    async def create_tasks(
        self, probation_id, manager_id, items, references=(), *, storage=None, scanner=None
    ):
        """Assign an approved plan: all tasks or none, linked references attached per task.

        ``references`` holds ``(file name, bytes)`` in the order used while drafting. Each
        linked file is scanned once and stored once per task, so removing it from one task
        leaves the others intact. One email lists every task; one audit event per task.
        """
        now = clock.utcnow()
        # Kiểm tra quyền và từng task trước khi quét, lưu tệp; kiểm tra lại dưới khóa sau đó.
        try:
            probation = await self._writable_probation(probation_id, manager_id)
            self._prepare_plan(items, probation, now, len(references))
        finally:
            await self.session.rollback()
        mime_types = {}
        for index in sorted({i for item in items for i in item.reference_indexes}):
            name, data = references[index]
            try:
                mime_types[index] = await files.check_upload(data, scanner=scanner)
            except AppError as exc:
                raise AppError(f"{name}: {exc.message}", exc.status_code, exc.code) from None
        stored = []
        try:
            attachments = []
            for item in items:
                row = []
                for index in item.reference_indexes:
                    name, data = references[index]
                    key = await files.put_file(storage, data)
                    stored.append(key)
                    row.append(
                        files.StoredFile(
                            key, files.clean_file_name(name), len(data), mime_types[index]
                        ).as_attachment()
                    )
                attachments.append(row)
            probation = await self._writable_probation(probation_id, manager_id)
            prepared = self._prepare_plan(items, probation, now, len(references))
            tasks = []
            for (title, description, starts_on, due_at), row in zip(
                prepared, attachments, strict=True
            ):
                task = ProbationTask(
                    probation_id=probation.id,
                    title=title,
                    description=description,
                    attachments=row,
                    due_at=due_at,
                    starts_on=starts_on,
                    created_by=manager_id,
                )
                self.session.add(task)
                tasks.append(task)
            await self.session.flush()
            for task in tasks:
                await self._audit(AuditAction.PROBATION_TASK_CREATED, manager_id, task)
            await self._notify_plan(probation, tasks)
            result = []
            for task in tasks:
                await self.session.refresh(task)
                result.append(task_out(task, None))
            await self.session.commit()
            return {"items": result}
        except Exception:
            await self.session.rollback()
            await files.discard(storage, stored)
            raise

    def _prepare_plan(self, items, probation, now, reference_count):
        """(title, description, start day, due time) per item; errors name the position."""
        prepared = []
        for position, item in enumerate(items, start=1):
            payload = SimpleNamespace(
                title=item.title,
                description=compose_description(item.description, item.acceptance_criteria),
                due_at=item.due_at,
                starts_on=item.starts_on,
            )
            try:
                if any(not 0 <= i < reference_count for i in item.reference_indexes):
                    raise AppError("Tài liệu tham khảo không tồn tại", 422, "invalid_task")
                title, description, starts_on = self._validate(payload, probation, now)
            except AppError as exc:
                raise AppError(
                    f"Task {position}: {exc.message}", exc.status_code, exc.code
                ) from None
            prepared.append((title, description, starts_on, item.due_at))
        return prepared

    async def update_task(self, task_id, manager_id, payload):
        now = clock.utcnow()
        try:
            task, probation = await self._editable_task(task_id, manager_id, payload.version)
            title, description, starts_on = self._validate(payload, probation, now, task=task)
            task.title = title
            task.description = description
            task.due_at = payload.due_at
            task.starts_on = starts_on
            task.version += 1
            await self.session.flush()
            await self._notify_trainee(TemplateCode.PROBATION_TASK_UPDATED, probation, task)
            await self._audit(AuditAction.PROBATION_TASK_UPDATED, manager_id, task)
            submission = await repository.submission_for(self.session, task.id)
            result = task_out(task, submission)
            await self.session.commit()
            return result
        except Exception:
            await self.session.rollback()
            raise

    async def delete_task(self, task_id, manager_id, payload):
        reason = payload.reason.strip()
        if not reason or len(reason) > DELETE_REASON_MAX:
            raise AppError("Lý do xóa task là bắt buộc, tối đa 500 ký tự", 422, "invalid_reason")
        try:
            task, _probation = await self._owned_task(task_id, manager_id, None, lock=True)
            if await repository.submission_for(self.session, task.id) is not None:
                raise AppError("Task đã có bài nộp nên không xóa được", 409, "task_has_submission")
            if task.version != payload.version:
                raise AppError("Task đã thay đổi, vui lòng tải lại", 409, "version_conflict")
            task.deleted_at = clock.utcnow()
            task.delete_reason = reason
            task.version += 1
            await self.session.flush()
            await self._audit(AuditAction.PROBATION_TASK_DELETED, manager_id, task)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise

    async def add_attachment(self, task_id, manager_id, data, name, *, storage, scanner):
        # Kiểm tra quyền và số tệp trước khi quét/lưu; kiểm tra lại dưới khóa sau đó.
        await self._check_attachment_slot(task_id, manager_id)
        stored = await files.store_upload(data, name, storage=storage, scanner=scanner)
        try:
            task, _probation = await self._editable_task(task_id, manager_id, None)
            attachments = list(task.attachments or [])
            if len(attachments) >= files.MAX_ATTACHMENTS:
                raise self._too_many()
            task.attachments = [*attachments, stored.as_attachment()]
            task.version += 1
            await self.session.flush()
            await self._audit(AuditAction.PROBATION_TASK_UPDATED, manager_id, task)
            submission = await repository.submission_for(self.session, task.id)
            result = task_out(task, submission)
            await self.session.commit()
            return result
        except Exception:
            await self.session.rollback()
            await files.discard(storage, [stored.storage_key])
            raise

    async def remove_attachment(self, task_id, manager_id, index, *, storage):
        try:
            task, _probation = await self._editable_task(task_id, manager_id, None)
            attachments = list(task.attachments or [])
            if not 0 <= index < len(attachments):
                raise not_found()
            removed = attachments.pop(index)
            task.attachments = attachments
            task.version += 1
            await self.session.flush()
            await self._audit(AuditAction.PROBATION_TASK_UPDATED, manager_id, task)
            submission = await repository.submission_for(self.session, task.id)
            result = task_out(task, submission)
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        await files.discard(storage, [removed["storage_key"]])
        return result

    # ---- helpers -------------------------------------------------------------------

    @staticmethod
    def _too_many():
        return AppError("Mỗi task có tối đa 5 tệp đính kèm", 422, "too_many_attachments")

    async def _check_attachment_slot(self, task_id, manager_id):
        try:
            task, _probation = await self._editable_task(task_id, manager_id, None)
            if len(task.attachments or []) >= files.MAX_ATTACHMENTS:
                raise self._too_many()
        finally:
            await self.session.rollback()

    async def _writable_probation(self, probation_id, manager_id, trainee_id=None):
        probation = await repository.lock_probation(self.session, probation_id)
        if (
            probation is None
            or (manager_id is not None and probation.manager_id != manager_id)
            or (trainee_id is not None and probation.trainee_id != trainee_id)
        ):
            raise not_found()
        if probation.status != ProbationStatus.ONGOING:
            raise AppError(
                "Đợt thử việc đã kết luận, không thay đổi được", 409, "probation_concluded"
            )
        return probation

    async def _owned_task(self, task_id, manager_id, trainee_id, *, lock):
        probation_id = await repository.task_probation_id(self.session, task_id)
        if probation_id is None:
            raise not_found()
        if lock:
            probation = await self._writable_probation(probation_id, manager_id, trainee_id)
            task = await repository.lock_task(self.session, task_id)
        else:
            probation = await self.session.get(repository.Probation, probation_id)
            task = await self.session.get(ProbationTask, task_id)
        if (
            task is None
            or task.deleted_at is not None
            or (manager_id is not None and probation.manager_id != manager_id)
            or (trainee_id is not None and probation.trainee_id != trainee_id)
        ):
            raise not_found()
        return task, probation

    async def _editable_task(self, task_id, manager_id, version):
        task, probation = await self._owned_task(task_id, manager_id, None, lock=True)
        submission = await repository.submission_for(self.session, task.id)
        if submission is not None and submission.result is not None:
            raise AppError("Task đã được đánh giá nên không sửa được", 409, "task_reviewed")
        if version is not None and task.version != version:
            raise AppError("Task đã thay đổi, vui lòng tải lại", 409, "version_conflict")
        return task, probation

    @staticmethod
    def _validate(payload, probation, now, task=None):
        """Title, description and start day; ``task`` is the task being edited."""
        title = payload.title.strip()
        if not title or len(title) > TITLE_MAX:
            raise AppError("Tiêu đề task là bắt buộc, tối đa 200 ký tự", 422, "invalid_task")
        description = (payload.description or "").strip() or None
        if description is not None and len(description) > DESCRIPTION_MAX:
            raise AppError("Mô tả task tối đa 5.000 ký tự", 422, "invalid_task")
        due_at = payload.due_at
        if due_at.tzinfo is None or due_at.utcoffset() is None:
            raise AppError("Hạn nộp cần có múi giờ", 422, "invalid_task")
        if due_at < now:
            raise AppError("Hạn nộp không được ở quá khứ", 422, "invalid_task")
        if due_at > end_of_probation(probation.end_date):
            raise AppError("Hạn nộp không được sau ngày kết thúc thử việc", 422, "invalid_task")
        starts_on = getattr(payload, "starts_on", None)
        if starts_on is None:
            starts_on = task.starts_on if task is not None else company_today(now)
        changed = task is None or starts_on != task.starts_on
        if changed and starts_on < company_today(now):
            raise AppError("Ngày bắt đầu không được ở quá khứ", 422, "invalid_task")
        if starts_on > company_today(due_at):
            raise AppError("Ngày bắt đầu không được sau hạn nộp", 422, "invalid_task")
        return title, description, starts_on

    def _url(self, path):
        return f"{self.settings.frontend_url.rstrip('/')}{path}"

    @staticmethod
    def _validate_submission(form):
        link = (form.link or "").strip() or None
        if link is not None:
            parts = urlsplit(link)
            if len(link) > LINK_MAX or parts.scheme not in ("http", "https") or not parts.netloc:
                raise AppError(
                    "Link bài làm phải là địa chỉ http(s) hợp lệ, tối đa 500 ký tự",
                    422,
                    "invalid_submission",
                )
        note = (form.note or "").strip() or None
        if note is not None and len(note) > NOTE_MAX:
            raise AppError("Ghi chú tối đa 1.000 ký tự", 422, "invalid_submission")
        if link is None and form.data is None and form.revision is None:
            raise AppError("Vui lòng nộp link hoặc tệp bài làm", 422, "submission_empty")
        return link, note

    async def _submittable(self, task_id, trainee_id, revision):
        task, probation = await self._owned_task(task_id, None, trainee_id, lock=True)
        submission = await repository.submission_for(self.session, task.id, lock=True)
        if submission is not None:
            if submission.result is not None:
                raise AppError("Bài nộp đã được đánh giá nên không sửa được", 409, "task_reviewed")
            if revision != submission.revision:
                raise AppError("Bài nộp đã thay đổi, vui lòng tải lại", 409, "version_conflict")
        return task, probation, submission

    async def _check_submittable(self, task_id, trainee_id, revision):
        """Refuse early, before a file is scanned and stored; checked again under lock."""
        try:
            await self._submittable(task_id, trainee_id, revision)
        finally:
            await self.session.rollback()

    async def _notify_manager(self, probation, task, submission):
        manager = await self.session.get(repository.Account, probation.manager_id)
        trainee = await self.session.get(repository.Account, probation.trainee_id)
        await NotificationService(self.settings).enqueue(
            self.session,
            template_code=TemplateCode.PROBATION_TASK_SUBMITTED,
            to=manager.email,
            user_id=manager.id,
            vars={
                "trainee_name": trainee.full_name,
                "task_title": task.title,
                "submitted_at": display_time(submission.submitted_at),
                "late_note": " – nộp muộn" if submission.submitted_at > task.due_at else "",
                "task_url": self._url("/app/manager"),
            },
        )

    async def _notify_trainee(self, template, probation, task):
        trainee = await self.session.get(repository.Account, probation.trainee_id)
        await NotificationService(self.settings).enqueue(
            self.session,
            template_code=template,
            to=trainee.email,
            user_id=trainee.id,
            vars={
                "full_name": trainee.full_name,
                "task_title": task.title,
                "due_at": display_time(task.due_at),
                "task_url": self._url("/app/trainee"),
            },
        )

    async def _notify_plan(self, probation, tasks):
        trainee = await self.session.get(repository.Account, probation.trainee_id)
        await NotificationService(self.settings).enqueue(
            self.session,
            template_code=TemplateCode.PROBATION_PLAN_ASSIGNED,
            to=trainee.email,
            user_id=trainee.id,
            vars={
                "full_name": trainee.full_name,
                "task_count": str(len(tasks)),
                "task_list": "\n".join(
                    f"- {task.title}: bắt đầu {task.starts_on:%d/%m/%Y},"
                    f" hạn {display_time(task.due_at)}"
                    for task in sorted(tasks, key=lambda task: (task.starts_on, task.due_at))
                ),
                "task_url": self._url("/app/trainee"),
            },
        )

    async def _audit(self, action, actor_id, task):
        # Chỉ ghi mã task: nội dung task là dữ liệu nghiệp vụ, Admin không được xem.
        await self.session.execute(
            text("SELECT set_config('app.actor_id',:actor,true)"), {"actor": str(actor_id)}
        )
        await record_event(
            self.session,
            AuditEventInput(
                action=action,
                outcome=AuditOutcome.SUCCESS,
                actor_id=actor_id,
                target_type="probation_task",
                target_id=str(task.id),
            ),
        )
