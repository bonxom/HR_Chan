import asyncio
from datetime import timedelta

import pytest
from ai_usage_support import admit, read_period

from app.modules.ai_usage.contracts import TransportStatus
from app.modules.ai_usage.metering import MeteringService
from app.modules.ai_usage.rules import normalize_usage

pytestmark = pytest.mark.database


async def test_recovery_releases_only_unsent_and_is_repeatable(usage_env, monkeypatch):
    meter = MeteringService(usage_env.sessions)
    unsent = await admit(meter, usage_env)
    sent = await admit(meter, usage_env)
    assert await meter.mark_dispatched(sent)
    now = usage_env.now + timedelta(minutes=5)
    monkeypatch.setattr("app.core.clock.utcnow", lambda: now)
    assert await meter.recover_expired(now) == 2
    assert await meter.recover_expired(now) == 0
    assert not await meter.mark_dispatched(unsent)
    period = await read_period(usage_env.sessions, sent.period_start)
    assert period.reserved_usd == 0
    assert period.provisional_charged_usd == sent.reserved_usd


async def test_recovery_racing_known_usage_keeps_one_known_charge(usage_env):
    meter = MeteringService(usage_env.sessions)
    reservation = await admit(meter, usage_env)
    assert await meter.mark_dispatched(reservation)
    usage = normalize_usage(
        {"prompt_tokens": 10, "completion_tokens": 0}, writes_are_separate=False
    )
    await asyncio.gather(
        meter.recover_expired(usage_env.now + timedelta(minutes=5)),
        meter.settle(
            reservation,
            usage=usage,
            transport_status=TransportStatus.SUCCEEDED,
            error_code=None,
            duration_ms=10,
        ),
    )
    period = await read_period(usage_env.sessions, reservation.period_start)
    assert period.provisional_charged_usd == period.reserved_usd == 0
    assert period.usage_charged_usd > 0
