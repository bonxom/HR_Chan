from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Protocol
from uuid import uuid4

from app.core.clock import COMPANY_TZ


@dataclass(frozen=True)
class CalendarEvent:
    event_id: str
    meet_link: str
    provider: str = "fake"
    calendar_id: str = "local"


class GoogleWorkspaceError(Exception):
    pass


class IGoogleWorkspace(Protocol):
    provider: str
    calendar_id: str

    async def free_busy(
        self, emails: list[str], start: datetime, end: datetime
    ) -> list[tuple[datetime, datetime]]: ...
    async def create_event(
        self, email: str, start: datetime, end: datetime, title: str
    ) -> CalendarEvent: ...
    async def update_event(self, event_id: str, start: datetime, end: datetime) -> None: ...
    async def cancel_event(self, event_id: str) -> None: ...
    async def create_all_day_event(
        self, email: str, first_day: date, last_day: date, title: str, description: str
    ) -> str: ...
    async def update_all_day_event(
        self, event_id: str, first_day: date, last_day: date, title: str, description: str
    ) -> None: ...


def all_day_bounds(first_day: date, last_day: date) -> tuple[datetime, datetime]:
    """Company-time midnight of the first day to midnight after the last day."""
    return (
        datetime.combine(first_day, time.min, COMPANY_TZ),
        datetime.combine(last_day + timedelta(days=1), time.min, COMPANY_TZ),
    )


class FakeGoogleWorkspace:
    provider = "fake"
    calendar_id = "local"

    def __init__(self):
        self.busy: dict[str, list[tuple[datetime, datetime]]] = {}
        self.events: dict[str, tuple[str, datetime, datetime]] = {}
        self.cancelled: list[str] = []
        self.fail_create = False
        self.fail_cancel = False
        self.fail_busy = False

    async def free_busy(self, emails, start, end):
        if self.fail_busy:
            raise GoogleWorkspaceError("free_busy_failed")
        intervals = [interval for email in emails for interval in self.busy.get(email, [])]
        intervals += [(a, b) for email, a, b in self.events.values() if email in emails]
        return [(a, b) for a, b in intervals if a < end and b > start]

    async def create_event(self, email, start, end, title):
        if self.fail_create:
            raise GoogleWorkspaceError("create_failed")
        event_id = uuid4().hex
        self.events[event_id] = (email, start, end)
        return CalendarEvent(event_id, "https://meet.google.com/abc-defg-hij")

    async def update_event(self, event_id, start, end):
        email, _, _ = self.events[event_id]
        self.events[event_id] = (email, start, end)

    async def create_all_day_event(self, email, first_day, last_day, title, description):
        if self.fail_create:
            raise GoogleWorkspaceError("create_failed")
        event_id = uuid4().hex
        self.events[event_id] = (email, *all_day_bounds(first_day, last_day))
        return event_id

    async def update_all_day_event(self, event_id, first_day, last_day, title, description):
        if self.fail_create:
            raise GoogleWorkspaceError("update_failed")
        email, _, _ = self.events[event_id]
        self.events[event_id] = (email, *all_day_bounds(first_day, last_day))

    async def cancel_event(self, event_id):
        if self.fail_cancel:
            raise GoogleWorkspaceError("cancel_failed")
        self.events.pop(event_id, None)
        self.cancelled.append(event_id)


class DisabledGoogleWorkspace:
    provider = "disabled"
    calendar_id = ""

    async def free_busy(self, *args, **kwargs):
        raise GoogleWorkspaceError("calendar_not_configured")

    create_event = free_busy
    update_event = free_busy
    cancel_event = free_busy
    create_all_day_event = free_busy
    update_all_day_event = free_busy
