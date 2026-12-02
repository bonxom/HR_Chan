# ruff: noqa: F811 - pytest fixtures imported from test_interview_manage
"""Interviewer month/day schedule used by the HR calendar picker."""

from datetime import UTC, datetime, timedelta

import pytest
from test_interview_manage import (  # noqa: F401 - fixtures
    CURRENT,
    api,
    apply_cleanup,
    google,
    hr,
    managed,
    principal,
    scalar,
    world,
)

from app.modules.accounts.rules import AccountType, EmployeeRole

pytestmark = pytest.mark.database
MONTH = "/interviews/schedule/month"
DAY = "/interviews/schedule/day"


async def email_of(session_factory, account_id):
    return await scalar(session_factory, "SELECT email FROM accounts WHERE id=:i", i=account_id)


def by_date(body):
    return {day["date"]: day for day in body["days"]}


async def test_month_marks_busy_days_and_bookable_days(world, api, google, session_factory):
    await managed(session_factory, world, google)  # Thứ Sáu 04/12 09:00, kèm sự kiện Google
    email = await email_of(session_factory, world["interviewer"])
    busy_start = datetime(2026, 12, 7, 7, tzinfo=UTC)  # Thứ Hai 07/12 14:00 giờ công ty
    google.busy[email] = [(busy_start, busy_start + timedelta(hours=2))]

    response = await api(
        hr(world),
        "GET",
        MONTH,
        params={"interviewer_id": str(world["interviewer"]), "month": "2026-12"},
    )

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert body["month"] == "2026-12" and body["earliest_date"] == "2026-12-03"
    days = by_date(body)
    assert len(days) == 31
    # Sự kiện Google của chính buổi phỏng vấn không bị đếm hai lần.
    assert days["2026-12-04"]["events"] == 1
    assert days["2026-12-07"]["events"] == 1
    assert days["2026-12-03"] == {
        "date": "2026-12-03",
        "working": True,
        "selectable": True,
        "events": 0,
    }
    assert days["2026-12-01"]["selectable"] is False and days["2026-12-01"]["working"] is True
    assert days["2026-12-05"]["working"] is False and days["2026-12-05"]["selectable"] is False


async def test_day_lists_events_and_only_free_slots(world, api, google, session_factory):
    item = await managed(session_factory, world, google)
    response = await api(
        hr(world),
        "GET",
        DAY,
        params={"interviewer_id": str(world["interviewer"]), "date": "2026-12-04"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["selectable"] is True
    (event,) = body["events"]
    assert event["kind"] == "interview" and event["status"] == "CONFIRMED"
    assert event["title"].startswith("Phỏng vấn Nguyễn Văn Ứng Viên – ")
    assert datetime.fromisoformat(event["start_at"]) == CURRENT
    starts = {datetime.fromisoformat(slot["start_at"]).astimezone(UTC) for slot in body["slots"]}
    assert CURRENT not in starts and CURRENT - timedelta(minutes=30) not in starts
    assert CURRENT + timedelta(hours=1) in starts
    assert len(body["slots"]) > 5  # cả ngày, không bị giới hạn 5 như API gợi ý cũ
    assert item["interview"]


async def test_day_before_earliest_has_events_but_no_slots(world, api):
    # world có một buổi lúc 10:00 Thứ Hai 30/11 (trước ngày sớm nhất được đặt).
    response = await api(
        hr(world),
        "GET",
        DAY,
        params={"interviewer_id": str(world["interviewer"]), "date": "2026-11-30"},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["selectable"] is False and body["slots"] == []
    assert len(body["events"]) == 1


@pytest.mark.parametrize(
    ("path", "params"),
    [
        (MONTH, {"month": "2026-13"}),
        (MONTH, {"month": "december"}),
        (DAY, {"date": "2026-12-32"}),
    ],
)
async def test_malformed_input_is_422(world, api, path, params):
    query = {"interviewer_id": str(world["interviewer"]), **params}
    assert (await api(hr(world), "GET", path, params=query)).status_code == 422


async def test_unknown_or_non_interviewer_account_is_404(world, api):
    for account in ("00000000-0000-0000-0000-000000000000", str(world["base"].hr_id)):
        response = await api(
            hr(world), "GET", MONTH, params={"interviewer_id": account, "month": "2026-12"}
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "interviewer_not_found"


async def test_only_hr_may_read_schedules(world, api):
    params = {"interviewer_id": str(world["interviewer"]), "month": "2026-12"}
    interviewer = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    admin = principal(world["interviewer"], account_type=AccountType.ADMIN)
    for who in (interviewer, admin):
        assert (await api(who, "GET", MONTH, params=params)).status_code == 403


async def test_calendar_failure_is_503(world, api, google):
    google.fail_busy = True
    for path, extra in ((MONTH, {"month": "2026-12"}), (DAY, {"date": "2026-12-04"})):
        params = {"interviewer_id": str(world["interviewer"]), **extra}
        response = await api(hr(world), "GET", path, params=params)
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "calendar_unavailable"
