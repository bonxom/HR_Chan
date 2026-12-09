"""Boundary regressions found by the final independent review."""

from dataclasses import replace
from datetime import timedelta
from decimal import Decimal

import pytest
from ai_usage_support import admit, read_period

from app.modules.ai_usage.contracts import AiAccountingUnavailable, AiBudgetDenied, TransportStatus
from app.modules.ai_usage.metering import MeteringService
from app.modules.ai_usage.models import AiPriceRevision, AiUsagePolicy
from app.modules.ai_usage.reporting import AiUsageReportingService
from app.modules.ai_usage.rules import normalize_usage
from app.modules.ai_usage.schemas import AiAnomalyAcknowledge
from app.modules.ai_usage.service import AiUsageAdminService

pytestmark = pytest.mark.database


def configured_meter(env):
    return MeteringService(
        env.sessions, provider_key=env.provider_key, model=env.model, capability=env.capability
    )


async def test_zero_budget_blocks_even_zero_rate_calls(usage_env):
    async with usage_env.sessions() as session:
        policy = await session.get(AiUsagePolicy, 1)
        policy.monthly_limit_usd = Decimal("0")
        price = await session.get(AiPriceRevision, policy.default_price_revision_id)
        price.input_rate = price.cache_read_rate = price.cache_write_rate = price.output_rate = 0
        await session.commit()
    meter = configured_meter(usage_env)
    with pytest.raises(AiBudgetDenied):
        await admit(meter, usage_env)
    assert not await meter.screening_admission_available(usage_env.now)


async def overbound(meter, reservation):
    await meter.settle(
        reservation,
        usage=normalize_usage(
            {"prompt_tokens": 10, "completion_tokens": 1000000}, writes_are_separate=False
        ),
        transport_status=TransportStatus.SUCCEEDED,
        error_code=None,
        duration_ms=10,
    )


@pytest.mark.parametrize("settles_after_rollover", [False, True])
async def test_unacknowledged_anomaly_blocks_next_month(
    usage_env, monkeypatch, settles_after_rollover
):
    meter = configured_meter(usage_env)
    reservation = await admit(meter, usage_env)
    assert await meter.mark_dispatched(reservation)
    next_env = replace(usage_env, now=usage_env.now + timedelta(days=35))
    if settles_after_rollover:
        monkeypatch.setattr("app.core.clock.utcnow", lambda: next_env.now)
    await overbound(meter, reservation)
    monkeypatch.setattr("app.core.clock.utcnow", lambda: next_env.now)
    with pytest.raises(AiAccountingUnavailable):
        await admit(meter, next_env)


async def test_old_anomaly_is_reported_acknowledged_and_screening_resumes(usage_env, monkeypatch):
    meter = configured_meter(usage_env)
    reservation = await admit(meter, usage_env)
    assert await meter.mark_dispatched(reservation)
    await overbound(meter, reservation)
    next_env = replace(usage_env, now=usage_env.now + timedelta(days=35))
    monkeypatch.setattr("app.core.clock.utcnow", lambda: next_env.now)
    assert not await meter.screening_admission_available(next_env.now)
    reporter = AiUsageReportingService(usage_env.sessions, meter=meter)
    budget = await reporter.budget()
    assert budget.accounting_anomaly and budget.blocked_reason == "accounting_anomaly"
    assert budget.anomaly_period_start == reservation.period_start
    assert budget.period_start != reservation.period_start
    await AiUsageAdminService(usage_env.sessions).acknowledge_anomaly(
        usage_env.admin_id,
        AiAnomalyAcknowledge(period_start=budget.anomaly_period_start, expected_version=1),
        usage_env.capability,
    )
    budget = await reporter.budget()
    assert not budget.accounting_anomaly and budget.anomaly_period_start is None
    assert await meter.screening_admission_available(next_env.now)
    assert (await read_period(usage_env.sessions, reservation.period_start)).usage_charged_usd > 0
    assert await admit(meter, next_env)
