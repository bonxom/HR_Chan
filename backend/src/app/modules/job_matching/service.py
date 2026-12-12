"""UC2.03 job suggestions for an anonymous candidate.

Order: per-IP limit (committed at once) -> fields -> server-side CAPTCHA -> optional CV
checks (type, size, readable text) -> ClamAV -> PII removal -> Agent Rewrite -> query
embedding -> pgvector top-K over OPEN postings -> one LLM call explaining the top results.

The CV stays in memory and is never stored or logged. Any AI, budget or configuration
failure returns the newest open postings instead (``status="fallback"``); internal
similarities and thresholds are never part of the response.
"""

import asyncio
import logging
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.adapters import field_error, field_errors
from app.core.config import Settings
from app.core.exceptions import AppError
from app.integrations.antivirus.client import ScannerUnavailableError, ScanVerdict
from app.integrations.captcha.client import CaptchaUnavailableError
from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.screening import ScreeningProviderError
from app.modules.ai_usage.contracts import AiUsageError, CallContext, Operation
from app.modules.auth.rate_limits import LimitRule, consume
from app.modules.auth.tokens import limiter_identifier
from app.modules.candidates.documents import MAX_CV_BYTES, CvRejected, extract_cv_text
from app.modules.job_matching import repository
from app.modules.job_matching.rules import (
    MIN_SIMILARITY,
    NEEDS_MAX,
    build_query_context,
    explanation_context,
    fit_level,
    normalize_explanations,
    parse_query,
    query_text,
)
from app.modules.job_matching.schemas import MatchItemOut, MatchOut
from app.modules.recruitment.retention import COMPANY_TZ

logger = logging.getLogger(__name__)

MATCH_LIMIT = LimitRule(max_attempts=10, window_seconds=3600)
SEARCH_K = 10
MAX_RESULTS = 5
AI_TIMEOUT_SECONDS = 30.0


@dataclass(frozen=True)
class MatchForm:
    needs: str | None
    captcha_token: str | None
    filename: str | None
    data: bytes | None


class _NoSemanticResult(Exception):
    """Nothing indexed yet or AI unavailable; answer with open postings."""


def _validate(form: MatchForm) -> tuple[str, str, bytes | None]:
    errors: dict[str, str] = {}
    needs = " ".join((form.needs or "").split())
    has_file = form.data is not None and bool(form.filename)
    if len(needs) > NEEDS_MAX:
        errors["needs"] = f"Nhu cầu tìm việc tối đa {NEEDS_MAX} ký tự."
    elif not needs and not has_file:
        errors["needs"] = "Vui lòng mô tả công việc bạn đang tìm hoặc đính kèm CV."
    if not (form.captcha_token or "").strip():
        errors["captcha_token"] = "Vui lòng hoàn thành CAPTCHA."
    if errors:
        raise field_errors(errors)
    return needs, form.captcha_token.strip(), form.data if has_file else None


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
                "Bạn đã tìm việc quá nhiều lần trong một giờ. Vui lòng thử lại sau.",
                status_code=429,
                code="rate_limited",
                headers={"Retry-After": str(decision.retry_after or 60)},
            )

    async def _verify_captcha(self, captcha, token: str, client_ip: str) -> None:
        try:
            human = await captcha.verify(token, client_ip)
        except CaptchaUnavailableError:
            raise AppError(
                "Không kiểm tra được CAPTCHA lúc này. Vui lòng thử lại.",
                status_code=503,
                code="captcha_unavailable",
            ) from None
        if not human:
            raise field_error(
                "captcha_token", "Xác minh CAPTCHA không thành công. Vui lòng thử lại."
            )

    @staticmethod
    async def _read_cv(data: bytes, filename: str, scanner) -> str:
        if len(data) > MAX_CV_BYTES:
            raise AppError(
                "Tệp CV vượt quá dung lượng tối đa 5 MB.", status_code=413, code="cv_too_large"
            )
        try:
            extracted = await asyncio.to_thread(extract_cv_text, data, filename)
        except CvRejected as rejection:
            if rejection.status_code == 413:
                raise AppError(rejection.message, status_code=413, code="cv_too_large") from None
            if rejection.status_code == 415:
                raise AppError(
                    rejection.message, status_code=415, code="cv_unsupported_type"
                ) from None
            raise field_error("file", rejection.message) from None
        try:
            verdict = await scanner.scan(data)
        except ScannerUnavailableError:
            raise AppError(
                "Không kiểm tra được an toàn tệp lúc này. Vui lòng thử lại.",
                status_code=503,
                code="scanner_unavailable",
            ) from None
        if verdict is not ScanVerdict.CLEAN:
            raise field_error(
                "file", "Tệp CV không an toàn (phát hiện mã độc) nên không được nhận."
            )
        return extracted.text

    async def match(
        self, form: MatchForm, *, scanner, captcha, llm, embedder, client_ip: str
    ) -> MatchOut:
        await self._consume_quota(client_ip)
        needs, token, data = _validate(form)
        await self._verify_captcha(captcha, token, client_ip)
        cv_text = await self._read_cv(data, form.filename or "", scanner) if data else None
        context = build_query_context(needs, cv_text)
        del cv_text, data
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
        if llm is None or embedder is None:
            raise _NoSemanticResult
        with ai_call_context(CallContext("PUBLIC", None)):
            query = parse_query(await llm.rewrite_job_query(context, timeout=AI_TIMEOUT_SECONDS))
            vector = await embedder.embed(query_text(query), operation=Operation.QUERY_EMBEDDING)
            found = await repository.semantic_search(self.session, vector, today, k=SEARCH_K)
            if not found:
                await self.session.rollback()
                raise _NoSemanticResult
            ranked = [row for row in found if row[1] >= MIN_SIMILARITY][:MAX_RESULTS]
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
