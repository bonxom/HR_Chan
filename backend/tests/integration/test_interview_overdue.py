# ruff: noqa: F811 - pytest fixtures imported from other test modules
"""Overdue reschedule requests (BR50) and results (BR52): flags, view and daily digest."""

import asyncio
from datetime import UTC, date, datetime, timedelta

import pytest
from apply_support import insert_account
from sqlalchemy import text
from test_interview_manage import (  # noqa: F401 - fixtures
    api,
    google,
    hr,
    managed,
    outbox,
    submit,
    tokens,
)
from test_interview_results import NOW, apply_cleanup, principal, scalar, world  # noqa: F401

from app.modules.accounts.rules import EmployeeRole

pytestmark = pytest.mark.database
VN = "+07:00"


def at(value):
    """Company-time ISO string → aware UTC datetime."""
    return datetime.fromisoformat(value + VN).astimezone(UTC)


@pytest.fixture(autouse=True)
def response_clock(monkeypatch):
    """Candidate responses read the database clock; follow the test clock instead."""
    from app.core import clock

    async def decision_time(session):
        return clock.utcnow()

    monkeypatch.setattr("app.modules.responses.repository.decision_time", decision_time)


@pytest.fixture
async def holiday(session_factory):
    """Insert company holidays; removed afterwards (the cleanup does not truncate holidays)."""
    added = []

    async def add(value):
        day = date.fromisoformat(value)
        async with session_factory.begin() as session:
            await session.execute(
                text("INSERT INTO holidays(holiday_date, name) VALUES (:d,'Nghỉ')"),
                {"d": day},
            )
        added.append(day)

    yield add
    async with session_factory.begin() as session:
        for day in added:
            await session.execute(text("DELETE FROM holidays WHERE holiday_date = :d"), {"d": day})


def set_now(monkeypatch, moment):
    monkeypatch.setattr("app.core.clock.utcnow", lambda: moment)


async def detail(api, world, interview_id):
    response = await api(hr(world), "GET", f"/interviews/{interview_id}")
    assert response.status_code == 200, response.text
    return response.json()


async def overdue_ids(api, who, path="/interviews"):
    response = await api(who, "GET", path, params={"view": "overdue"})
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["items"]]


async def request_reschedule(api, token):
    response = await submit(api, token, "RESCHEDULE_REQUESTED", note="Xin buổi chiều")
    assert response.status_code == 200, response.text


# ---- reschedule requests ---------------------------------------------------------------


async def test_reschedule_request_overdue_cycle(
    world, api, google, session_factory, tokens, monkeypatch
):
    item = await managed(
        session_factory, world, google, status="SCHEDULED", app_status="INTERVIEW_INVITED"
    )
    await request_reschedule(api, item["token"])  # thứ Hai 11:00 → hạn thứ Ba 17:30

    first = await detail(api, world, item["interview"])
    assert first["reschedule_due_at"] == at("2026-12-01T17:30:00").isoformat()
    assert first["overdue"] is False and first["result_due_at"] is None

    set_now(monkeypatch, at("2026-12-01T17:30:00"))  # đúng hạn: chưa quá hạn
    assert (await detail(api, world, item["interview"]))["overdue"] is False
    set_now(monkeypatch, at("2026-12-02T09:00:00"))
    assert (await detail(api, world, item["interview"]))["overdue"] is True
    assert item["interview"] in await overdue_ids(api, hr(world))

    # HR xếp lại → hết quá hạn; ứng viên xin đổi lần hai → hạn mới.
    response = await api(
        hr(world),
        "POST",
        f"/interviews/{item['interview']}/reschedule",
        json={"start_at": at("2026-12-07T09:00:00").isoformat(), "version": 2},
    )
    assert response.status_code == 200, response.text
    cleared = await detail(api, world, item["interview"])
    assert cleared["overdue"] is False and cleared["reschedule_due_at"] is None
    assert item["interview"] not in await overdue_ids(api, hr(world))

    await request_reschedule(api, tokens[-1])  # thứ Tư 09:00 → hạn thứ Năm 17:30
    second = await detail(api, world, item["interview"])
    assert second["reschedule_due_at"] == at("2026-12-03T17:30:00").isoformat()
    assert second["overdue"] is False


async def test_due_comes_only_from_this_interviews_request(world, api, google, session_factory):
    from app.modules.audit.models import AuditOutcome
    from app.modules.audit.schemas import AuditAction, AuditEventInput
    from app.modules.audit.service import record_event

    bad = await managed(
        session_factory,
        world,
        google,
        status="RESCHEDULE_REQUESTED",
        app_status="INTERVIEW_INVITED",
        link_used=True,
    )
    other = await managed(session_factory, world, google, start=NOW + timedelta(days=6))
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE interviews SET reschedule_note='x' WHERE id=:i"), {"i": bad["interview"]}
        )
        link_of = {}
        for key in (bad, other):
            link_of[key["interview"]] = await session.scalar(
                text("SELECT id FROM response_links WHERE interview_id=:i"),
                {"i": key["interview"]},
            )
        # Hạn hỏng của chính buổi này, và một hạn hợp lệ nhưng thuộc link của buổi khác.
        for link_id, due in (
            (link_of[bad["interview"]], "không-phải-ngày"),
            (link_of[other["interview"]], (NOW - timedelta(days=3)).isoformat()),
        ):
            await record_event(
                session,
                AuditEventInput(
                    action=AuditAction.INTERVIEW_RESCHEDULE_REQUESTED,
                    outcome=AuditOutcome.SUCCESS,
                    target_type="application",
                    target_id=str(bad["application"]),
                    metadata={"changes": {"response_link_id": link_id, "handle_due_at": due}},
                ),
            )

    info = await detail(api, world, bad["interview"])
    assert info["reschedule_due_at"] is None and info["overdue"] is False


# ---- results ---------------------------------------------------------------------------


async def test_result_due_skips_weekend_and_holiday(
    world, api, session_factory, monkeypatch, holiday
):
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE interviews SET start_at=:s, end_at=:e WHERE id=:i"),
            {
                "s": at("2026-11-27T08:00:00"),  # thứ Sáu
                "e": at("2026-11-27T09:00:00"),
                "i": world["interview"],
            },
        )
    assert (await detail(api, world, world["interview"]))["result_due_at"] == at(
        "2026-12-01T17:30:00"
    ).isoformat()
    await holiday("2026-12-01")
    info = await detail(api, world, world["interview"])
    assert info["result_due_at"] == at("2026-12-02T17:30:00").isoformat()
    assert info["overdue"] is False

    set_now(monkeypatch, at("2026-12-02T18:00:00"))
    assert (await detail(api, world, world["interview"]))["overdue"] is True
    mine = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    assert await overdue_ids(api, mine, "/interviews/mine") == [world["interview"]]
    other = principal(world["other"], EmployeeRole.INTERVIEWER)
    assert await overdue_ids(api, other, "/interviews/mine") == []


# ---- digest ----------------------------------------------------------------------------


async def make_overdue(session_factory, world, google):
    """One result-overdue interview of the world interviewer and one overdue request."""
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE interviews SET start_at=:s, end_at=:e WHERE id=:i"),
            {
                "s": at("2026-11-25T09:00:00"),  # thứ Tư → hạn thứ Sáu 17:30
                "e": at("2026-11-25T10:00:00"),
                "i": world["interview"],
            },
        )
    request = await managed(
        session_factory,
        world,
        google,
        status="RESCHEDULE_REQUESTED",
        app_status="INTERVIEW_INVITED",
        link_used=True,
    )
    from app.modules.audit.models import AuditOutcome
    from app.modules.audit.schemas import AuditAction, AuditEventInput
    from app.modules.audit.service import record_event

    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE interviews SET reschedule_note='Chiều' WHERE id=:i"),
            {"i": request["interview"]},
        )
        link_id = await session.scalar(
            text("SELECT id FROM response_links WHERE interview_id=:i"),
            {"i": request["interview"]},
        )
        await record_event(
            session,
            AuditEventInput(
                action=AuditAction.INTERVIEW_RESCHEDULE_REQUESTED,
                outcome=AuditOutcome.SUCCESS,
                target_type="application",
                target_id=str(request["application"]),
                metadata={
                    "changes": {
                        "response_link_id": link_id,
                        "handle_due_at": (NOW - timedelta(days=2)).isoformat(),
                    }
                },
            ),
        )
    return request


async def digests(session_factory):
    async with session_factory() as session:
        rows = await session.execute(
            text(
                "SELECT user_id, body FROM email_outbox"
                " WHERE template_code='INTERVIEW_OVERDUE_DIGEST' ORDER BY id"
            )
        )
        return [tuple(row) for row in rows]


async def test_digest_recipients_and_content(world, google, session_factory, settings):
    from app.modules.interviews.reminders import remind_overdue_interviews

    request = await make_overdue(session_factory, world, google)
    async with session_factory.begin() as session:
        locked_hr = await insert_account(session, roles=["HR"], status="LOCKED")
        both = await insert_account(session, roles=["HR", "INTERVIEWER"])

    sent = await remind_overdue_interviews(session_factory, settings)

    rows = dict(await digests(session_factory))
    hr_body = rows[world["base"].hr_id]
    assert f"Hồ sơ #{world['application']}" in hr_body and "quá hạn nhập kết quả" in hr_body
    assert f"Hồ sơ #{request['application']}" in hr_body and "quá hạn xếp lại lịch" in hr_body
    interviewer_body = rows[world["interviewer"]]
    assert "quá hạn nhập kết quả" in interviewer_body
    assert "xếp lại lịch" not in interviewer_body  # chỉ buổi của mình, chỉ kết quả
    assert locked_hr not in rows and world["other"] not in rows
    assert both in rows  # vừa HR vừa người phỏng vấn: một email HR
    for body in rows.values():
        assert "Nguyễn Văn Ứng Viên" not in body  # không có tên ứng viên
    assert sent == len(rows)

    assert await remind_overdue_interviews(session_factory, settings) == 0  # một bản mỗi ngày
    assert len(await digests(session_factory)) == len(rows)


async def test_two_ticks_enqueue_once(world, google, session_factory, settings):
    from app.modules.interviews.reminders import remind_overdue_interviews

    await make_overdue(session_factory, world, google)
    await asyncio.gather(
        remind_overdue_interviews(session_factory, settings),
        remind_overdue_interviews(session_factory, settings),
    )
    users = [user for user, _ in await digests(session_factory)]
    assert len(users) == len(set(users)) > 0


@pytest.mark.parametrize(
    "moment",
    [
        "2026-12-05T10:00:00",  # thứ Bảy
        "2026-11-30T07:00:00",  # trước giờ mở cửa
        "holiday",
    ],
)
async def test_no_digest_outside_working_time(
    world, google, session_factory, settings, moment, holiday
):
    from app.modules.interviews.reminders import remind_overdue_interviews

    await make_overdue(session_factory, world, google)
    if moment == "holiday":
        await holiday("2026-11-30")
        when = NOW
    else:
        when = at(moment)
    assert await remind_overdue_interviews(session_factory, settings, now=when) == 0
    assert await digests(session_factory) == []


async def test_nothing_overdue_sends_nothing(world, session_factory, settings):
    from app.modules.interviews.reminders import remind_overdue_interviews

    assert await remind_overdue_interviews(session_factory, settings) == 0
    assert await digests(session_factory) == []


async def test_handled_items_are_not_reminded_next_day(world, google, session_factory, settings):
    from app.modules.interviews.reminders import remind_overdue_interviews

    await make_overdue(session_factory, world, google)
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "INSERT INTO interview_results(interview_id,no_show,entered_by) VALUES(:i,true,:u)"
            ),
            {"i": world["interview"], "u": world["interviewer"]},
        )
        await session.execute(
            text("UPDATE interviews SET status='COMPLETED' WHERE id=:i"), {"i": world["interview"]}
        )
    await remind_overdue_interviews(session_factory, settings, now=NOW + timedelta(days=1))
    rows = dict(await digests(session_factory))
    assert world["interviewer"] not in rows
    assert "quá hạn nhập kết quả" not in rows[world["base"].hr_id]


async def result_overdue_for(session_factory, world, interviewer, start="2026-11-25T14:00:00"):
    """A result-overdue interview (started Wednesday, due Friday 17:30) of `interviewer`."""
    from apply_support import insert_application, insert_candidate, insert_submission
    from test_interview_results import insert_interview

    base = world["base"]
    async with session_factory.begin() as session:
        candidate = await insert_candidate(session, email=f"c-{interviewer.hex[:8]}@example.test")
        submission = await insert_submission(session, candidate)
        application = await insert_application(
            session, candidate, base.job_id, submission, status="AWAITING_INTERVIEW_RESULT"
        )
        await insert_interview(session, application, interviewer, base.hr_id, at(start))
    return application


async def test_mine_overdue_only_lists_own_results(world, api, google, session_factory):
    request = await make_overdue(session_factory, world, google)  # yêu cầu đổi lịch cũng của world
    mine = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    ids = await overdue_ids(api, mine, "/interviews/mine")
    assert ids == [world["interview"]] and request["interview"] not in ids
    assert request["interview"] in await overdue_ids(api, hr(world))


async def test_due_ignores_an_event_targeting_another_application(
    world, api, google, session_factory
):
    from app.modules.audit.models import AuditOutcome
    from app.modules.audit.schemas import AuditAction, AuditEventInput
    from app.modules.audit.service import record_event

    first = await managed(
        session_factory,
        world,
        google,
        status="RESCHEDULE_REQUESTED",
        app_status="INTERVIEW_INVITED",
        link_used=True,
    )
    second = await managed(
        session_factory,
        world,
        google,
        status="RESCHEDULE_REQUESTED",
        app_status="INTERVIEW_INVITED",
        link_used=True,
        start=NOW + timedelta(days=6),
    )
    async with session_factory.begin() as session:
        await session.execute(text("UPDATE interviews SET reschedule_note='x'"))
        link_of = {
            item["interview"]: await session.scalar(
                text("SELECT id FROM response_links WHERE interview_id=:i"),
                {"i": item["interview"]},
            )
            for item in (first, second)
        }
        # Sự kiện của hồ sơ thứ nhất nhưng trỏ link của buổi thứ hai, với hạn đã qua.
        await record_event(
            session,
            AuditEventInput(
                action=AuditAction.INTERVIEW_RESCHEDULE_REQUESTED,
                outcome=AuditOutcome.SUCCESS,
                target_type="application",
                target_id=str(first["application"]),
                metadata={
                    "changes": {
                        "response_link_id": link_of[second["interview"]],
                        "handle_due_at": (NOW - timedelta(days=2)).isoformat(),
                    }
                },
            ),
        )
    rows = {i["id"]: i for i in (await api(hr(world), "GET", "/interviews")).json()["items"]}
    assert rows[second["interview"]]["reschedule_due_at"] is None
    assert rows[second["interview"]]["overdue"] is False


async def test_each_interviewer_gets_only_their_own_lines(world, google, session_factory, settings):
    from app.modules.interviews.reminders import remind_overdue_interviews

    await make_overdue(session_factory, world, google)
    others_app = await result_overdue_for(session_factory, world, world["other"])
    async with session_factory.begin() as session:
        disabled = await insert_account(session, roles=["INTERVIEWER"], status="DISABLED")
        both = await insert_account(session, roles=["HR", "INTERVIEWER"])
    disabled_app = await result_overdue_for(session_factory, world, disabled)
    both_app = await result_overdue_for(session_factory, world, both)

    await remind_overdue_interviews(session_factory, settings)

    rows = {}
    for user, body in await digests(session_factory):
        assert user not in rows  # một email mỗi người
        rows[user] = body
    assert f"Hồ sơ #{others_app}" in rows[world["other"]]
    assert f"Hồ sơ #{world['application']}" not in rows[world["other"]]
    assert f"Hồ sơ #{others_app}" not in rows[world["interviewer"]]
    assert disabled not in rows
    # Vừa HR vừa người phỏng vấn: một email HR có mọi buổi, kể cả buổi của mình.
    assert f"Hồ sơ #{both_app}" in rows[both] and f"Hồ sơ #{others_app}" in rows[both]
    assert f"Hồ sơ #{disabled_app}" in rows[world["base"].hr_id]


async def test_second_tick_waits_for_the_first_and_sends_nothing(
    world, google, session_factory, settings
):
    from test_interview_results import wait_for_lock_waiter

    from app.core.interview_scheduler import COMPANY_TZ
    from app.modules.interviews.reminders import remind_overdue_interviews
    from app.modules.notifications.service import NotificationService

    await make_overdue(session_factory, world, google)
    hr_id = world["base"].hr_id
    day = NOW.astimezone(COMPANY_TZ).date()
    async with session_factory() as holder, holder.begin():
        # Lượt chạy thứ nhất: giữ khóa của HR và đã xếp hàng email nhưng chưa commit.
        await holder.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
            {"key": f"interview-digest:{hr_id}:{day}"},
        )
        await NotificationService(settings).enqueue(
            holder,
            template_code="INTERVIEW_OVERDUE_DIGEST",
            to="hr@example.test",
            user_id=hr_id,
            vars={"full_name": "HR", "overdue_count": 1, "overdue_list": "x"},
        )
        await holder.execute(text("UPDATE email_outbox SET created_at=:now"), {"now": NOW})
        task = asyncio.create_task(remind_overdue_interviews(session_factory, settings))
        await wait_for_lock_waiter(session_factory)
    await task
    assert [user for user, _ in await digests(session_factory)].count(hr_id) == 1
