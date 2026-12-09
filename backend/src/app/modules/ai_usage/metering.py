"""Durable per-attempt budget admission and accounting transactions."""

import re
from datetime import timedelta
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app.core import clock
from app.modules.ai_usage import repository as repo
from app.modules.ai_usage.contracts import (
    AiAccountingUnavailable,
    AiBudgetDenied,
    AiBudgetUnverifiable,
    ChargeBasis,
    Reservation,
    TransportStatus,
)
from app.modules.ai_usage.models import AiUsageCall
from app.modules.ai_usage.rules import COUNT_FIELDS, calculate_cost, reservation_cost


class MeteringService:
    def __init__(self, sessions, *, provider_key=None, model=None, capability=None):
        self.sessions = sessions
        self.provider_key = provider_key
        self.model = model
        self.capability = capability
        self.capability_loader = None

    async def refresh_capability(self):
        if self.capability_loader is not None:
            self.capability = await self.capability_loader()
        return self.capability

    async def reserve(
        self, *, context, operation, provider_key, provider_alias, model, capability, deadline
    ):
        if not capability.ready:
            raise AiBudgetUnverifiable()
        if (
            context.execution_source not in {"API", "WORKER"}
            or (context.execution_source == "API") != (context.actor_id is not None)
            or not re.fullmatch(r"[a-f0-9]{64}", provider_key)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,199}", model)
            or not 0 < capability.input_ceiling <= 2**31 - 1
            or not 0 < capability.output_cap <= 393216
        ):
            raise AiAccountingUnavailable()
        try:
            await self.recover_expired(clock.utcnow())
            async with self.sessions() as session, session.begin():
                policy = await repo.lock_policy(session)
                now = clock.utcnow()
                if deadline <= now:
                    raise AiAccountingUnavailable()
                period = await repo.get_or_create_period(session, now, policy.monthly_limit_usd)
                price = await repo.resolve_price(session, provider_key, model)
                rates = repo.rates_from(price)
                amount = reservation_cost(capability, rates)
                available = repo.available_usd(period)
                anomaly = await repo.first_unacknowledged_anomaly(session) is not None
                admitted = available > 0 and amount <= available and not anomaly
                call = AiUsageCall(
                    id=uuid4(),
                    period_start=period.period_start,
                    started_at=now,
                    lease_expires_at=deadline + timedelta(seconds=60),
                    operation=operation,
                    execution_source=context.execution_source,
                    actor_id=context.actor_id,
                    provider_key=provider_key,
                    provider_alias="Configured AI provider",
                    requested_model=model,
                    price_revision_id=price.id,
                    **repo.price_values(price),
                    input_ceiling=capability.input_ceiling,
                    output_cap=capability.output_cap,
                    reserved_usd=amount if admitted else 0,
                    transport_status=TransportStatus.RESERVED
                    if admitted
                    else TransportStatus.BLOCKED,
                    charge_basis=ChargeBasis.RESERVED if admitted else ChargeBasis.ZERO,
                    finished_at=None if admitted else now,
                    error_code=None if admitted else "ai_budget_exceeded",
                )
                session.add(call)
                if admitted:
                    period.reserved_usd += amount
                reservation = Reservation(call.id, period.period_start, amount, rates, capability)
            if anomaly:
                raise AiAccountingUnavailable()
            if not admitted:
                raise AiBudgetDenied()
            return reservation
        except SQLAlchemyError:
            raise AiAccountingUnavailable() from None

    async def _lock_call(self, session, reservation):
        await repo.lock_policy(session)
        period = await repo.lock_period(session, reservation.period_start)
        call = await session.scalar(
            select(AiUsageCall)
            .where(
                AiUsageCall.id == reservation.id,
                AiUsageCall.period_start == reservation.period_start,
            )
            .with_for_update()
        )
        if call is None:
            raise AiAccountingUnavailable()
        return period, call

    async def mark_dispatched(self, reservation):
        try:
            async with self.sessions() as session, session.begin():
                _, call = await self._lock_call(session, reservation)
                now = clock.utcnow()
                if (
                    call.transport_status != TransportStatus.RESERVED
                    or call.lease_expires_at <= now
                ):
                    return False
                call.transport_status = TransportStatus.DISPATCHED
                call.dispatched_at = now
            return True
        except SQLAlchemyError:
            raise AiAccountingUnavailable() from None

    @staticmethod
    def _apply_settlement(period, call, *, usage, transport_status, error_code, duration_ms, now):
        if call.charge_basis in {ChargeBasis.USAGE, ChargeBasis.ZERO}:
            return False
        if call.charge_basis == ChargeBasis.PROVISIONAL and usage is None:
            return False
        if call.dispatched_at is None:
            return False
        if call.charge_basis == ChargeBasis.RESERVED:
            period.reserved_usd -= call.reserved_usd
        elif call.charge_basis == ChargeBasis.PROVISIONAL:
            period.provisional_charged_usd -= call.charged_usd
        if usage is None:
            call.charged_usd = call.reserved_usd
            call.charge_basis = ChargeBasis.PROVISIONAL
            period.provisional_charged_usd += call.charged_usd
        else:
            call.charged_usd = calculate_cost(usage, repo.rates_from(call))
            call.charge_basis = ChargeBasis.USAGE
            for name in COUNT_FIELDS:
                setattr(call, name, getattr(usage, name))
            call.cache_detail = usage.cache_detail
            period.usage_charged_usd += call.charged_usd
            if (
                usage.input_tokens > call.input_ceiling
                or usage.output_tokens > call.output_cap
                or call.charged_usd > call.reserved_usd
            ):
                period.accounting_anomaly = True
        call.transport_status = transport_status
        call.finished_at = now
        call.error_code = (
            error_code
            if error_code
            in {
                "provider_timeout",
                "provider_unavailable",
                "provider_rejected",
                "invalid_ai_output",
                "execution_expired",
                "request_cancelled",
            }
            else None
        )
        call.duration_ms = max(0, min(int(duration_ms), 2**63 - 1))
        return True

    async def settle(
        self, reservation, *, usage, transport_status, error_code, duration_ms, reported_model=None
    ):
        if transport_status not in {
            TransportStatus.SUCCEEDED,
            TransportStatus.FAILED,
            TransportStatus.UNKNOWN,
        }:
            raise AiAccountingUnavailable()
        try:
            async with self.sessions() as session, session.begin():
                period, call = await self._lock_call(session, reservation)
                applied = self._apply_settlement(
                    period,
                    call,
                    usage=usage,
                    transport_status=transport_status,
                    error_code=error_code,
                    duration_ms=duration_ms,
                    now=clock.utcnow(),
                )
                if (
                    applied
                    and isinstance(reported_model, str)
                    and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,199}", reported_model)
                ):
                    call.reported_model = reported_model
        except SQLAlchemyError:
            raise AiAccountingUnavailable() from None

    async def release_unsent(self, reservation, *, error_code):
        try:
            async with self.sessions() as session, session.begin():
                period, call = await self._lock_call(session, reservation)
                if (
                    call.transport_status == TransportStatus.RESERVED
                    and call.dispatched_at is None
                    and call.charge_basis == ChargeBasis.RESERVED
                ):
                    period.reserved_usd -= call.reserved_usd
                    call.charge_basis = ChargeBasis.ZERO
                    call.transport_status = TransportStatus.FAILED
                    call.finished_at = clock.utcnow()
                    call.error_code = "dispatch_failed"
        except SQLAlchemyError:
            raise AiAccountingUnavailable() from None

    async def recover_expired(self, now):
        try:
            async with self.sessions() as session:
                due = list(
                    (
                        await session.scalars(
                            select(AiUsageCall)
                            .where(
                                AiUsageCall.charge_basis == ChargeBasis.RESERVED,
                                AiUsageCall.lease_expires_at <= now,
                            )
                            .order_by(AiUsageCall.lease_expires_at, AiUsageCall.id)
                            .limit(100)
                        )
                    ).all()
                )
            recovered = 0
            for item in due:
                # Only identity and original period are needed to reacquire the locks.
                reservation = Reservation(
                    item.id,
                    item.period_start,
                    item.reserved_usd,
                    repo.rates_from(item),
                    self.capability,
                )
                async with self.sessions() as session, session.begin():
                    period, call = await self._lock_call(session, reservation)
                    if call.charge_basis != ChargeBasis.RESERVED or call.lease_expires_at > now:
                        continue
                    if call.dispatched_at is None:
                        period.reserved_usd -= call.reserved_usd
                        call.transport_status = TransportStatus.FAILED
                        call.charge_basis = ChargeBasis.ZERO
                        call.finished_at = now
                        call.error_code = "execution_expired"
                    else:
                        duration = int((now - call.started_at).total_seconds() * 1000)
                        self._apply_settlement(
                            period,
                            call,
                            usage=None,
                            transport_status=TransportStatus.UNKNOWN,
                            error_code="execution_expired",
                            duration_ms=duration,
                            now=now,
                        )
                    recovered += 1
            return recovered
        except SQLAlchemyError:
            raise AiAccountingUnavailable() from None

    async def check_admission(self):
        capability = await self.refresh_capability()
        if capability is None or not capability.ready:
            raise AiBudgetUnverifiable()
        await self.recover_expired(clock.utcnow())
        try:
            async with self.sessions() as session, session.begin():
                policy = await repo.lock_policy(session)
                period = await repo.get_or_create_period(
                    session, clock.utcnow(), policy.monthly_limit_usd
                )
                price = await repo.resolve_price(session, self.provider_key, self.model)
                if await repo.first_unacknowledged_anomaly(session) is not None:
                    raise AiAccountingUnavailable()
                available = repo.available_usd(period)
                if (
                    available <= 0
                    or reservation_cost(capability, repo.rates_from(price)) > available
                ):
                    raise AiBudgetDenied()
        except SQLAlchemyError:
            raise AiAccountingUnavailable() from None

    async def screening_admission_available(self, now):
        from app.modules.ai_usage.contracts import AiUsageError

        try:
            await self.check_admission()
            return True
        except AiUsageError:
            return False
