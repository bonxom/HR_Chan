"""Probation plan agent: a phased onboarding plan the manager edits, approves and assigns.

Step 1 gathers the job, the probation duration and the points to develop from the
recruitment round (weak screening criteria, low interview ratings and interviewer
comments). Step 2 asks the LLM for tasks per phase with acceptance criteria. Step 3 is
the manager's edit and the batch assignment in ``ProbationTaskService.create_tasks``.

The provider never receives the trainee's name, email or phone; free text is scrubbed.
Due dates are computed here, never chosen by the LLM.
"""

import logging
from dataclasses import dataclass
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
from app.modules.applications.screening_contracts import AiResult, ReasonCode
from app.modules.auth.rate_limits import LimitRule, consume
from app.modules.auth.tokens import limiter_identifier
from app.modules.probation import repository
from app.modules.probation.models import ProbationStatus
from app.modules.probation.schemas import (
    PLAN_CRITERIA_MAX,
    PLAN_CRITERION_MAX,
    PLAN_DESCRIPTION_MAX,
    PLAN_FOCUS_MAX,
    PLAN_TASKS_PER_PHASE,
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
    "PhaseWindow",
    "PlanInvalid",
    "ProbationPlanService",
    "build_plan_context",
    "compose_description",
    "normalize_plan",
    "phase_windows",
    "suggested_due",
]

logger = logging.getLogger(__name__)

PLAN_LIMIT = LimitRule(max_attempts=10, window_seconds=3600)
INTERACTIVE_TIMEOUT_SECONDS = 60.0
WEAK_SCORE = 60
WEAK_RATING = 3
FOCUS_MAX = 10
COMMENT_MAX = 1000
DUE_TIME = time(17, 0)

# (khóa, nhãn, ngày bắt đầu, ngày kết thúc) tính từ ngày 1 của đợt; None = tới hết đợt.
_PHASES = (
    ("week_1_2", "Tuần 1–2", 1, 14),
    ("month_1", "Tháng 1", 15, 30),
    ("month_2", "Tháng 2", 31, None),
)


@dataclass(frozen=True)
class PhaseWindow:
    key: str
    label: str
    starts_on: date
    ends_on: date


class PlanInvalid(Exception):
    """Provider output that cannot be turned into a valid plan."""


def phase_windows(start_date: date, end_date: date, *, today: date) -> list[PhaseWindow]:
    """Windows clipped to the probation; windows after the end or already over are dropped."""
    windows = []
    for key, label, first, last in _PHASES:
        starts_on = start_date + timedelta(days=first - 1)
        ends_on = end_date if last is None else min(start_date + timedelta(days=last - 1), end_date)
        if starts_on > end_date or ends_on < today:
            continue
        windows.append(PhaseWindow(key, label, starts_on, ends_on))
    return windows


def _at_due_time(day: date) -> datetime:
    return datetime.combine(day, DUE_TIME, tzinfo=COMPANY_TZ)


def suggested_due(window: PhaseWindow, *, now: datetime, end_date: date, holidays) -> datetime:
    """17:00 on the window's last working day; the next working day when that is past."""
    day = window.ends_on
    while day > window.starts_on and not is_working_day(day, holidays):
        day -= timedelta(days=1)
    if _at_due_time(day) <= now:
        day = next_working_day(company_today(now), holidays)
    return _at_due_time(min(day, end_date))


def _ai_result(data: object) -> AiResult | None:
    if not isinstance(data, dict):
        return None
    try:
        return AiResult.model_validate(data)
    except ValidationError:
        return None


def build_plan_context(
    *,
    job: dict,
    windows: list[PhaseWindow],
    start_date: date,
    end_date: date,
    ai_result: object,
    interviews: list[dict],
    pii: list[str],
) -> tuple[dict, list[dict]]:
    """The provider envelope and the focus areas shown to the manager (both scrubbed).

    ``interviews`` holds one ``{"ratings": [{"name", "rating"}], "comment"}`` per result.
    """
    focus: list[dict] = []
    strong: list[str] = []
    seen: set[str] = set()

    def add_focus(name, source, detail, extra):
        if name.casefold() in seen:
            return
        seen.add(name.casefold())
        focus.append(dict(name=name, source=source, detail=detail, **extra))

    result = _ai_result(ai_result)
    for row in result.criteria if result else []:
        weak = row.score < WEAK_SCORE or row.evidence_quote is None or row.meets_mandatory is False
        if not weak:
            strong.append(row.name)
            continue
        add_focus(
            row.name,
            "screening",
            row.explanation,
            dict(description=row.description, screening_score=float(row.score)),
        )
    comments = []
    for interview in interviews:
        for rating in interview.get("ratings", []):
            if rating["rating"] <= WEAK_RATING:
                add_focus(
                    rating["name"],
                    "interview",
                    f"Điểm phỏng vấn {rating['rating']}/5",
                    dict(interview_rating=rating["rating"]),
                )
            elif rating["name"] not in strong:
                strong.append(rating["name"])
        if interview.get("comment"):
            comments.append(interview["comment"])

    # Điểm yếu ở bất kỳ vòng nào thì không còn là điểm mạnh.
    strong = [name for name in strong if name.casefold() not in seen]
    evaluated = bool(result or comments or any(item.get("ratings") for item in interviews))
    focus = focus[:FOCUS_MAX]
    context = dict(
        job=dict(
            title=job.get("title"),
            department=job.get("department"),
            description=job.get("description"),
            requirements=job.get("requirements"),
        ),
        probation=dict(
            start_date=start_date.isoformat(),
            end_date=end_date.isoformat(),
            duration_days=(end_date - start_date).days + 1,
            phases=[
                dict(
                    key=w.key,
                    label=w.label,
                    starts_on=w.starts_on.isoformat(),
                    ends_on=w.ends_on.isoformat(),
                )
                for w in windows
            ],
        ),
        focus_available=evaluated,
        focus_areas=focus,
        strong_areas=strong,
        interviewer_comments=comments,
    )
    context = scrub_tree(context, pii)
    # Cắt sau khi che: cắt trước có thể để lọt một nửa email hoặc số điện thoại.
    context["interviewer_comments"] = [
        text[:COMMENT_MAX] for text in context["interviewer_comments"]
    ]
    shown = [
        dict(name=item["name"], source=item["source"], detail=item["detail"])
        for item in context["focus_areas"]
    ]
    return context, shown


def _clip(value: str, limit: int) -> str:
    return value[:limit].strip()


def normalize_plan(raw: object, keys: list[str]) -> dict[str, list[dict]]:
    """Tasks for the requested phases only; every requested phase needs at least one."""
    try:
        parsed = LlmPlan.model_validate(raw)
    except ValidationError:
        raise PlanInvalid from None
    plan = {}
    for key in keys:
        tasks = []
        for item in getattr(parsed, key)[:PLAN_TASKS_PER_PHASE]:
            criteria = [
                _clip(value, PLAN_CRITERION_MAX) for value in item.acceptance_criteria if value
            ][:PLAN_CRITERIA_MAX]
            title = _clip(item.title, PLAN_TITLE_MAX)
            if not title or not criteria:
                raise PlanInvalid
            tasks.append(
                dict(
                    title=title,
                    description=_clip(item.description, PLAN_DESCRIPTION_MAX),
                    acceptance_criteria=criteria,
                    focus_area=_clip(item.focus_area or "", PLAN_FOCUS_MAX) or None,
                )
            )
        if not tasks:
            raise PlanInvalid
        plan[key] = tasks
    return plan


def _invalid_output() -> AppError:
    return AppError(
        "AI trả về kế hoạch không hợp lệ. Vui lòng thử tạo lại.", 502, "ai_invalid_output"
    )


class ProbationPlanService:
    """Drafts a phased plan for one ongoing probation owned by the calling manager."""

    def __init__(self, session, settings: Settings, llm=None) -> None:
        self.session = session
        self.settings = settings
        self.llm = llm

    async def draft(self, probation_id: int, manager_id) -> dict:
        row = await repository.probation_row(self.session, probation_id, manager_id=manager_id)
        if row is None:
            await self.session.rollback()
            raise not_found()
        probation = row.Probation
        # Giá trị cần dùng sau khi đóng giao dịch (đối tượng ORM hết hạn khi rollback).
        probation_id = probation.id
        application_id = probation.application_id
        start_date, end_date = probation.start_date, probation.end_date
        if probation.status != ProbationStatus.ONGOING:
            await self.session.rollback()
            raise AppError(
                "Đợt thử việc đã kết luận, không lập kế hoạch được", 409, "probation_concluded"
            )
        now = clock.utcnow()
        today = company_today(now)
        windows = phase_windows(start_date, end_date, today=today)
        if not windows:
            await self.session.rollback()
            raise AppError(
                "Đợt thử việc không còn thời gian để giao task", 409, "probation_no_time_left"
            )
        if self.llm is None:
            await self.session.rollback()
            raise AppError(
                "Chức năng AI chưa được cấu hình. Vui lòng liên hệ quản trị viên.",
                503,
                "ai_not_configured",
            )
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

        source = await repository.plan_source(self.session, application_id)
        interviews = await self._interview_ratings(application_id)
        holidays = await load_holidays(self.session)
        context, focus = build_plan_context(
            job=dict(
                title=source.job_title,
                department=row.department_name,
                description=source.description,
                requirements=source.requirements,
            ),
            windows=windows,
            start_date=start_date,
            end_date=end_date,
            ai_result=source.ai_result,
            interviews=interviews,
            pii=[
                row.trainee_name,
                str(row.trainee_email),
                source.full_name,
                str(source.email),
                source.phone or "",
            ],
        )
        # Không giữ giao dịch mở trong lúc chờ nhà cung cấp AI.
        await self.session.rollback()
        timeout = min(self.settings.llm_timeout_seconds, INTERACTIVE_TIMEOUT_SECONDS)
        try:
            with ai_call_context(CallContext("API", manager_id)):
                plan = normalize_plan(
                    await self.llm.probation_plan(context, timeout=timeout),
                    [w.key for w in windows],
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

        phases = []
        for window in windows:
            due_at = suggested_due(window, now=now, end_date=end_date, holidays=holidays)
            phases.append(
                dict(
                    key=window.key,
                    label=window.label,
                    starts_on=window.starts_on,
                    ends_on=window.ends_on,
                    tasks=[dict(task, due_at=due_at) for task in plan[window.key]],
                )
            )
        return dict(
            probation_id=probation_id,
            phases=phases,
            focus_areas=focus,
            focus_available=context["focus_available"],
            model=(getattr(self.llm, "model", "") or "")[:100] or None,
            generated_at=now,
        )

    async def _interview_ratings(self, application_id: int) -> list[dict]:
        """Ratings with criterion names and the comment of every non-no-show result."""
        rows = await repository.interview_evaluations(self.session, application_id)
        ids = {int(key) for evaluation, _ in rows for key in (evaluation or {})}
        names = await repository.criterion_names(self.session, ids)
        return [
            dict(
                ratings=[
                    dict(name=names[int(key)], rating=int(value))
                    for key, value in (evaluation or {}).items()
                    if int(key) in names
                ],
                comment=(comment or "").strip() or None,
            )
            for evaluation, comment in rows
        ]
