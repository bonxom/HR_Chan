from datetime import timedelta
from decimal import Decimal

import pytest
from ai_usage_support import admit, read_period

from app.modules.ai_usage.contracts import TransportStatus
from app.modules.ai_usage.metering import MeteringService
from app.modules.ai_usage.models import AiUsageCall
from app.modules.ai_usage.rules import normalize_usage

pytestmark = pytest.mark.database
USAGE = normalize_usage({"prompt_tokens": 10, "completion_tokens": 2}, writes_are_separate=False)


async def test_usage_settlement_is_idempotent(usage_env):
    meter = MeteringService(usage_env.sessions)
    reservation = await admit(meter, usage_env)
    assert await meter.mark_dispatched(reservation)
    for _ in range(2):
        await meter.settle(
            reservation,
            usage=USAGE,
            transport_status=TransportStatus.SUCCEEDED,
            error_code=None,
            duration_ms=10,
        )
    period = await read_period(usage_env.sessions, reservation.period_start)
    assert period.reserved_usd == 0
    assert period.usage_charged_usd == Decimal(".0000054")


async def test_unknown_dispatch_is_not_free_and_late_usage_replaces_charge(usage_env):
    meter = MeteringService(usage_env.sessions)
    reservation = await admit(meter, usage_env)
    assert await meter.mark_dispatched(reservation)
    for _ in range(2):
        await meter.settle(
            reservation,
            usage=None,
            transport_status=TransportStatus.UNKNOWN,
            error_code="provider_timeout",
            duration_ms=60000,
        )
    period = await read_period(usage_env.sessions, reservation.period_start)
    assert period.reserved_usd == 0
    assert period.provisional_charged_usd == reservation.reserved_usd
    await meter.settle(
        reservation,
        usage=USAGE,
        transport_status=TransportStatus.SUCCEEDED,
        error_code=None,
        duration_ms=60000,
    )
    period = await read_period(usage_env.sessions, reservation.period_start)
    assert period.provisional_charged_usd == 0
    assert period.usage_charged_usd == Decimal(".0000054")


async def test_only_definitively_unsent_can_release(usage_env):
    meter = MeteringService(usage_env.sessions)
    first = await admit(meter, usage_env)
    await meter.release_unsent(first, error_code="dispatch_failed")
    assert not await meter.mark_dispatched(first)
    second = await admit(meter, usage_env)
    assert await meter.mark_dispatched(second)
    await meter.release_unsent(second, error_code="dispatch_failed")
    period = await read_period(usage_env.sessions, second.period_start)
    assert period.reserved_usd == second.reserved_usd


async def test_overbound_usage_records_full_charge_and_stops_admission(usage_env):
    from app.modules.ai_usage.contracts import AiAccountingUnavailable

    meter = MeteringService(usage_env.sessions)
    reservation = await admit(meter, usage_env)
    assert await meter.mark_dispatched(reservation)
    usage = normalize_usage(
        {"prompt_tokens": 10, "completion_tokens": 1000000}, writes_are_separate=False
    )
    await meter.settle(
        reservation,
        usage=usage,
        transport_status=TransportStatus.SUCCEEDED,
        error_code=None,
        duration_ms=10,
    )
    period = await read_period(usage_env.sessions, reservation.period_start)
    assert period.accounting_anomaly
    assert period.usage_charged_usd > reservation.reserved_usd
    with pytest.raises(AiAccountingUnavailable):
        await admit(meter, usage_env)


async def test_previous_month_settles_without_charging_new_month(usage_env, monkeypatch):
    meter = MeteringService(usage_env.sessions)
    reservation = await admit(meter, usage_env)
    assert await meter.mark_dispatched(reservation)
    monkeypatch.setattr("app.core.clock.utcnow", lambda: usage_env.now + timedelta(days=35))
    await meter.settle(
        reservation,
        usage=USAGE,
        transport_status=TransportStatus.SUCCEEDED,
        error_code=None,
        duration_ms=10,
    )
    async with usage_env.sessions() as session:
        assert (
            await session.get(AiUsageCall, reservation.id)
        ).period_start == reservation.period_start


async def test_failed_settlement_leaves_durable_reservation(usage_env):
    from sqlalchemy.exc import SQLAlchemyError

    from app.modules.ai_usage.contracts import AiAccountingUnavailable

    meter = MeteringService(usage_env.sessions)
    reservation = await admit(meter, usage_env)
    assert await meter.mark_dispatched(reservation)

    def broken_sessions():
        raise SQLAlchemyError("database unavailable")

    with pytest.raises(AiAccountingUnavailable):
        await MeteringService(broken_sessions).settle(
            reservation,
            usage=USAGE,
            transport_status=TransportStatus.SUCCEEDED,
            error_code=None,
            duration_ms=10,
        )
    period = await read_period(usage_env.sessions, reservation.period_start)
    assert period.reserved_usd == reservation.reserved_usd


async def test_cancelled_settlement_rolls_back_and_recovery_can_finish(usage_env, monkeypatch):
    import asyncio

    from app.modules.ai_usage import repository

    meter = MeteringService(usage_env.sessions)
    reservation = await admit(meter, usage_env)
    assert await meter.mark_dispatched(reservation)
    original = repository.lock_period

    async def cancel(*args):
        raise asyncio.CancelledError

    monkeypatch.setattr(repository, "lock_period", cancel)
    with pytest.raises(asyncio.CancelledError):
        await meter.settle(
            reservation,
            usage=USAGE,
            transport_status=TransportStatus.SUCCEEDED,
            error_code=None,
            duration_ms=10,
        )
    monkeypatch.setattr(repository, "lock_period", original)
    period = await read_period(usage_env.sessions, reservation.period_start)
    assert period.reserved_usd == reservation.reserved_usd
    assert await meter.recover_expired(usage_env.now + timedelta(minutes=5)) == 1
