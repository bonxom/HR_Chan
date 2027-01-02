import pytest
from sqlalchemy import text

from app.db.reconcile_local_migrations import reconcile

pytestmark = pytest.mark.database


async def test_reconciliation_refuses_wrong_database_and_published_chain(db_engine):
    async with db_engine.connect() as conn:
        name = await conn.scalar(text("select current_database()"))
        before = await conn.scalar(text("select version_num from alembic_version"))
    with pytest.raises(ValueError, match="identity mismatch"):
        await reconcile(db_engine.url, name + "_incorrect", apply=True)
    with pytest.raises(ValueError, match="unpublished local migration chain"):
        await reconcile(db_engine.url, name, apply=True)
    async with db_engine.connect() as conn:
        assert await conn.scalar(text("select version_num from alembic_version")) == before
