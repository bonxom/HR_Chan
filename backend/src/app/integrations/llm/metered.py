"""Shared reserve → dispatch → settle lifecycle for every metered provider request."""

import asyncio
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta

from app.core import clock
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import (
    AiAccountingUnavailable,
    CallContext,
    Capability,
    Operation,
    TransportStatus,
)


async def run_metered[T](
    meter,
    pending: set,
    *,
    context: CallContext,
    operation: Operation,
    provider_key: str,
    model: str,
    capability: Capability,
    duration: float,
    send: Callable[[dict], Awaitable[T]],
) -> T:
    """Reserve budget, send once, and always settle or release the reservation.

    ``send`` receives an accounting dict and fills ``usage``/``reported_model`` when the
    provider reports them. Cleanup runs as a tracked task so cancellation cannot leak it.
    """
    started = time.monotonic()
    reservation = await meter.reserve(
        context=context,
        operation=operation,
        provider_key=provider_key,
        provider_alias="Configured AI provider",
        model=model,
        capability=capability,
        deadline=clock.utcnow() + timedelta(seconds=duration),
    )
    dispatched = False
    accounting = {"usage": None, "reported_model": None}
    status, error = TransportStatus.UNKNOWN, None
    try:
        dispatched = await meter.mark_dispatched(reservation)
        if not dispatched:
            raise AiAccountingUnavailable()
        result = await send(accounting)
        status = TransportStatus.SUCCEEDED
        return result
    except ScreeningProviderError as exc:
        status, error = TransportStatus.FAILED, exc.reason.value
        raise
    except asyncio.CancelledError:
        error = "request_cancelled"
        raise
    finally:
        if dispatched:
            cleanup = meter.settle(
                reservation,
                usage=accounting["usage"],
                transport_status=status,
                error_code=error,
                reported_model=accounting["reported_model"],
                duration_ms=int((time.monotonic() - started) * 1000),
            )
        else:
            cleanup = meter.release_unsent(reservation, error_code="dispatch_failed")
        task = asyncio.create_task(asyncio.wait_for(cleanup, timeout=5))
        pending.add(task)

        def finished(task):
            pending.discard(task)
            if not task.cancelled():
                task.exception()

        task.add_done_callback(finished)
        try:
            await asyncio.shield(task)
        except TimeoutError:
            raise AiAccountingUnavailable() from None
