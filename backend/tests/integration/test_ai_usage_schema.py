from decimal import Decimal

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.modules.ai_usage.models import AiPriceRevision, AiUsageCall, AiUsagePolicy
from app.modules.ai_usage.seeds import seed_ai_usage_policy

pytestmark = pytest.mark.database


async def test_seeded_policy_and_empty_history(clean_database, session_factory):
    async with session_factory() as session:
        await seed_ai_usage_policy(session)
        await session.commit()
        policy = await session.get(AiUsagePolicy, 1)
        assert policy.monthly_limit_usd == Decimal("100")
        rates = await session.get(AiPriceRevision, policy.default_price_revision_id)
        assert rates.input_rate == Decimal(".30")
        assert rates.cache_read_rate == Decimal(".006")
        assert rates.output_rate == Decimal("1.20")
        assert (await session.scalars(select(AiUsageCall))).all() == []
        policy.monthly_limit_usd = Decimal("150")
        await session.commit()
        await seed_ai_usage_policy(session)
        await session.commit()
        assert (await session.get(AiUsagePolicy, 1)).monthly_limit_usd == Decimal("150")


@pytest.mark.parametrize("value", ["-1", "NaN", "Infinity"])
async def test_database_rejects_invalid_money(clean_database, session_factory, value):
    async with session_factory() as session:
        await seed_ai_usage_policy(session)
        await session.commit()
        with pytest.raises(DBAPIError):
            await session.execute(
                text("UPDATE ai_usage_policy SET monthly_limit_usd=:value"),
                {"value": Decimal(value)},
            )
            await session.commit()


async def test_additive_schema_keeps_application_data(session_factory, clean_database):
    async with session_factory() as session:
        names = set(
            (
                await session.execute(
                    text(
                        "SELECT column_name FROM information_schema.columns "
                        "WHERE table_name='applications'"
                    )
                )
            ).scalars()
        )
        assert {"candidate_id", "ai_status", "ai_budget_waiting_since"} <= names
        assert (
            await session.execute(
                text(
                    "SELECT count(*) FROM pg_constraint "
                    "WHERE conrelid='ai_budget_periods'::regclass "
                    "AND contype='p'"
                )
            )
        ).scalar() == 1
