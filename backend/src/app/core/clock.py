"""Single source of server time so tests can inject a controlled clock."""

from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

COMPANY_TZ = ZoneInfo("Asia/Ho_Chi_Minh")


def utcnow() -> datetime:
    return datetime.now(UTC)


def company_today(now: datetime | None = None) -> date:
    return (now or utcnow()).astimezone(COMPANY_TZ).date()
