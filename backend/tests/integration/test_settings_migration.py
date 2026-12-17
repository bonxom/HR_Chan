"""Migration 0018: six settings rows, kept when edited, removed exactly on downgrade."""

from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_scoring_migration import upgrade

from app.core.exceptions import AppError
from app.db.base import Base
from app.modules.settings import repository

pytestmark = pytest.mark.database

# key: (default, min, max)
NEW_ROWS = {
    "interview_duration_minutes": (60, 15, 180),
    "interview_gap_days": (1, 1, 5),
    "otp_ttl_minutes": (5, 1, 15),
    "submission_ttl_hours": (24, 1, 72),
    "session_idle_minutes": (30, 5, 120),
    "job_suggestion_limit": (5, 1, 10),
}


def downgrade(connection, revision):
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[2] / "alembic"))
    script = ScriptDirectory.from_config(config).get_revision(revision)
    context = MigrationContext.configure(connection, opts={"target_metadata": Base.metadata})
    with Operations.context(context):
        script.module.downgrade()


async def settings_rows(connection) -> dict:
    rows = await connection.execute(
        text("SELECT key, value, default_value, min_value, max_value, unit FROM system_settings")
    )
    return {row.key: row for row in rows}


async def test_settings_migration_up_down_up_keeps_edited_values(db_engine):
    async with create_async_engine(db_engine.url, poolclass=NullPool).connect() as connection:
        schema = "settings_migration_" + uuid4().hex
        await connection.execute(text(f"CREATE SCHEMA {schema}"))
        await connection.execute(text(f"SET LOCAL search_path = {schema}, public"))
        await connection.run_sync(upgrade, "base", "0017")
        # Giá trị đã có sẵn trước khi nâng cấp không bị ghi đè.
        await connection.execute(
            text(
                "INSERT INTO system_settings(key,value,default_value,min_value,max_value)"
                " VALUES ('otp_ttl_minutes',9,5,1,15)"
            )
        )
        await connection.execute(
            text("UPDATE system_settings SET value=3 WHERE key='hr_review_days'")
        )
        before = set(await settings_rows(connection)) - {"otp_ttl_minutes"}

        await connection.run_sync(upgrade, "0017", "0018")
        rows = await settings_rows(connection)
        assert set(rows) == before | set(NEW_ROWS)
        for key, (default, low, high) in NEW_ROWS.items():
            row = rows[key]
            assert (row.default_value, row.min_value, row.max_value) == (default, low, high)
            assert row.value == (9 if key == "otp_ttl_minutes" else default)
        assert rows["interview_duration_minutes"].unit == "phút"

        await connection.run_sync(downgrade, "0018")
        rows = await settings_rows(connection)
        assert set(rows) == before
        assert rows["hr_review_days"].value == 3

        await connection.run_sync(upgrade, "0017", "0018")
        rows = await settings_rows(connection)
        assert set(rows) == before | set(NEW_ROWS)
        assert rows["otp_ttl_minutes"].value == 5
        assert rows["hr_review_days"].value == 3


async def test_get_int_reads_the_current_value_and_fails_closed_when_missing(
    clean_database, session_factory
):
    async with session_factory() as session:
        assert await repository.get_int(session, repository.RESPONSE_DEADLINE_DAYS) == 2
        async with session_factory.begin() as other:
            await other.execute(
                text("UPDATE system_settings SET value=4 WHERE key='response_deadline_days'")
            )
        # Không cache: cùng một session đọc thấy giá trị vừa đổi ở nơi khác.
        assert await repository.get_int(session, repository.RESPONSE_DEADLINE_DAYS) == 4
        with pytest.raises(AppError) as error:
            await repository.get_int(session, "missing_key")
    assert error.value.status_code == 503
    assert error.value.code == "configuration_error"
