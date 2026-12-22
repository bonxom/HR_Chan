"""Probation plan agent: a day-by-day plan drafted from the manager's documents.

Step 1 reads the plan file, up to three reference files and the completion deadline.
Step 2 asks the LLM for tasks with a start day, a due day, acceptance criteria and the
reference files each task relies on. Step 3 is the manager's edit and the batch
assignment in ``ProbationTaskService.create_tasks``, which attaches those references.

The provider never receives the trainee's name or email. Days are corrected here (working
days inside the deadline); due times are always 17:00 company time.
"""

import asyncio
import logging
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta

from pydantic import ValidationError

from app.core import clock
from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.interview_scheduler import COMPANY_TZ
from app.core.pii import scrub_tree
from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import CallContext
from app.modules.applications.screening_contracts import ReasonCode
from app.modules.auth.rate_limits import LimitRule, consume
from app.modules.auth.tokens import limiter_identifier
from app.modules.candidates.documents import DOCX_MIME, PDF_MIME, CvRejected, extract_text
from app.modules.probation import files, repository
from app.modules.probation.models import ProbationStatus
from app.modules.probation.schemas import (
    PLAN_CRITERIA_MAX,
    PLAN_CRITERION_MAX,
    PLAN_DESCRIPTION_MAX,
    PLAN_PLAN_CHARS,
    PLAN_REFERENCE_CHARS,
    PLAN_REFERENCES_MAX,
    PLAN_TASKS_MAX,
    PLAN_TITLE_MAX,
    LlmPlan,
)
from app.modules.probation.task_service import (
    company_today,
    compose_description,
    is_working_day,
    load_holidays,
    next_working_day,
    not_found,
)

__all__ = [
    "DocumentText",
    "PlanInvalid",
    "ProbationPlanService",
    "build_plan_context",
    "compose_description",
    "first_schedulable_day",
    "fit_documents",
    "normalize_plan",
    "schedule",
]

logger = logging.getLogger(__name__)

PLAN_LIMIT = LimitRule(max_attempts=10, window_seconds=3600)
INTERACTIVE_TIMEOUT_SECONDS = 90.0
DUE_TIME = time(17, 0)

_UNREADABLE = {
    "no_text": "không có lớp chữ đọc được (ví dụ bản scan ảnh)",
    "encrypted": "đang được đặt mật khẩu",
}


@dataclass(frozen=True)
class DocumentText:
    name: str
    kind: str  # "plan" | "reference"
    text: str
    truncated: bool


class PlanInvalid(Exception):
    """Provider output that cannot be turned into a valid plan."""


def first_schedulable_day(now: datetime, holidays) -> date:
    """Today when it is a working day before 17:00 (UTC+7), otherwise the next working day."""
    today = company_today(now)
    if is_working_day(today, holidays) and now.astimezone(COMPANY_TZ).time() < DUE_TIME:
        return today
    return next_working_day(today, holidays)


def _working_day_back(day: date, holidays, floor: date) -> date:
    while day > floor and not is_working_day(day, holidays):
        day -= timedelta(days=1)
    return day


def schedule(start: date, due: date, *, first_day: date, deadline: date, holidays):
    """(start, due) inside [first_day, deadline], on working days, start never after due."""

    def clamp(day: date) -> date:
        return min(max(day, first_day), deadline)

    starts_on = clamp(start)
    forward = starts_on
    while forward <= deadline and not is_working_day(forward, holidays):
        forward += timedelta(days=1)
    if forward <= deadline:
        starts_on = forward
    else:
        starts_on = _working_day_back(starts_on, holidays, first_day)
    due_on = max(_working_day_back(clamp(due), holidays, starts_on), starts_on)
    return starts_on, due_on


def fit_documents(plan: DocumentText, references: list[DocumentText]):
    """The documents cut to the text budget, and whether anything was cut."""

    def cut(doc: DocumentText, limit: int) -> DocumentText:
        if len(doc.text) <= limit:
            return doc
        return replace(doc, text=doc.text[:limit], truncated=True)

    share = PLAN_REFERENCE_CHARS // len(references) if references else 0
    fitted = [cut(plan, PLAN_PLAN_CHARS), *(cut(doc, share) for doc in references)]
    return fitted, any(doc.truncated for doc in fitted)


def build_plan_context(
    *,
    today: date,
    first_day: date,
    deadline: date,
    end_date: date,
    holidays,
    documents: list[DocumentText],
    pii: list[str],
) -> dict:
    """The provider envelope: the scheduling window and the scrubbed document text."""
    working_days = []
    day = first_day
    while day <= deadline:
        if is_working_day(day, holidays):
            working_days.append(day.isoformat())
        day += timedelta(days=1)
    plan, *references = documents
    context = dict(
        schedule=dict(
            today=today.isoformat(),
            first_day=first_day.isoformat(),
            deadline=deadline.isoformat(),
            probation_end=end_date.isoformat(),
            working_days=working_days,
        ),
        plan=dict(name=plan.name, text=plan.text),
        references=[
            dict(index=index, name=doc.name, text=doc.text) for index, doc in enumerate(references)
        ],
    )
    return scrub_tree(context, pii)


def _clip(value: str, limit: int) -> str:
    return value[:limit].strip()


def normalize_plan(raw: object, *, reference_count: int, first_day, deadline, holidays):
    """Usable tasks (at most 30), scheduled and sorted; unusable ones are skipped."""
    try:
        parsed = LlmPlan.model_validate(raw)
    except ValidationError:
        raise PlanInvalid from None
    tasks = []
    for item in parsed.tasks:
        title = _clip(item.title, PLAN_TITLE_MAX)
        criteria = [
            _clip(value, PLAN_CRITERION_MAX) for value in item.acceptance_criteria if value
        ][:PLAN_CRITERIA_MAX]
        if not title or not criteria:
            continue
        starts_on, due_on = schedule(
            item.start_date,
            item.due_date,
            first_day=first_day,
            deadline=deadline,
            holidays=holidays,
        )
        references = sorted({i for i in item.reference_indexes if 0 <= i < reference_count})
        tasks.append(
            dict(
                title=title,
                description=_clip(item.description, PLAN_DESCRIPTION_MAX),
                acceptance_criteria=criteria,
                starts_on=starts_on,
                due_on=due_on,
                reference_indexes=references,
            )
        )
        if len(tasks) == PLAN_TASKS_MAX:
            break
    if not tasks:
        raise PlanInvalid
    tasks.sort(key=lambda task: (task["starts_on"], task["due_on"]))
    return tasks


def _invalid_output() -> AppError:
    return AppError(
        "AI trả về kế hoạch không hợp lệ. Vui lòng thử tạo lại.", 502, "ai_invalid_output"
    )


def _named(name: str, exc: AppError) -> AppError:
    return AppError(f"{name}: {exc.message}", exc.status_code, exc.code)


async def read_document(name: str, data: bytes | None, kind: str, *, scanner) -> DocumentText:
    """Checked, scanned PDF or DOCX text; errors name the file."""
    try:
        mime_type = await files.check_upload(data, scanner=scanner)
    except AppError as exc:
        raise _named(name, exc) from None
    if mime_type not in (PDF_MIME, DOCX_MIME):
        raise AppError(f"{name}: chỉ nhận tệp PDF hoặc DOCX", 422, "invalid_file")
    try:
        extracted = await asyncio.to_thread(extract_text, data)
    except CvRejected as exc:
        reason = _UNREADABLE.get(exc.code, "không đọc được nội dung")
        raise AppError(f"{name}: tệp {reason}", 422, "invalid_file") from None
    text = extracted.text.strip()
    if not text:
        raise AppError(f"{name}: tệp {_UNREADABLE['no_text']}", 422, "invalid_file")
    return DocumentText(name, kind, text, extracted.is_truncated)


class ProbationPlanService:
    """Drafts a plan for one ongoing probation owned by the calling manager."""

    def __init__(self, session, settings: Settings, llm=None) -> None:
        self.session = session
        self.settings = settings
        self.llm = llm

    async def draft(
        self,
        probation_id: int,
        manager_id,
        *,
        deadline: date,
        plan_file: tuple[str, bytes | None],
        reference_files: list[tuple[str, bytes | None]],
        scanner,
    ) -> dict:
        row = await repository.probation_row(self.session, probation_id, manager_id=manager_id)
        if row is None:
            await self.session.rollback()
            raise not_found()
        probation = row.Probation
        # Giá trị cần dùng sau khi đóng giao dịch (đối tượng ORM hết hạn khi rollback).
        probation_id = probation.id
        end_date = probation.end_date
        pii = [row.trainee_name, str(row.trainee_email)]
        if probation.status != ProbationStatus.ONGOING:
            await self.session.rollback()
            raise AppError(
                "Đợt thử việc đã kết luận, không lập kế hoạch được", 409, "probation_concluded"
            )
        holidays = await load_holidays(self.session)
        await self.session.rollback()
        now = clock.utcnow()
        first_day = first_schedulable_day(now, holidays)
        if first_day > end_date:
            raise AppError(
                "Đợt thử việc không còn thời gian để giao task", 409, "probation_no_time_left"
            )
        if not first_day <= deadline <= end_date:
            raise AppError(
                f"Hạn hoàn thành phải từ {first_day:%d/%m/%Y} đến {end_date:%d/%m/%Y}",
                422,
                "invalid_deadline",
            )
        if len(reference_files) > PLAN_REFERENCES_MAX:
            raise AppError("Tối đa 3 tài liệu tham khảo", 422, "too_many_references")
        if self.llm is None:
            raise AppError(
                "Chức năng AI chưa được cấu hình. Vui lòng liên hệ quản trị viên.",
                503,
                "ai_not_configured",
            )

        plan = await read_document(*plan_file, "plan", scanner=scanner)
        references = [
            await read_document(name, data, "reference", scanner=scanner)
            for name, data in reference_files
        ]
        documents, truncated = fit_documents(plan, references)

        key = limiter_identifier(
            self.settings.require_limiter_secret(), "probation-plan-account", str(manager_id)
        )
        decision = await consume(self.session, key, PLAN_LIMIT, now)
        await self.session.commit()
        if decision.blocked:
            raise AppError(
                "Bạn đã tạo kế hoạch quá nhiều lần. Vui lòng thử lại sau ít phút.",
                status_code=429,
                code="rate_limited",
                headers={"Retry-After": str(decision.retry_after or 60)},
            )

        context = build_plan_context(
            today=company_today(now),
            first_day=first_day,
            deadline=deadline,
            end_date=end_date,
            holidays=holidays,
            documents=documents,
            pii=pii,
        )
        timeout = min(self.settings.llm_timeout_seconds, INTERACTIVE_TIMEOUT_SECONDS)
        try:
            with ai_call_context(CallContext("API", manager_id)):
                tasks = normalize_plan(
                    await self.llm.probation_plan(context, timeout=timeout),
                    reference_count=len(references),
                    first_day=first_day,
                    deadline=deadline,
                    holidays=holidays,
                )
        except ScreeningProviderError as exc:
            logger.warning("Probation plan provider failure (%s)", exc.reason.value)
            if exc.reason is ReasonCode.INVALID_AI_OUTPUT:
                raise _invalid_output() from None
            raise AppError(
                "Dịch vụ AI tạm thời không phản hồi. Vui lòng thử lại sau.",
                503,
                "ai_unavailable",
            ) from None
        except PlanInvalid:
            logger.warning("Probation plan output could not be normalized")
            raise _invalid_output() from None

        for task in tasks:
            task["due_at"] = datetime.combine(task.pop("due_on"), DUE_TIME, tzinfo=COMPANY_TZ)
        return dict(
            probation_id=probation_id,
            first_day=first_day,
            deadline=deadline,
            tasks=tasks,
            files=[
                dict(
                    name=doc.name, kind=doc.kind, characters=len(doc.text), truncated=doc.truncated
                )
                for doc in documents
            ],
            truncated=truncated,
            model=(getattr(self.llm, "model", "") or "")[:100] or None,
            generated_at=now,
        )
