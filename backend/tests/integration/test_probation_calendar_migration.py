"""Migration 0022: calendar columns on probation tasks."""

from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_probation_offer import downgrade
from test_scoring_migration import upgrade

pytestmark = pytest.mark.database

COLUMNS = text(
    "SELECT column_name, is_nullable FROM information_schema.columns WHERE table_schema = :s"
    " AND table_name = 'probation_tasks' AND column_name LIKE 'calendar_%' ORDER BY 1"
)
INDEXES = text(
    "SELECT indexname FROM pg_indexes WHERE schemaname = :s"
    " AND indexname LIKE 'ix_probation_tasks_calendar_%' ORDER BY 1"
)


async def test_schema_0022_adds_calendar_columns_and_downgrades(db_engine):
    async with create_async_engine(db_engine.url, poolclass=NullPool).connect() as connection:
        schema = "probation_calendar_" + uuid4().hex
        await connection.execute(text(f"CREATE SCHEMA {schema}"))
        await connection.execute(text(f"SET LOCAL search_path = {schema}, public"))
        await connection.run_sync(upgrade, "base", "0022")
        columns = (await connection.execute(COLUMNS, {"s": schema})).all()
        assert columns == [("calendar_event_id", "YES"), ("calendar_synced_version", "YES")]
        assert (await connection.execute(INDEXES, {"s": schema})).scalars().all() == [
            "ix_probation_tasks_calendar_deleted",
            "ix_probation_tasks_calendar_pending",
        ]

        await connection.run_sync(downgrade, "0022", "0021")
        assert (await connection.execute(COLUMNS, {"s": schema})).all() == []
        assert (await connection.execute(INDEXES, {"s": schema})).all() == []

        await connection.run_sync(upgrade, "0021", "0022")
        assert len((await connection.execute(COLUMNS, {"s": schema})).all()) == 2
        await connection.rollback()
