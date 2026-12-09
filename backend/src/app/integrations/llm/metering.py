"""Narrow metering contract and request-local attribution; no HTTP dependencies."""

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from typing import Protocol

from app.modules.ai_usage.contracts import (
    AiAccountingUnavailable,
    CallContext,
    Capability,
    Operation,
    Reservation,
    TransportStatus,
    UsageCounts,
)

_context: ContextVar[CallContext | None] = ContextVar("ai_usage_context", default=None)


def current_ai_call_context() -> CallContext:
    value = _context.get()
    if value is None or value.execution_source not in {"API", "WORKER"}:
        raise AiAccountingUnavailable()
    if (value.execution_source == "API") != (value.actor_id is not None):
        raise AiAccountingUnavailable()
    return value


@contextmanager
def ai_call_context(context: CallContext):
    token = _context.set(context)
    try:
        current_ai_call_context()
        yield context
    finally:
        _context.reset(token)


class Metering(Protocol):
    async def reserve(
        self,
        *,
        context: CallContext,
        operation: Operation,
        provider_key: str,
        provider_alias: str,
        model: str,
        capability: Capability,
        deadline: datetime,
    ) -> Reservation: ...

    async def mark_dispatched(self, reservation: Reservation) -> bool: ...

    async def settle(
        self,
        reservation: Reservation,
        *,
        usage: UsageCounts | None,
        transport_status: TransportStatus,
        error_code: str | None,
        duration_ms: int,
        reported_model: str | None = None,
    ) -> None: ...

    async def release_unsent(self, reservation: Reservation, *, error_code: str) -> None: ...

    async def recover_expired(self, now: datetime) -> int: ...

    async def screening_admission_available(self, now: datetime) -> bool: ...
