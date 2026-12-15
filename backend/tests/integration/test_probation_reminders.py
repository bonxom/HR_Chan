"""Probation round D2: auto-lock after a failed probation (BR44) and daily reminders
(BR60 manager/HR, BR62 trainee, NFR43). Dates are fixed in January 2027:
Fri 08, Sat 09, Mon 11, Thu 14 (probation end), Fri 15."""

from datetime import UTC, date, datetime, timedelta

import pytest
from apply_support import apply_cleanup, insert_account, outbox_rows
from sqlalchemy import text
from test_probation_tasks import make_world

__all__ = ["apply_cleanup"]
pytestmark = pytest.mark.database

END = date(2027, 1, 14)
START = END - timedelta(days=60)
REMINDER = "PROBATION_CONCLUSION_REMINDER"
OVERDUE = "PROBATION_CONCLUSION_OVERDUE"
DUE = "PROBATION_TASK_DUE_REMINDER"


def at(value):
    """Company-time ISO string → aware UTC datetime."""
    return datetime.fromisoformat(value + "+07:00").astimezone(UTC)


@pytest.fixture
async def holiday(session_factory):
    added = []

    async def add(day):
        async with session_factory.begin() as session:
            await session.execute(
                text("INSERT INTO holidays(holiday_date, name) VALUES (:d,'Nghỉ')"), {"d": day}
            )
        added.append(day)

    yield add
    async with session_factory.begin() as session:
        for day in added:
            await session.execute(text("DELETE FROM holidays WHERE holiday_date = :d"), {"d": day})


async def run(session_factory, settings, moment):
    from app.modules.probation.reminders import send_probation_reminders

    return await send_probation_reminders(session_factory, settings, now=at(moment))


async def lock(session_factory, moment):
    from app.modules.probation.account_service import lock_failed_after_end

    return await lock_failed_after_end(session_factory, now=at(moment))


async def emails(session_factory, code):
    return await outbox_rows(session_factory, code)


async def email_of(session_factory, account_id):
    async with session_factory() as session:
        return await session.scalar(
            text("SELECT email FROM accounts WHERE id=:a"), {"a": account_id}
        )


async def add_task(session_factory, world, title, due_at, *, submitted=False, deleted=False):
    async with session_factory.begin() as session:
        task = await session.scalar(
            text(
                "INSERT INTO probation_tasks (probation_id, title, due_at, created_by,"
                " deleted_at, delete_reason) VALUES (:p, :t, :d, :m, :da, :dr) RETURNING id"
            ),
            {
                "p": world["probation"],
                "t": title,
                "d": at(due_at),
                "m": world["manager"],
                "da": datetime.now(UTC) if deleted else None,
                "dr": "Giao nhầm" if deleted else None,
            },
        )
        if submitted:
            await session.execute(
                text(
                    "INSERT INTO task_submissions (task_id, content_link) VALUES (:t, 'https://x')"
                ),
                {"t": task},
            )
    return task


# ---- auto-lock (BR44) ------------------------------------------------------------------


async def account_status(session_factory, account_id):
    async with session_factory() as session:
        return await session.scalar(
            text("SELECT status::text FROM accounts WHERE id=:a"), {"a": account_id}
        )


async def test_failed_trainee_is_locked_after_the_end_date(apply_cleanup, session_factory):
    failed = await make_world(session_factory, start=START, days=60, status="FAILED")
    passed = await make_world(session_factory, start=START, days=60, status="PASSED")
    ongoing = await make_world(session_factory, start=START, days=60)

    assert await lock(session_factory, "2027-01-14T23:00:00") == 0  # still the end date
    assert await account_status(session_factory, failed["trainee"]) == "ACTIVE"

    assert await lock(session_factory, "2027-01-15T00:05:00") == 1
    assert await account_status(session_factory, failed["trainee"]) == "LOCKED"
    assert await account_status(session_factory, passed["trainee"]) == "ACTIVE"
    assert await account_status(session_factory, ongoing["trainee"]) == "ACTIVE"
    async with session_factory() as session:
        event = (
            await session.execute(
                text(
                    "SELECT actor_id, metadata FROM audit_events"
                    " WHERE action='account.locked' AND target_id=:t"
                ),
                {"t": str(failed["trainee"])},
            )
        ).one()
    assert event.actor_id is None
    assert event.metadata["reason"] == "Không đạt thử việc"
    assert await lock(session_factory, "2027-01-16T10:00:00") == 0  # idempotent


# ---- reminders (BR60, BR62, NFR43) -------------------------------------------------------


async def test_manager_reminded_from_three_working_days_before_end(
    apply_cleanup, session_factory, settings
):
    world = await make_world(session_factory, start=START, days=60)
    await run(session_factory, settings, "2027-01-08T09:00:00")  # Fri: 4 working days before
    assert await emails(session_factory, REMINDER) == []

    await run(session_factory, settings, "2027-01-11T09:00:00")  # Mon: 3 working days before
    [mail] = await emails(session_factory, REMINDER)
    assert mail.to_email == await email_of(session_factory, world["manager"])
    assert "Lê Thử Việc" in mail.body and "14/01/2027" in mail.body
    assert "/app/manager" in mail.body
    assert await emails(session_factory, OVERDUE) == []

    await run(session_factory, settings, "2027-01-11T15:00:00")  # same day: no duplicate
    assert len(await emails(session_factory, REMINDER)) == 1


async def test_holiday_moves_the_manager_window_earlier(
    apply_cleanup, session_factory, settings, holiday
):
    await make_world(session_factory, start=START, days=60)
    await holiday(date(2027, 1, 11))
    await run(session_factory, settings, "2027-01-08T09:00:00")  # Fri is now 3 working days before
    assert len(await emails(session_factory, REMINDER)) == 1
    await run(session_factory, settings, "2027-01-11T09:00:00")  # holiday: nothing runs
    assert len(await emails(session_factory, REMINDER)) == 1


async def test_hr_reminded_only_after_the_end_date(apply_cleanup, session_factory, settings):
    world = await make_world(session_factory, start=START, days=60)
    await run(session_factory, settings, "2027-01-14T09:00:00")
    assert await emails(session_factory, OVERDUE) == []

    await run(session_factory, settings, "2027-01-15T09:00:00")
    [hr_mail] = await emails(session_factory, OVERDUE)
    assert hr_mail.to_email == await email_of(session_factory, world["hr"])
    assert "Lê Thử Việc" in hr_mail.body and "Trần Quản Lý" in hr_mail.body
    manager_mails = await emails(session_factory, REMINDER)
    assert len(manager_mails) == 2  # Thu and Fri, still reminded after the end
    assert "quá hạn" in manager_mails[-1].body


async def test_trainee_reminded_one_working_day_before_due(
    apply_cleanup, session_factory, settings
):
    world = await make_world(session_factory, start=START, days=60)
    await add_task(session_factory, world, "Task thứ Hai", "2027-01-11T17:00:00")
    await add_task(session_factory, world, "Task đã nộp", "2027-01-11T10:00:00", submitted=True)
    await add_task(session_factory, world, "Task đã xóa", "2027-01-11T10:00:00", deleted=True)
    await add_task(session_factory, world, "Task thứ Ba", "2027-01-12T10:00:00")

    await run(session_factory, settings, "2027-01-07T09:00:00")  # Thu: Mon is 2 working days off
    assert await emails(session_factory, DUE) == []

    await run(session_factory, settings, "2027-01-08T09:00:00")  # Fri → Monday tasks
    [mail] = await emails(session_factory, DUE)
    assert mail.to_email == world["trainee_email"]
    assert "Task thứ Hai" in mail.body and "11/01/2027 17:00" in mail.body
    for absent in ("Task đã nộp", "Task đã xóa", "Task thứ Ba"):
        assert absent not in mail.body
    await run(session_factory, settings, "2027-01-08T16:00:00")
    assert len(await emails(session_factory, DUE)) == 1


async def test_nothing_on_weekends_holidays_or_before_working_hours(
    apply_cleanup, session_factory, settings, holiday
):
    await make_world(session_factory, start=START, days=60)
    await holiday(date(2027, 1, 13))
    for moment in ("2027-01-16T09:00:00", "2027-01-13T09:00:00", "2027-01-12T07:30:00"):
        await run(session_factory, settings, moment)
    for code in (REMINDER, OVERDUE, DUE):
        assert await emails(session_factory, code) == []


async def test_concluded_probations_and_inactive_recipients_are_skipped(
    apply_cleanup, session_factory, settings
):
    await make_world(session_factory, start=START, days=60, status="PASSED")
    locked = await make_world(session_factory, start=START, days=60)
    await add_task(session_factory, locked, "Task", "2027-01-18T10:00:00")
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE accounts SET status='LOCKED' WHERE id IN (:m, :t)"),
            {"m": locked["manager"], "t": locked["trainee"]},
        )
        # HR of both worlds are active; make them inactive too so nothing is sent.
        await session.execute(text("UPDATE accounts SET status='LOCKED' WHERE 'HR' = ANY(roles)"))
        await insert_account(session, roles=["INTERVIEWER"])
    await run(session_factory, settings, "2027-01-15T09:00:00")
    for code in (REMINDER, OVERDUE, DUE):
        assert await emails(session_factory, code) == []
