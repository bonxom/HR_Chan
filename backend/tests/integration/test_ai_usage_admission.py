from dataclasses import replace
from decimal import Decimal

import pytest
from ai_usage_support import admit, read_period
from sqlalchemy import select

from app.modules.ai_usage.contracts import AiBudgetDenied, AiBudgetUnverifiable
from app.modules.ai_usage.metering import MeteringService
from app.modules.ai_usage.models import AiUsageCall, AiUsagePolicy

pytestmark = pytest.mark.database


async def test_reserves_before_dispatch_and_only_dispatches_once(usage_env):
    meter = MeteringService(usage_env.sessions)
    reservation = await admit(meter, usage_env)
    period = await read_period(usage_env.sessions, reservation.period_start)
    assert period.reserved_usd == reservation.reserved_usd == Decimal(".3342336")
    assert await meter.mark_dispatched(reservation)
    assert not await meter.mark_dispatched(reservation)


async def test_unknown_model_uses_default_price(usage_env):
    reservation = await admit(
        MeteringService(usage_env.sessions), replace(usage_env, model="another-model")
    )
    assert reservation.rates.input_rate == Decimal(".30")


async def test_denial_is_persisted_without_dispatch(usage_env):
    async with usage_env.sessions() as session:
        policy = await session.get(AiUsagePolicy, 1)
        policy.monthly_limit_usd = Decimal("0")
        await session.commit()
    with pytest.raises(AiBudgetDenied):
        await admit(MeteringService(usage_env.sessions), usage_env)
    async with usage_env.sessions() as session:
        call = (await session.scalars(select(AiUsageCall))).one()
        assert call.transport_status == "BLOCKED"
        assert call.dispatched_at is None
        assert call.charged_usd == 0


async def test_unverified_bounds_prevent_reservation(usage_env):
    env = replace(usage_env, capability=replace(usage_env.capability, ready=False))
    with pytest.raises(AiBudgetUnverifiable):
        await admit(MeteringService(env.sessions), env)


async def test_missing_policy_fails_closed(usage_env):
    from sqlalchemy import delete

    from app.modules.ai_usage.contracts import AiAccountingUnavailable

    async with usage_env.sessions() as session:
        await session.execute(delete(AiUsagePolicy))
        await session.commit()
    with pytest.raises(AiAccountingUnavailable):
        await admit(MeteringService(usage_env.sessions), usage_env)
