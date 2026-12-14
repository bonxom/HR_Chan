"""Worker step: embed consented talent-pool CVs that have no vector yet."""

import logging

from app.core import clock
from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import AiUsageError, CallContext, Operation
from app.modules.talent_pool import repository
from app.modules.talent_pool.search_rules import cv_text

logger = logging.getLogger(__name__)

BATCH_SIZE = 10


async def index_talent_cvs(session_factory, embedder, *, batch: int = BATCH_SIZE) -> int:
    """Embed up to ``batch`` CVs; failures are logged and retried on the next run.

    Only CVs covered by an active consent are embedded, and only from their parsed
    profile (no name or contact details), so revoked or expired candidates never enter
    the search index.
    """
    if embedder is None:
        return 0
    async with session_factory() as session:
        pending = await repository.unindexed_talent_cvs(session, clock.utcnow(), limit=batch)
    indexed = 0
    with ai_call_context(CallContext("WORKER", None)):
        for cv in pending:
            text = cv_text(cv.parsed_data, list(cv.pii))
            if text is None:
                continue
            try:
                vector = await embedder.embed(text, operation=Operation.CV_EMBEDDING)
            except (AiUsageError, ScreeningProviderError) as exc:
                logger.warning("Talent CV embedding skipped: %s", type(exc).__name__)
                # Budget or accounting problems affect every CV; stop this run.
                if isinstance(exc, AiUsageError):
                    break
                continue
            async with session_factory() as session, session.begin():
                if await repository.store_cv_embedding(session, cv.cv_id, vector):
                    indexed += 1
    return indexed
