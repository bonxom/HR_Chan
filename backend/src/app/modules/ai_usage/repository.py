"""Accounting queries; callers own transactions and policy-period-call lock order."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert

from app.modules.ai_usage.contracts import AiAccountingUnavailable, PriceRates
from app.modules.ai_usage.models import (
    AiBudgetPeriod,
    AiPriceOverride,
    AiPriceRevision,
    AiUsagePolicy,
)
from app.modules.ai_usage.rules import RATE_FIELDS, month_bounds


async def lock_policy(session):
    row = await session.scalar(select(AiUsagePolicy).where(AiUsagePolicy.id == 1).with_for_update())
    if row is None:
        raise AiAccountingUnavailable()
    return row


async def lock_period(session, period_start):
    row = await session.scalar(
        select(AiBudgetPeriod).where(AiBudgetPeriod.period_start == period_start).with_for_update()
    )
    if row is None:
        raise AiAccountingUnavailable()
    return row


async def get_or_create_period(session, now, limit):
    key, start, end = month_bounds(now)
    await session.execute(
        insert(AiBudgetPeriod)
        .values(
            period_start=key,
            starts_at=start,
            ends_at=end,
            limit_usd=limit,
        )
        .on_conflict_do_nothing()
    )
    return await lock_period(session, key)


async def resolve_price(session, provider_key, model):
    override = await session.get(AiPriceOverride, (provider_key, model))
    if override:
        revision_id = override.revision_id
    else:
        policy = await session.get(AiUsagePolicy, 1)
        if policy is None:
            raise AiAccountingUnavailable()
        revision_id = policy.default_price_revision_id
    revision = await session.get(AiPriceRevision, revision_id)
    if revision is None:
        raise AiAccountingUnavailable()
    return revision


def price_values(row):
    return {name: getattr(row, name) for name in RATE_FIELDS}


def rates_from(row):
    return PriceRates(**price_values(row))


def available_usd(period):
    return (
        period.limit_usd
        - period.usage_charged_usd
        - period.provisional_charged_usd
        - period.reserved_usd
    )


async def first_unacknowledged_anomaly(session):
    """Admission remains stopped across rollover until each flagged period is reviewed.

    Mutating callers hold the policy lock, serializing this check with settlement
    and acknowledgment. Reporting callers use their consistent read snapshot.
    """
    return await session.scalar(
        select(AiBudgetPeriod.period_start)
        .where(AiBudgetPeriod.accounting_anomaly.is_(True))
        .order_by(AiBudgetPeriod.period_start)
        .limit(1)
    )
