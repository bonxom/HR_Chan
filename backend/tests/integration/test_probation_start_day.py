"""Start day of probation tasks: migration 0020 and the create/edit rules."""

from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from apply_support import (
    apply_cleanup,
    insert_account,
    insert_application,
    insert_candidate,
    insert_department,
    insert_draft_job,
    insert_submission,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_probation_offer import downgrade
from test_probation_tasks import (
    COMPANY_TZ_OFFSET,
    MANAGER,
    api,
    as_manager,
    create_task,
    due,
    task_body,
    world,
)
from test_scoring_migration import upgrade

__all__ = ["api", "apply_cleanup", "world"]
pytestmark = pytest.mark.database


def company_today():
    return (datetime.now(UTC) + COMPANY_TZ_OFFSET).date()


async def test_schema_0020_backfills_start_day_and_downgrades(db_engine):
    async with create_async_engine(db_engine.url, poolclass=NullPool).connect() as connection:
        schema = "probation_start_" + uuid4().hex
        await connection.execute(text(f"CREATE SCHEMA {schema}"))
        await connection.execute(text(f"SET LOCAL search_path = {schema}, public"))
        await connection.run_sync(upgrade, "base", "0019")
        department = await insert_department(connection)
        manager = await insert_account(connection, roles=["DEPT_MANAGER"])
        trainee = await insert_account(connection, roles=["PROBATION"])
        job = await insert_draft_job(connection, created_by=manager)
        candidate = await insert_candidate(connection)
        submission = await insert_submission(connection, candidate)
        application = await insert_application(
            connection, candidate, job, submission, status="ON_PROBATION"
        )
        probation = await connection.scalar(
            text(
                "INSERT INTO probations (application_id, trainee_id, manager_id, department_id,"
                " start_date, end_date) VALUES (:a, :t, :m, :d, :s, :e) RETURNING id"
            ),
            {
                "a": application,
                "t": trainee,
                "m": manager,
                "d": department,
                "s": date(2026, 12, 14),
                "e": date(2027, 2, 12),
            },
        )
        insert = text(
            "INSERT INTO probation_tasks (probation_id, title, due_at, created_by, created_at)"
            " VALUES (:p, :t, :d, :m, :c) RETURNING id"
        )
        # 20:00 UTC là 03:00 hôm sau theo giờ công ty.
        normal = await connection.scalar(
            insert,
            {
                "p": probation,
                "t": "Bình thường",
                "d": datetime(2026, 12, 20, 10, tzinfo=UTC),
                "m": manager,
                "c": datetime(2026, 12, 15, 20, tzinfo=UTC),
            },
        )
        early_due = await connection.scalar(
            insert,
            {
                "p": probation,
                "t": "Hạn trước ngày tạo",
                "d": datetime(2026, 12, 14, 10, tzinfo=UTC),
                "m": manager,
                "c": datetime(2026, 12, 18, 3, tzinfo=UTC),
            },
        )

        await connection.run_sync(upgrade, "0019", "0020")
        starts = dict(
            (await connection.execute(text("SELECT id, starts_on FROM probation_tasks"))).all()
        )
        assert starts == {normal: date(2026, 12, 16), early_due: date(2026, 12, 14)}
        fresh = await connection.scalar(
            text(
                "INSERT INTO probation_tasks (probation_id, title, due_at, created_by)"
                " VALUES (:p, 'Mới', now() + interval '3 days', :m) RETURNING starts_on"
            ),
            {"p": probation, "m": manager},
        )
        assert fresh == company_today()

        await connection.run_sync(downgrade, "0020", "0019")
        assert (
            await connection.scalar(
                text(
                    "SELECT count(*) FROM information_schema.columns WHERE table_schema = :s"
                    " AND table_name = 'probation_tasks' AND column_name = 'starts_on'"
                ),
                {"s": schema},
            )
            == 0
        )
        await connection.rollback()


async def test_task_start_day_defaults_to_today_and_is_validated(api, world):
    task = await create_task(api, world)
    assert task["starts_on"] == company_today().isoformat()

    later = (company_today() + timedelta(days=2)).isoformat()
    task = await create_task(api, world, starts_on=later, due_at=due(days=5))
    assert task["starts_on"] == later

    path = f"{MANAGER}/probations/{world['probation']}/tasks"
    for starts_on, due_at in (
        ((company_today() - timedelta(days=1)).isoformat(), due(days=5)),
        ((company_today() + timedelta(days=6)).isoformat(), due(days=5)),
    ):
        response = await api(
            as_manager(world),
            "POST",
            path,
            json=task_body(starts_on=starts_on, due_at=due_at),
        )
        assert response.status_code == 422, (starts_on, response.text)
        assert response.json()["error"]["code"] == "invalid_task"


async def test_editing_keeps_or_changes_the_start_day(api, world, session_factory):
    task = await create_task(api, world)
    path = f"{MANAGER}/probation-tasks/{task['id']}"
    # Giả lập task đã bắt đầu từ trước: sửa nội dung không bị chặn vì ngày bắt đầu đã qua.
    async with session_factory() as session:
        await session.execute(
            text("UPDATE probation_tasks SET starts_on = :d WHERE id = :t"),
            {"d": company_today() - timedelta(days=3), "t": task["id"]},
        )
        await session.commit()
    past = (company_today() - timedelta(days=3)).isoformat()

    edited = await api(
        as_manager(world),
        "PATCH",
        path,
        json=task_body(title="Sửa tiêu đề", version=task["version"]),
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["starts_on"] == past

    kept = await api(
        as_manager(world),
        "PATCH",
        path,
        json=task_body(starts_on=past, version=edited.json()["version"]),
    )
    assert kept.status_code == 200, kept.text

    moved_back = await api(
        as_manager(world),
        "PATCH",
        path,
        json=task_body(
            starts_on=(company_today() - timedelta(days=4)).isoformat(),
            version=kept.json()["version"],
        ),
    )
    assert moved_back.status_code == 422

    tomorrow = (company_today() + timedelta(days=1)).isoformat()
    moved = await api(
        as_manager(world),
        "PATCH",
        path,
        json=task_body(starts_on=tomorrow, version=kept.json()["version"]),
    )
    assert moved.status_code == 200, moved.text
    assert moved.json()["starts_on"] == tomorrow
