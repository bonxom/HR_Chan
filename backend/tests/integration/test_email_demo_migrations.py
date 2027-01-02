from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_scoring_migration import upgrade
from test_settings_migration import downgrade

pytestmark = pytest.mark.database


async def test_email_migrations_preserve_legacy_rows_and_allow_rollback(db_engine):
    async with create_async_engine(db_engine.url, poolclass=NullPool).connect() as connection:
        schema = "email_migration_" + uuid4().hex
        await connection.execute(text(f"CREATE SCHEMA {schema}"))
        await connection.execute(text(f"SET LOCAL search_path = {schema}, public"))
        await connection.execute(text("CREATE TABLE email_outbox (id bigint PRIMARY KEY)"))
        await connection.execute(
            text("CREATE TABLE otp_codes (id bigint PRIMARY KEY, code_hash text)")
        )
        await connection.execute(text("INSERT INTO otp_codes VALUES (1, 'legacy')"))
        await connection.run_sync(upgrade, "0022", "0024")
        assert (
            await connection.execute(text("SELECT code_hash, delivery_id FROM otp_codes"))
        ).one() == ("legacy", None)
        first = await connection.scalar(text("SELECT nextval('trainee_alias_number')"))
        second = await connection.scalar(text("SELECT nextval('trainee_alias_number')"))
        assert second == first + 1
        await connection.execute(text("INSERT INTO email_outbox VALUES (10)"))
        await connection.execute(text("UPDATE otp_codes SET delivery_id=10"))
        await connection.execute(text("DELETE FROM email_outbox WHERE id=10"))
        assert await connection.scalar(text("SELECT delivery_id FROM otp_codes")) is None
        await connection.run_sync(downgrade, "0024")
        await connection.run_sync(downgrade, "0023")
        assert await connection.scalar(text("SELECT code_hash FROM otp_codes")) == "legacy"
        await connection.rollback()
