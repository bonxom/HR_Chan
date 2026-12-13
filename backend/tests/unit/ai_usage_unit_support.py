"""Explicit test-only metering fake; never imported by production code."""

from datetime import date
from uuid import uuid4

from app.modules.ai_usage.contracts import DEFAULT_RATES, Reservation


class RecordingMeter:
    def __init__(self, *, deny=None, fail_settle=False, dispatch=True):
        self.events = []
        self.settlements = []
        self.deny = deny
        self.fail_settle = fail_settle
        self.dispatch = dispatch

    async def reserve(self, **kwargs):
        self.events.append(("reserve", kwargs))
        if self.deny:
            raise self.deny
        return Reservation(uuid4(), date(2026, 12, 1), 1, DEFAULT_RATES, kwargs["capability"])

    async def mark_dispatched(self, reservation):
        self.events.append(("dispatch", reservation.id))
        return self.dispatch

    async def settle(self, reservation, **kwargs):
        self.events.append(("settle", reservation.id))
        self.settlements.append(kwargs)
        if self.fail_settle:
            from app.modules.ai_usage.contracts import AiAccountingUnavailable

            raise AiAccountingUnavailable()

    async def release_unsent(self, reservation, *, error_code):
        self.events.append(("release", reservation.id))

    async def recover_expired(self, now):
        return 0

    async def screening_admission_available(self, now):
        return True
