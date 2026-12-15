"""Agent tìm kiếm ngữ nghĩa trong Kho ứng viên tiềm năng (HR only).

HR describes the wanted candidate or picks an OPEN posting. Flow: per-account limit
(committed at once) -> PII scrub of the typed request -> Agent Rewrite (normalized
criteria) -> query embedding -> pgvector top-K over CVs whose talent-pool consent is
still active -> one LLM call explaining the matches. The explanation agent sees labels
(A, B, ...) and parsed profiles only, never names or contact details. Similarities and
thresholds stay internal; the request text is never logged or audited.
"""

import logging
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.config import Settings
from app.core.exceptions import AppError
from app.core.pii import scrub_pii
from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import AiUsageError, CallContext, Operation
from app.modules.applications.screening_contracts import ReasonCode
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.auth.rate_limits import LimitRule, consume
from app.modules.auth.tokens import limiter_identifier
from app.modules.job_matching import repository as jobs
from app.modules.job_matching.rules import MIN_SIMILARITY, fit_level, job_text
from app.modules.talent_pool import repository
from app.modules.talent_pool.schemas import (
    TalentCriteriaOut,
    TalentMatchOut,
    TalentSearchIn,
    TalentSearchOut,
)
from app.modules.talent_pool.search_rules import (
    normalize_talent_explanations,
    parse_talent_query,
    profile_summary,
    talent_query_text,
)

logger = logging.getLogger(__name__)

SEARCH_LIMIT = LimitRule(max_attempts=20, window_seconds=3600)
SEARCH_K = 20
MAX_RESULTS = 10
AI_TIMEOUT_SECONDS = 45.0


def _ai_unavailable() -> AppError:
    return AppError(
        "Dịch vụ AI tạm thời không phản hồi. Vui lòng thử lại sau.", 503, "ai_unavailable"
    )


def _invalid_output() -> AppError:
    return AppError(
        "AI không hiểu được yêu cầu tìm kiếm. Vui lòng diễn đạt lại và thử lại.",
        502,
        "ai_invalid_output",
    )


class TalentSearchService:
    def __init__(self, session: AsyncSession, settings: Settings) -> None:
        self.session = session
        self.settings = settings

    async def _consume_quota(self, actor_id: UUID) -> None:
        key = limiter_identifier(
            self.settings.require_limiter_secret(), "talent-search-account", str(actor_id)
        )
        decision = await consume(self.session, key, SEARCH_LIMIT, clock.utcnow())
        await self.session.commit()
        if decision.blocked:
            raise AppError(
                "Bạn đã tìm kiếm quá nhiều lần. Vui lòng thử lại sau ít phút.",
                status_code=429,
                code="rate_limited",
                headers={"Retry-After": str(decision.retry_after or 60)},
            )

    async def _context(self, payload: TalentSearchIn) -> dict:
        if payload.job_id is None:
            return {"request": scrub_pii(payload.query or "", []), "job": None}
        job = await jobs.open_job(self.session, payload.job_id)
        if job is None:
            raise AppError("Không tìm thấy tin tuyển dụng đang mở", 404, "job_not_found")
        criteria = await jobs.criteria_for(self.session, [job.current_criteria_set_id])
        names = [name for name, _ in criteria.get(job.current_criteria_set_id, [])]
        return {"request": None, "job": job_text(job, job.department_name, names)}

    async def search(
        self, actor_id: UUID, payload: TalentSearchIn, *, llm, embedder
    ) -> TalentSearchOut:
        if llm is None or embedder is None:
            raise AppError(
                "Chức năng tìm kiếm bằng AI chưa được cấu hình. Vui lòng liên hệ quản trị viên.",
                503,
                "ai_not_configured",
            )
        await self._consume_quota(actor_id)
        context = await self._context(payload)
        # Không giữ giao dịch mở trong lúc chờ nhà cung cấp AI.
        await self.session.rollback()

        with ai_call_context(CallContext("API", actor_id)):
            try:
                query = parse_talent_query(
                    await llm.rewrite_talent_query(context, timeout=AI_TIMEOUT_SECONDS)
                )
                vector = await embedder.embed(
                    talent_query_text(query), operation=Operation.QUERY_EMBEDDING
                )
            except ValueError:
                logger.warning("Talent search rewrite output was invalid")
                raise _invalid_output() from None
            except ScreeningProviderError as exc:
                logger.warning("Talent search provider failure (%s)", exc.reason.value)
                if exc.reason is ReasonCode.INVALID_AI_OUTPUT:
                    raise _invalid_output() from None
                raise _ai_unavailable() from None
            criteria = TalentCriteriaOut(
                roles=query.roles, skills=query.skills, experience_years=query.experience_years
            )
            now = clock.utcnow()
            found = await repository.semantic_search_talent(self.session, vector, now, k=SEARCH_K)
            indexed = bool(found) or await repository.has_indexed_talent(self.session, now)
            await self.session.rollback()
            ranked = [row for row in found if row.similarity >= MIN_SIMILARITY][:MAX_RESULTS]
            refs = [chr(ord("A") + index) for index in range(len(ranked))]
            explanations = {}
            if ranked:
                explain_context = {
                    "criteria": query.model_dump(mode="json", exclude={"search_text"}),
                    "candidates": [
                        {
                            "ref": ref,
                            "profile": profile_summary(
                                row.parsed_data, [row.full_name, row.email, row.phone]
                            ),
                        }
                        for ref, row in zip(refs, ranked, strict=True)
                    ],
                }
                try:
                    raw = await llm.explain_talent_matches(
                        explain_context, timeout=AI_TIMEOUT_SECONDS
                    )
                    explanations = normalize_talent_explanations(raw, refs)
                except (AiUsageError, ScreeningProviderError) as exc:
                    logger.warning("Talent match explanations unavailable: %s", type(exc).__name__)

        items = []
        for ref, row in zip(refs, ranked, strict=True):
            matched, reasons, gaps = explanations.get(ref, ([], [], []))
            items.append(
                TalentMatchOut(
                    candidate_id=row.candidate_id,
                    full_name=row.full_name,
                    email=row.email,
                    phone=row.phone,
                    last_job_title=row.last_job_title,
                    last_applied_at=row.last_applied_at,
                    expires_at=row.expires_at,
                    cv_original_name=row.cv_original_name,
                    cv_mime_type=row.cv_mime_type,
                    fit_level=fit_level(row.similarity),
                    matched_skills=matched,
                    reasons=reasons,
                    gaps=gaps,
                )
            )
        metadata = {"result_count": len(items)}
        if payload.job_id is not None:
            metadata["job_id"] = payload.job_id
        await record_event(
            self.session,
            AuditEventInput(
                action=AuditAction.TALENT_POOL_SEARCHED,
                outcome=AuditOutcome.SUCCESS,
                actor_id=actor_id,
                target_type="talent_pool",
                metadata=metadata,
            ),
        )
        await self.session.commit()
        return TalentSearchOut(indexed=indexed, criteria=criteria, items=items)
