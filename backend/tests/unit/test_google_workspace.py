from datetime import UTC, date, datetime, time, timedelta

import pytest

from app.core.clock import COMPANY_TZ
from app.integrations.google_workspace.client import FakeGoogleWorkspace, GoogleWorkspaceError
from app.integrations.google_workspace.sqlite_fake import SqliteFakeGoogleWorkspace


async def test_fake_event_lifecycle_and_busy_intervals():
    google = FakeGoogleWorkspace()
    start = datetime(2026, 12, 1, 3, tzinfo=UTC)
    end = start + timedelta(hours=1)
    assert await google.free_busy(["iv@example.test"], start, end) == []
    event = await google.create_event("iv@example.test", start, end, "Interview")
    assert event.meet_link.startswith("https://meet.google.com/")
    assert await google.free_busy(["iv@example.test"], start, end) == [(start, end)]
    await google.cancel_event(event.event_id)
    assert await google.free_busy(["iv@example.test"], start, end) == []


DAY_ONE = date(2026, 12, 28)
DAY_THREE = date(2026, 12, 30)


def company_midnight(day):
    return datetime.combine(day, time.min, COMPANY_TZ)


@pytest.mark.parametrize("kind", ["memory", "sqlite"])
async def test_fake_all_day_event_lifecycle(kind, tmp_path):
    google = (
        FakeGoogleWorkspace()
        if kind == "memory"
        else SqliteFakeGoogleWorkspace(tmp_path / "calendar.sqlite3")
    )
    window = (company_midnight(DAY_ONE), company_midnight(DAY_THREE + timedelta(days=1)))
    event_id = await google.create_all_day_event(
        "trainee@example.test", DAY_ONE, DAY_THREE, "Thử việc: API", "Hạn 17:00 30/12"
    )
    assert await google.free_busy(["trainee@example.test"], *window) == [window]

    await google.update_all_day_event(event_id, DAY_THREE, DAY_THREE, "Thử việc: API", "")
    assert await google.free_busy(["trainee@example.test"], *window) == [
        (company_midnight(DAY_THREE), company_midnight(DAY_THREE + timedelta(days=1)))
    ]

    await google.cancel_event(event_id)
    assert await google.free_busy(["trainee@example.test"], *window) == []


async def test_fake_all_day_failure_switch():
    google = FakeGoogleWorkspace()
    google.fail_create = True
    with pytest.raises(GoogleWorkspaceError):
        await google.create_all_day_event("t@example.test", DAY_ONE, DAY_ONE, "x", "")
