"""Reschedule assistant: read the candidate's free-text note, suggest the best free slots.

The model only turns the note into dated windows and drafts a short message. Which
slots are free comes from ``InterviewScheduler`` (working hours, holidays, other
interviews, Google free/busy); ranking against the windows is done here, in code.
"""

import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

from pydantic import ValidationError

from app.core import clock
from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.interview_scheduler import COMPANY_TZ, InterviewScheduler
from app.core.pii import scrub_pii
from app.integrations.google_workspace.client import GoogleWorkspaceError
from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import CallContext
from app.modules.applications.screening_contracts import ReasonCode
from app.modules.auth.rate_limits import LimitRule, consume
from app.modules.auth.tokens import limiter_identifier
from app.modules.interviews import repository
from app.modules.interviews.models import InterviewStatus
from app.modules.interviews.reschedule_schemas import (
    MESSAGE_MAX,
    SUMMARY_MAX,
    LlmRescheduleParse,
)
from app.modules.interviews.service import can_manage

HORIZON_DAYS = 21
WEEKDAYS = ("T2", "T3", "T4", "T5", "T6", "T7", "CN")
KINDS = ("available", "unavailable")


@dataclass(frozen=True)
class Window:
    day: date
    start: time | None
    end: time | None
    kind: str

    def bounds(self) -> tuple[datetime, datetime]:
        start = datetime.combine(self.day, self.start or time.min, COMPANY_TZ)
        end = (
            datetime.combine(self.day, self.end, COMPANY_TZ)
            if self.end
            else datetime.combine(self.day + timedelta(days=1), time.min, COMPANY_TZ)
        )
        return start, end


def _time(value) -> time | None:
    if value in (None, ""):
        return None
    parsed = time.fromisoformat(str(value))
    return parsed.replace(second=0, microsecond=0)


def normalize_windows(raw, today: date, horizon_days: int = HORIZON_DAYS) -> list[Window]:
    """Keep only well-formed windows dated within [today, today + horizon]."""
    if not isinstance(raw, list):
        return []
    windows = []
    for item in raw:
        if not isinstance(item, dict) or item.get("kind") not in KINDS:
            continue
        try:
            day = date.fromisoformat(str(item.get("date")))
            start, end = _time(item.get("start")), _time(item.get("end"))
        except ValueError:
            continue
        if not today <= day <= today + timedelta(days=horizon_days):
            continue
        if (start is None) != (end is None):
            # Chỉ có một đầu: coi như cả buổi còn lại hoặc từ đầu ngày.
            start = start or time.min
            end = end or time(23, 59)
        if start is not None and start >= end:
            continue
        windows.append(Window(day, start, end, item["kind"]))
    return windows


def window_out(window: Window) -> dict:
    return dict(
        date=window.day.isoformat(),
        start=window.start.strftime("%H:%M") if window.start else None,
        end=window.end.strftime("%H:%M") if window.end else None,
        kind=window.kind,
    )


def _label(moment: datetime) -> str:
    local = moment.astimezone(COMPANY_TZ)
    part = "sáng" if local.hour < 12 else "chiều"
    return f"{part} {WEEKDAYS[local.weekday()]} {local:%d/%m}"


def rank_slots(free_slots: list[dict], windows: list[Window], limit: int = 3) -> list[dict]:
    """Drop slots that clash with busy windows; slots inside available windows go first.

    The picks never overlap and are spread out: one per day first, then wide gaps.
    """
    busy = [w.bounds() for w in windows if w.kind == "unavailable"]
    available = [w.bounds() for w in windows if w.kind == "available"]
    preferred, others = [], []
    for slot in sorted(free_slots, key=lambda item: item["start_at"]):
        start, end = slot["start_at"], slot["end_at"]
        if any(start < b_end and end > b_start for b_start, b_end in busy):
            continue
        if any(a_start <= start and end <= a_end for a_start, a_end in available):
            preferred.append(
                dict(
                    start_at=start,
                    end_at=end,
                    match="preferred",
                    reason=f"Khớp khung rảnh {_label(start)} ứng viên nêu",
                )
            )
        elif available:
            others.append(
                dict(
                    start_at=start,
                    end_at=end,
                    match="fallback",
                    reason="Không còn giờ trống trong khung ứng viên nêu; đây là giờ trống gần nhất"
                    " của người phỏng vấn",
                )
            )
        else:
            others.append(
                dict(
                    start_at=start,
                    end_at=end,
                    match="neutral",
                    reason="Giờ trống sớm nhất của người phỏng vấn, không trùng khung ứng viên bận",
                )
            )
    chosen: list[dict] = []
    for tier in (preferred, others):
        picked = _spread(tier, chosen, limit - len(chosen))
        chosen += sorted(picked, key=lambda item: item["start_at"])
    return chosen


# Khoảng cách tối thiểu (phút) giữa hai slot gợi ý, nới dần khi không đủ slot.
SPREAD_GAPS = (60, 30, 0)


def _gap_minutes(a: dict, b: dict) -> float:
    """Minutes between two slots; negative when they overlap."""
    gap = max(a["start_at"] - b["end_at"], b["start_at"] - a["end_at"])
    return gap.total_seconds() / 60


def _spread(candidates: list[dict], chosen: list[dict], room: int) -> list[dict]:
    """Pick up to `room` slots that never overlap, preferring new days, then wide gaps."""
    picked: list[dict] = []

    def take(accept) -> None:
        for item in candidates:
            if len(picked) >= room:
                return
            taken = chosen + picked
            if item not in picked and accept(item, taken):
                picked.append(item)

    days = lambda taken: {t["start_at"].astimezone(COMPANY_TZ).date() for t in taken}  # noqa: E731
    take(
        lambda item, taken: (
            item["start_at"].astimezone(COMPANY_TZ).date() not in days(taken)
            and all(_gap_minutes(item, t) >= 0 for t in taken)
        )
    )
    for minimum in SPREAD_GAPS:
        take(lambda item, taken, m=minimum: all(_gap_minutes(item, t) >= m for t in taken))
    return picked


logger = logging.getLogger(__name__)

SUGGEST_LIMIT = LimitRule(max_attempts=20, window_seconds=3600)
FALLBACK_SCAN = 12  # giờ trống sớm nhất dùng khi không khớp khung ứng viên nêu
INTERACTIVE_TIMEOUT_SECONDS = 60.0


def _invalid_output() -> AppError:
    return AppError(
        "AI không đọc được yêu cầu đổi lịch. Vui lòng thử lại hoặc chọn giờ thủ công.",
        502,
        "ai_invalid_output",
    )


class RescheduleAssistService:
    """Suggest slots for a pending reschedule request; HR still confirms the change."""

    def __init__(self, session, settings: Settings, google, llm=None) -> None:
        self.session = session
        self.settings = settings
        self.google = google
        self.llm = llm

    async def suggest(self, actor_id, interview_id: int) -> dict:
        row = await repository.interview_row(self.session, interview_id)
        if row is None:
            raise AppError("Không tìm thấy buổi phỏng vấn", 404, "interview_not_found")
        interview, application, candidate, job, interviewer, result = row
        now = clock.utcnow()
        if (
            interview.status != InterviewStatus.RESCHEDULE_REQUESTED
            or not interview.reschedule_note
            or not can_manage(interview, application, result, now)
        ):
            raise AppError(
                "Buổi phỏng vấn không có yêu cầu đổi lịch đang chờ xử lý",
                409,
                "not_reschedule_requested",
            )
        if self.llm is None:
            raise AppError(
                "Chức năng AI chưa được cấu hình. Vui lòng liên hệ quản trị viên.",
                503,
                "ai_not_configured",
            )
        key = limiter_identifier(
            self.settings.require_limiter_secret(), "reschedule-assist-account", str(actor_id)
        )
        decision = await consume(self.session, key, SUGGEST_LIMIT, now)
        await self.session.commit()
        if decision.blocked:
            raise AppError(
                "Bạn đã yêu cầu gợi ý quá nhiều lần. Vui lòng thử lại sau ít phút.",
                status_code=429,
                code="rate_limited",
                headers={"Retry-After": str(decision.retry_after or 60)},
            )

        note = interview.reschedule_note
        scheduler = InterviewScheduler(
            self.session, self.google, self.settings.interview_duration_minutes
        )
        opening, closing, holidays = await scheduler.calendar()
        earliest = await scheduler.earliest(now, holidays)
        today = now.astimezone(COMPANY_TZ).date()
        context = dict(
            note=scrub_pii(
                note, [candidate.full_name, str(candidate.email), candidate.phone or ""]
            ),
            today=today.isoformat(),
            today_weekday=WEEKDAYS[today.weekday()],
            working_hours=dict(start=opening.strftime("%H:%M"), end=closing.strftime("%H:%M")),
            earliest_date=earliest.isoformat(),
            job_title=job.title,
        )
        # Rollback làm hết hạn đối tượng ORM: giữ sẵn các trường scheduler cần.
        interviewer = SimpleNamespace(id=interviewer.id, email=interviewer.email)
        # Không giữ giao dịch mở trong lúc chờ nhà cung cấp AI.
        await self.session.rollback()

        timeout = min(self.settings.llm_timeout_seconds, INTERACTIVE_TIMEOUT_SECONDS)
        try:
            with ai_call_context(CallContext("API", actor_id)):
                parsed = LlmRescheduleParse.model_validate(
                    await self.llm.extract_reschedule(context, timeout=timeout)
                )
        except ScreeningProviderError as exc:
            logger.warning("Reschedule assistant provider failure (%s)", exc.reason.value)
            if exc.reason is ReasonCode.INVALID_AI_OUTPUT:
                raise _invalid_output() from None
            raise AppError(
                "Dịch vụ AI tạm thời không phản hồi. Vui lòng thử lại sau.",
                503,
                "ai_unavailable",
            ) from None
        except ValidationError:
            logger.warning("Reschedule assistant output was invalid")
            raise _invalid_output() from None

        windows = normalize_windows([item.model_dump() for item in parsed.windows], today)
        # Quét giờ trống theo từng ngày ứng viên báo rảnh (không bị giới hạn bởi các ngày
        # sớm hơn), cộng vài giờ trống sớm nhất để làm phương án dự phòng.
        horizon_end = today + timedelta(days=HORIZON_DAYS)
        days = sorted({w.day for w in windows if w.kind == "available" and w.day >= earliest})
        free: dict = {}
        try:
            for day in days:
                for slot in await scheduler.free_slots(interviewer, day, day, now, limit=40):
                    free[slot["start_at"]] = slot
            for slot in await scheduler.free_slots(
                interviewer, earliest, horizon_end, now, limit=FALLBACK_SCAN
            ):
                free.setdefault(slot["start_at"], slot)
        except GoogleWorkspaceError:
            raise AppError(
                "Không truy cập được lịch phỏng vấn", 503, "calendar_unavailable"
            ) from None
        finally:
            await self.session.rollback()
        return dict(
            interview_id=interview_id,
            note=note,
            summary=parsed.summary[:SUMMARY_MAX].strip(),
            message=parsed.message[:MESSAGE_MAX].strip(),
            model=(getattr(self.llm, "model", "") or "")[:100],
            windows=[window_out(window) for window in windows],
            slots=rank_slots(list(free.values()), windows),
        )
