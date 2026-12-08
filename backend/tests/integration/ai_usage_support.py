"""Synthetic fixtures for independent, committed accounting sessions."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from app.modules.ai_usage.contracts import CallContext, Capability, Operation
from app.modules.ai_usage.models import AiBudgetPeriod


@dataclass(frozen=True)
class UsageEnvironment:
    sessions: object
    now: datetime
    admin_id: UUID
    provider_key: str = "a" * 64
    provider_alias: str = "Configured AI provider"
    model: str = "synthetic-model"
    worker_context: CallContext = CallContext("WORKER", None)
    capability: Capability = Capability("deepseek_flash_text", 1048576, 16384, "max_tokens", True)
    initial_version: int = 1


async def admit(meter, env):
    return await meter.reserve(
        context=env.worker_context,
        operation=Operation.CV_PARSE,
        provider_key=env.provider_key,
        provider_alias=env.provider_alias,
        model=env.model,
        capability=env.capability,
        deadline=env.now + timedelta(seconds=60),
    )


async def read_period(sessions, period_start):
    async with sessions() as session:
        row = await session.get(AiBudgetPeriod, period_start)
        session.expunge(row)
        return row
