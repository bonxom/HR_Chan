"""Upgrade the populated application schema without replacing business records."""

from uuid import uuid4

import pytest
from apply_support import (
    insert_account,
    insert_application,
    insert_candidate,
    insert_criteria_set,
    insert_draft_job,
    insert_submission,
)
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_scoring_migration import upgrade


async def test_0007_preserves_existing_application_rows(db_engine):
    async with create_async_engine(db_engine.url, poolclass=NullPool).connect() as connection:
        schema = "interview_migration_" + uuid4().hex
        await connection.execute(text(f"CREATE SCHEMA {schema}"))
        await connection.execute(text(f"SET LOCAL search_path = {schema}, public"))
        await connection.run_sync(upgrade, "base", "0006")
        actor = await insert_account(connection)
        job = await insert_draft_job(connection, created_by=actor)
        criteria_set = await insert_criteria_set(connection, job_id=job, created_by=actor)
        candidate = await insert_candidate(connection)
        submission = await insert_submission(connection, candidate)
        application = await insert_application(
            connection, candidate, job, submission, criteria_set_id=criteria_set
        )
        before = (
            await connection.execute(
                text("SELECT * FROM applications WHERE id=:id"), {"id": application}
            )
        ).one()
        await connection.run_sync(upgrade, "0006", "0007")
        after = (
            await connection.execute(
                text("SELECT * FROM applications WHERE id=:id"), {"id": application}
            )
        ).one()
        assert before == after
        assert await connection.scalar(text("SELECT count(*) FROM interviews")) == 0
        assert await connection.scalar(text("SELECT count(*) FROM response_links")) == 0
        assert (
            await connection.scalar(
                text("SELECT count(*) FROM accounts WHERE id=:id"), {"id": actor}
            )
            == 1
        )


def downgrade_to(connection, target):
    from pathlib import Path

    from alembic.config import Config
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[2] / "alembic"))
    scripts = ScriptDirectory.from_config(config)
    context = MigrationContext.configure(connection)
    with Operations.context(context):
        for revision in scripts.iterate_revisions("0009", target):
            if revision.revision != target:
                revision.module.downgrade()


async def test_0009_interview_results_constraints_and_downgrade(db_engine):
    async with create_async_engine(db_engine.url, poolclass=NullPool).connect() as connection:
        schema = "interview_results_" + uuid4().hex
        await connection.execute(text(f"CREATE SCHEMA {schema}"))
        await connection.execute(text(f"SET LOCAL search_path = {schema}, public"))
        await connection.run_sync(upgrade, "base", "talent_pool_submission")
        actor = await insert_account(connection, roles=["HR"])
        job = await insert_draft_job(connection, created_by=actor)
        candidate = await insert_candidate(connection)
        submission = await insert_submission(connection, candidate)
        application = await insert_application(connection, candidate, job, submission)
        interview = await connection.scalar(
            text(
                "INSERT INTO interviews (application_id, interviewer_id, start_at, end_at,"
                " status, auto_scheduled, created_by) VALUES (:a, :i, now(),"
                " now() + interval '1 hour', 'CONFIRMED', false, :i) RETURNING id"
            ),
            {"a": application, "i": actor},
        )
        await connection.run_sync(upgrade, "talent_pool_submission", "0009")
        insert = text(
            "INSERT INTO interview_results (interview_id, result, no_show, comment, entered_by)"
            " VALUES (:id, CAST(:result AS pass_fail), :no_show, :comment, :by)"
        )
        values = {"id": interview, "by": actor, "comment": None}
        for bad in (
            {"result": None, "no_show": False},  # result required unless no-show
            {"result": "PASS", "no_show": True},  # no-show has no result
            {"result": "PASS", "no_show": False, "comment": "x" * 2001},
        ):
            with pytest.raises(IntegrityError):
                async with connection.begin_nested():
                    await connection.execute(insert, {**values, **bad})
        await connection.execute(insert, {**values, "result": "FAIL", "no_show": False})
        with pytest.raises(IntegrityError):  # one result per interview
            async with connection.begin_nested():
                await connection.execute(insert, {**values, "result": "PASS", "no_show": False})

        await connection.run_sync(downgrade_to, "talent_pool_submission")
        # Ghi rõ schema tạm: schema public của DB test đã ở 0009.
        assert (
            await connection.scalar(text(f"SELECT to_regclass('{schema}.interview_results')"))
            is None
        )
        assert await connection.scalar(text(f"SELECT to_regtype('{schema}.pass_fail')")) is None
