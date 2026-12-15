"""Worker step: embed OPEN postings that have no vector yet (new, edited or re-criteria'd)."""

import logging

from app.core import clock
from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import AiUsageError, CallContext, Operation
from app.modules.job_matching import repository
from app.modules.job_matching.rules import job_text
from app.modules.recruitment.retention import COMPANY_TZ

logger = logging.getLogger(__name__)

BATCH_SIZE = 10


async def index_open_jobs(session_factory, embedder, *, batch: int = BATCH_SIZE) -> int:
    """Embed up to ``batch`` postings; failures are logged and retried on the next run."""
    if embedder is None:
        return 0
    today = clock.utcnow().astimezone(COMPANY_TZ).date()
    async with session_factory() as session:
        jobs = await repository.unindexed_open_jobs(session, today, limit=batch)
        criteria = await repository.criteria_for(
            session, [job.current_criteria_set_id for job in jobs]
        )
    pending = [
        (
            job,
            job_text(
                job,
                job.department_name,
                [name for name, _ in criteria.get(job.current_criteria_set_id, [])],
            ),
        )
        for job in jobs
    ]
    indexed = 0
    with ai_call_context(CallContext("WORKER", None)):
        for job, text in pending:
            try:
                vector = await embedder.embed(text, operation=Operation.JOB_EMBEDDING)
            except (AiUsageError, ScreeningProviderError) as exc:
                logger.warning("Job embedding skipped: %s", type(exc).__name__)
                # Budget or accounting problems affect every posting; stop this run.
                if isinstance(exc, AiUsageError):
                    break
                continue
            async with session_factory() as session, session.begin():
                if await repository.store_embedding(
                    session, job.id, job.version, job.current_criteria_set_id, vector
                ):
                    indexed += 1
    return indexed
