"""Explicit, idempotent policy seed; never invoked implicitly at startup."""

from uuid import UUID

from sqlalchemy.dialects.postgresql import insert

from app.modules.ai_usage.contracts import DEFAULT_LIMIT, DEFAULT_RATES
from app.modules.ai_usage.models import AiPriceRevision, AiUsagePolicy
from app.modules.ai_usage.rules import RATE_FIELDS

DEFAULT_REVISION_ID = UUID("cfafafef-a433-42c1-b0c9-5640e2771a00")


async def seed_ai_usage_policy(session) -> None:
    await session.execute(
        insert(AiPriceRevision)
        .values(
            id=DEFAULT_REVISION_ID,
            scope="DEFAULT",
            **{name: getattr(DEFAULT_RATES, name) for name in RATE_FIELDS},
        )
        .on_conflict_do_nothing()
    )
    await session.execute(
        insert(AiUsagePolicy)
        .values(
            id=1,
            monthly_limit_usd=DEFAULT_LIMIT,
            default_price_revision_id=DEFAULT_REVISION_ID,
        )
        .on_conflict_do_nothing()
    )
