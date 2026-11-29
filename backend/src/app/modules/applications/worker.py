"""Sequential bounded screening sweeps coordinated through PostgreSQL claims."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import clock
from app.core.config import Settings
from app.integrations.llm.screening import ScreeningLLM
from app.integrations.storage.client import ObjectStorage
from app.modules.applications import screening_repository as repository
from app.modules.applications.screening_service import ScreeningService

logger = logging.getLogger(__name__)


async def screen_due_batch(
    session_factory: async_sessionmaker[AsyncSession],
    storage: ObjectStorage | None,
    llm: ScreeningLLM | None,
    settings: Settings,
    *,
    stopping=None,
) -> int:
    completed = 0
    service = ScreeningService(session_factory, storage, llm, settings)
    lease_seconds = repository.claim_lease_seconds(settings)
    for _ in range(settings.screening_batch_size):
        if stopping is not None and stopping():
            break
        async with session_factory() as session:
            claim = await repository.claim_due(session, clock.utcnow(), lease_seconds=lease_seconds)
            await session.commit()
        if claim is None:
            break
        try:
            completed += await service.process(claim)
        except Exception as exc:
            logger.error("Application screening failed (%s)", type(exc).__name__)
    return completed
