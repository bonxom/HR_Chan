"""Interviewer month/day schedule for the HR calendar picker (read-only).

Events are the interviewer's active interviews plus Google busy blocks. A busy block
with exactly the same start and end as one of the interviews is that interview's own
calendar event and is not shown twice. Free slots come from ``InterviewScheduler``, so
the picker offers exactly what the invite/reschedule endpoints will accept.
"""

import calendar
import uuid
from datetime import date, datetime, time, timedelta
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select

from app.core import clock
from app.core.exceptions import AppError
from app.core.interview_scheduler import ACTIVE, COMPANY_TZ, InterviewScheduler
from app.integrations.google_workspace.client import GoogleWorkspaceError
from app.modules.accounts.models import Account
from app.modules.accounts.rules import EmployeeRole
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.interviews.models import Interview, InterviewStatus
from app.modules.recruitment.models import JobPosting

DAY_SLOT_LIMIT = 40


class ScheduleDayOut(BaseModel):
    date: date
    working: bool
    selectable: bool
    events: int


class ScheduleMonthOut(BaseModel):
    month: str
    earliest_date: date
    days: list[ScheduleDayOut]


class ScheduleEventOut(BaseModel):
    start_at: datetime
    end_at: datetime
    kind: Literal["interview", "busy"]
    title: str
    status: str | None


class ScheduleSlotOut(BaseModel):
    start_at: datetime
    end_at: datetime


class ScheduleDetailOut(BaseModel):
    date: date
    working: bool
    selectable: bool
    events: list[ScheduleEventOut]
    slots: list[ScheduleSlotOut]


def _local_midnight(day: date) -> datetime:
    return datetime.combine(day, time.min, COMPANY_TZ)


def _local_day(moment: datetime) -> date:
    return moment.astimezone(COMPANY_TZ).date()


class InterviewScheduleService:
    def __init__(self, session, settings, google) -> None:
        self.session = session
        self.settings = settings
        self.google = google
        self.scheduler = InterviewScheduler(session, google)

    async def _interviewer(self, interviewer_id: uuid.UUID) -> Account:
        account = await self.session.get(Account, interviewer_id)
        if account is None or EmployeeRole.INTERVIEWER.value not in (account.roles or []):
            raise AppError("Không tìm thấy người phỏng vấn", 404, "interviewer_not_found")
        return account

    async def _events(self, interviewer: Account, start: datetime, end: datetime) -> list[dict]:
        rows = (
            await self.session.execute(
                select(Interview, Candidate, JobPosting)
                .join(Application, Application.id == Interview.application_id)
                .join(Candidate, Candidate.id == Application.candidate_id)
                .join(JobPosting, JobPosting.id == Application.job_id)
                .where(
                    Interview.interviewer_id == interviewer.id,
                    Interview.status.in_(ACTIVE),
                    Interview.start_at < end,
                    Interview.end_at > start,
                )
                .order_by(Interview.start_at)
            )
        ).all()
        events = [
            dict(
                start_at=interview.start_at,
                end_at=interview.end_at,
                kind="interview",
                title=f"Phỏng vấn {candidate.full_name} – {job.title}",
                status=InterviewStatus(interview.status).value,
            )
            for interview, candidate, job in rows
        ]
        own = {(event["start_at"], event["end_at"]) for event in events}
        try:
            busy = await self.google.free_busy(
                [str(interviewer.id) if self.google.provider == "google" else interviewer.email],
                start,
                end,
            )
        except GoogleWorkspaceError:
            raise AppError(
                "Không truy cập được lịch phỏng vấn", 503, "calendar_unavailable"
            ) from None
        for busy_start, busy_end in busy:
            if (busy_start, busy_end) in own or not (busy_start < end and busy_end > start):
                continue
            events.append(
                dict(
                    start_at=busy_start,
                    end_at=busy_end,
                    kind="busy",
                    title="Bận (lịch chung của đơn vị tổ chức)",
                    status=None,
                )
            )
        events.sort(key=lambda event: event["start_at"])
        return events

    async def _flags(self, now):
        _, _, holidays = await self.scheduler.calendar()
        earliest = await self.scheduler.earliest(now, holidays)

        def flags(day: date) -> tuple[bool, bool]:
            working = day.weekday() < 5 and day not in holidays
            return working, working and day >= earliest

        return earliest, flags

    async def month(self, interviewer_id: uuid.UUID, year: int, month: int) -> dict:
        interviewer = await self._interviewer(interviewer_id)
        now = clock.utcnow()
        earliest, flags = await self._flags(now)
        first = date(year, month, 1)
        last = date(year, month, calendar.monthrange(year, month)[1])
        events = await self._events(
            interviewer, _local_midnight(first), _local_midnight(last + timedelta(days=1))
        )
        counts: dict[date, int] = {}
        for event in events:
            day = _local_day(event["start_at"])
            counts[day] = counts.get(day, 0) + 1
        days = []
        for offset in range((last - first).days + 1):
            day = first + timedelta(days=offset)
            working, selectable = flags(day)
            days.append(
                dict(date=day, working=working, selectable=selectable, events=counts.get(day, 0))
            )
        return dict(month=f"{year:04d}-{month:02d}", earliest_date=earliest, days=days)

    async def day(self, interviewer_id: uuid.UUID, day: date) -> dict:
        interviewer = await self._interviewer(interviewer_id)
        now = clock.utcnow()
        _, flags = await self._flags(now)
        working, selectable = flags(day)
        events = await self._events(
            interviewer, _local_midnight(day), _local_midnight(day + timedelta(days=1))
        )
        slots = []
        if selectable:
            try:
                slots = await self.scheduler.free_slots(
                    interviewer, day, day, now, limit=DAY_SLOT_LIMIT
                )
            except GoogleWorkspaceError:
                raise AppError(
                    "Không truy cập được lịch phỏng vấn", 503, "calendar_unavailable"
                ) from None
        return dict(date=day, working=working, selectable=selectable, events=events, slots=slots)
