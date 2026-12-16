"""UC2.03 job suggestions inside the apply form, before choosing a posting.

The candidate has already filled in contact details and uploaded a CV: that upload
checked format, size and text, scanned the file with ClamAV and verified CAPTCHA. This
service proves the upload with its capability, then: per-IP limit (committed at once) ->
read the encrypted CV in memory -> merge it with the typed needs -> PII removal (header
lines plus the typed name, email and phone) -> Agent Rewrite -> query embedding ->
pgvector top-K over OPEN postings -> one LLM call explaining the top results.

Any AI, budget or configuration failure, or an unreadable CV without typed needs,
returns the newest open postings instead (``status="fallback"``); internal similarities
and thresholds are never part of the response.
"""

import asyncio
import logging

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.config import Settings
from app.core.exceptions import AppError
from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import AiUsageError, CallContext, Operation
from app.modules.applications.service import ApplicationService
from app.modules.auth.rate_limits import LimitRule, consume
from app.modules.auth.tokens import limiter_identifier
from app.modules.candidates.documents import extract_cv_text
from app.modules.candidates.envelope import unpack
from app.modules.job_matching import repository
from app.modules.job_matching.rules import (
    MIN_SIMILARITY,
    build_query_context,
    explanation_context,
    fit_level,
    normalize_explanations,
    parse_query,
    query_text,
)
from app.modules.job_matching.schemas import MatchIn, MatchItemOut, MatchOut
from app.modules.recruitment.retention import COMPANY_TZ
from app.modules.settings.repository import JOB_SUGGESTION_LIMIT, get_int

logger = logging.getLogger(__name__)

MATCH_LIMIT = LimitRule(max_attempts=20, window_seconds=3600)
SEARCH_K = 10
AI_TIMEOUT_SECONDS = 30.0


class _NoSemanticResult(Exception):
    """Nothing indexed yet, nothing to search with, or AI unavailable."""


def _item(job, **extra) -> MatchItemOut:
    return MatchItemOut(
        job_id=job.id,
        title=job.title,
        department_name=job.department_name,
        work_mode=job.work_mode,
        location=job.location,
        deadline=job.deadline,
        **extra,
    )


class JobMatchService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    async def _consume_quota(self, ip: str) -> None:
        key = limiter_identifier(self.settings.require_limiter_secret(), "job-match-ip", ip)
        decision = await consume(self.session, key, MATCH_LIMIT, clock.utcnow())
        await self.session.commit()
        if decision.blocked:
            raise AppError(
                "Bạn đã tìm việc phù hợp quá nhiều lần trong một giờ. Vui lòng thử lại sau.",
                status_code=429,
                code="rate_limited",
                headers={"Retry-After": str(decision.retry_after or 60)},
            )

    @staticmethod
    async def _read_cv(storage, submission) -> tuple[str | None, list[str]]:
        """CV text and the typed contact details; the file never leaves memory."""
        try:
            data, contact = unpack(await storage.get(submission.cv_storage_key))
            extracted = await asyncio.to_thread(
                extract_cv_text, data, submission.cv_original_name or ""
            )
        except Exception as exc:  # CvRejected, StorageError, EnvelopeFormatError, OSError...
            logger.warning("CV text unavailable for job matching (%s)", type(exc).__name__)
            return None, []
        return extracted.text, [contact.full_name, contact.email, contact.phone]

    async def match(self, payload: MatchIn, *, storage, llm, embedder, client_ip: str) -> MatchOut:
        await self._consume_quota(client_ip)
        submission = await ApplicationService(self.session, self.settings).verified_submission(
            payload.submission_id, payload.submission_token
        )
        needs = " ".join((payload.needs or "").split())
        cv_text, pii = await self._read_cv(storage, submission)
        context = build_query_context(needs, cv_text, pii)
        del cv_text
        today = clock.utcnow().astimezone(COMPANY_TZ).date()
        try:
            return await self._semantic(context, today, llm=llm, embedder=embedder)
        except _NoSemanticResult:
            pass
        except (AiUsageError, ScreeningProviderError, ValueError) as exc:
            logger.warning("Job matching fell back to open jobs: %s", type(exc).__name__)
        return await self._open_jobs(today, "fallback")

    async def _open_jobs(self, today, status: str) -> MatchOut:
        jobs = await repository.newest_open_jobs(self.session, today)
        await self.session.rollback()
        return MatchOut(status=status, items=[_item(job) for job in jobs])

    async def _semantic(self, context: dict, today, *, llm, embedder) -> MatchOut:
        if llm is None or embedder is None or not (context["needs"] or context["cv"]):
            raise _NoSemanticResult
        with ai_call_context(CallContext("PUBLIC", None)):
            query = parse_query(await llm.rewrite_job_query(context, timeout=AI_TIMEOUT_SECONDS))
            vector = await embedder.embed(query_text(query), operation=Operation.QUERY_EMBEDDING)
            found = await repository.semantic_search(self.session, vector, today, k=SEARCH_K)
            if not found:
                await self.session.rollback()
                raise _NoSemanticResult
            limit = await get_int(self.session, JOB_SUGGESTION_LIMIT)
            ranked = [row for row in found if row[1] >= MIN_SIMILARITY][:limit]
            if not ranked:
                return await self._open_jobs(today, "no_match")
            criteria = await repository.criteria_for(
                self.session, [job.current_criteria_set_id for job, _ in ranked]
            )
            # Release the connection before the slow explanation call.
            await self.session.rollback()
            jobs = [
                (job, job.department_name, criteria.get(job.current_criteria_set_id, []))
                for job, _ in ranked
            ]
            refs = [f"J{index}" for index in range(1, len(jobs) + 1)]
            try:
                raw = await llm.explain_job_matches(
                    explanation_context(query, jobs), timeout=AI_TIMEOUT_SECONDS
                )
                explanations = normalize_explanations(raw, refs)
            except (AiUsageError, ScreeningProviderError) as exc:
                logger.warning("Job match explanations unavailable: %s", type(exc).__name__)
                explanations = {}
        items = []
        for ref, (job, similarity) in zip(refs, ranked, strict=True):
            reasons, missing = explanations.get(ref, ([], []))
            items.append(
                _item(
                    job,
                    fit_level=fit_level(similarity),
                    reasons=reasons,
                    missing_requirements=missing,
                )
            )
        return MatchOut(status="ok", items=items)
