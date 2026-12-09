"""Bounded CV processing with short, ownership-guarded persistence transactions."""

import asyncio
import hashlib
from datetime import timedelta
from decimal import Decimal

from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import clock
from app.core.config import Settings
from app.integrations.llm.metering import ai_call_context
from app.integrations.llm.screening import ScreeningLLM, ScreeningProviderError
from app.integrations.storage.client import ObjectStorage, StorageError
from app.modules.ai_usage.contracts import AiUsageError, CallContext
from app.modules.applications import screening_repository as repository
from app.modules.applications.models import AiScoreStatus, ApplicationScore, ApplicationStatus
from app.modules.applications.screening_contracts import (
    AiResult,
    CriterionAssessment,
    ParsedCv,
    ParsedProfile,
    ReasonCode,
    Recommendation,
    ScoringContext,
    ScreeningClaim,
    ScreeningValidationError,
)
from app.modules.applications.screening_rules import build_ai_result, canonical_cv_text
from app.modules.candidates.documents import CvRejected, extract_cv_text
from app.modules.candidates.envelope import EnvelopeFormatError, unpack
from app.modules.candidates.models import ScanStatus

ATTEMPT_TIMEOUT_SECONDS = 60
PERSISTENCE_RESERVE_SECONDS = 10
MAX_AI_TEXT_CHARS = 60_000
RETRY_DELAYS_SECONDS = (30, 120)
QUALIFIED_NOTE = "Đạt ngưỡng – cần mời thủ công"
REVIEW_REASONS = frozenset(
    {
        ReasonCode.CRITERIA_INVALID,
        ReasonCode.CRITERIA_UNAVAILABLE,
        ReasonCode.INVALID_AI_OUTPUT,
        ReasonCode.UNVERIFIED_EVIDENCE,
    }
)


def attempt_timeout_seconds(settings: Settings) -> float:
    if settings.llm_timeout_seconds <= 10:
        return ATTEMPT_TIMEOUT_SECONDS
    return 2 * settings.llm_timeout_seconds + PERSISTENCE_RESERVE_SECONDS


class ScreeningService:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        storage: ObjectStorage | None,
        llm: ScreeningLLM | None,
        settings: Settings,
    ):
        self.sessions = session_factory
        self.storage = storage
        self.llm = llm
        self.settings = settings

    async def process(self, claim: ScreeningClaim) -> bool:
        budget = attempt_timeout_seconds(self.settings)
        deadline = asyncio.get_running_loop().time() + budget
        reserve = min(PERSISTENCE_RESERVE_SECONDS, budget / 2)
        try:
            async with asyncio.timeout_at(deadline):
                return await self._process_claim(claim, deadline - reserve)
        except TimeoutError:
            # A cancelled persistence transaction rolls back. Its durable claim
            # stays leased so the normal expiry path can recover this attempt.
            return False

    async def _process_claim(self, claim: ScreeningClaim, processing_deadline: float) -> bool:
        context = None
        cv_id = None
        parsing = False
        try:
            if claim.exhausted:
                raise ScreeningValidationError(ReasonCode.ATTEMPTS_EXHAUSTED)
            async with asyncio.timeout_at(processing_deadline):
                async with self.sessions() as session:
                    _, cv, context = await repository.load_inputs(session, claim)
                cv_id = cv.id
                if self.llm is None:
                    raise ScreeningValidationError(ReasonCode.LLM_NOT_CONFIGURED)
                if self.storage is None or cv.cv_scan_status != ScanStatus.CLEAN:
                    raise ScreeningValidationError(ReasonCode.CV_UNAVAILABLE)
                try:
                    blob = await self.storage.get(cv.cv_storage_key)
                    data, _ = unpack(blob)
                except (StorageError, OSError, EnvelopeFormatError):
                    raise ScreeningValidationError(ReasonCode.CV_UNAVAILABLE) from None
                if hashlib.sha256(data).hexdigest() != cv.cv_sha256:
                    raise ScreeningValidationError(ReasonCode.CV_UNAVAILABLE)
                parsing = True
                try:
                    extracted = await asyncio.to_thread(extract_cv_text, data, cv.cv_original_name)
                except CvRejected:
                    raise ScreeningValidationError(ReasonCode.CV_UNREADABLE) from None
                if extracted.is_truncated or len(extracted.text) > MAX_AI_TEXT_CHARS:
                    raise ScreeningValidationError(ReasonCode.CV_TOO_LONG)
                source = canonical_cv_text(extracted.text)
                cached = repository.cached_profile(cv.parsed_data)
                if cached is None:
                    with ai_call_context(CallContext("WORKER", None)):
                        profile = ParsedCv.model_validate(await self.llm.parse_cv(source))
                    envelope = ParsedProfile(model=self.settings.model or "", profile=profile)
                    async with self.sessions() as session:
                        saved = await repository.save_profile_if_needed(
                            session, cv.id, envelope.model_dump(mode="json")
                        )
                        await session.commit()
                    cached = ParsedProfile.model_validate(saved)
                parsing = False
                with ai_call_context(CallContext("WORKER", None)):
                    assessments = [
                        CriterionAssessment.model_validate(item)
                        for item in await self.llm.score_cv(source, cached.profile, context)
                    ]
                total, result = build_ai_result(
                    context,
                    assessments,
                    source,
                    model=self.settings.model or "",
                    scored_at=clock.utcnow(),
                )
            return await self._complete(claim, context, result=result, total=total)
        except AiUsageError:
            async with self.sessions() as session:
                await repository.pause_for_ai_budget(session, claim, clock.utcnow())
                await session.commit()
            return False
        except ScreeningProviderError as exc:
            if exc.retryable and claim.attempt < repository.MAX_ATTEMPTS:
                return await self._retry(claim)
            reason = ReasonCode.ATTEMPTS_EXHAUSTED if exc.retryable else exc.reason
        except TimeoutError:
            if claim.attempt < repository.MAX_ATTEMPTS:
                return await self._retry(claim)
            reason = ReasonCode.ATTEMPTS_EXHAUSTED
        except ScreeningValidationError as exc:
            reason = exc.reason
        except ValidationError:
            reason = ReasonCode.INVALID_AI_OUTPUT
        if parsing and cv_id is not None:
            async with self.sessions() as session:
                await repository.mark_parse_failed(session, cv_id)
                await session.commit()
        return await self._complete(claim, context, reason=reason)

    async def _retry(self, claim: ScreeningClaim) -> bool:
        async with self.sessions() as session:
            now = clock.utcnow()
            row = await repository.lock_owned_application(session, claim, now)
            if row is None:
                return False
            now = clock.utcnow()
            row.ai_next_attempt_at = now + timedelta(
                seconds=RETRY_DELAYS_SECONDS[claim.attempt - 1]
            )
            row.ai_claim_token = None
            row.ai_claim_expires_at = None
            await session.commit()
        return False

    async def _complete(
        self,
        claim: ScreeningClaim,
        context: ScoringContext | None,
        *,
        result: AiResult | None = None,
        total: Decimal | None = None,
        reason: ReasonCode | None = None,
    ) -> bool:
        async with self.sessions() as session:
            now = clock.utcnow()
            row = await repository.lock_owned_application(session, claim, now)
            if row is None:
                return False
            now = clock.utcnow()
            due = await session.scalar(
                text(
                    "SELECT working_deadline(:at, value::integer) FROM system_settings"
                    " WHERE key = 'hr_review_days'"
                ),
                {"at": now},
            )
            if due is None:
                raise RuntimeError("Missing review deadline setting")
            if result is None:
                result = AiResult(
                    model=self.settings.model or "",
                    scored_at=now,
                    criteria_set_id=row.criteria_set_id,
                    criteria_version_no=context.criteria_version_no if context else None,
                    job_threshold=context.job_threshold if context else None,
                    recommendation=Recommendation.REVIEW_REQUIRED,
                    reason_codes=[reason],
                    criteria=[],
                )
            elif total is not None and reason is None:
                session.add_all(
                    [
                        ApplicationScore(
                            application_id=row.id,
                            criterion_id=item.criterion_id,
                            score=item.score,
                            ai_comment=item.explanation,
                            weight_snapshot=item.weight,
                            meets_mandatory=item.meets_mandatory,
                        )
                        for item in result.criteria
                    ]
                )
                await session.flush()
            row.ai_result = result.model_dump(mode="json")
            row.ai_total_score = total
            row.ai_failure_reason = reason.value if reason is not None else None
            row.ai_status = AiScoreStatus.SCORED
            if reason is not None:
                row.ai_status = (
                    AiScoreStatus.NEEDS_REVIEW if reason in REVIEW_REASONS else AiScoreStatus.FAILED
                )
            if row.hr_note is None:
                row.hr_note = (
                    QUALIFIED_NOTE
                    if reason is None and result.recommendation == Recommendation.INVITE_RECOMMENDED
                    else None
                )
            row.review_due_at = row.review_due_at or due
            row.status = ApplicationStatus.PENDING_HR_REVIEW
            row.version += 1
            row.updated_at = now
            row.ai_claim_token = None
            row.ai_claim_expires_at = None
            row.ai_next_attempt_at = None
            row.ai_budget_waiting_since = None
            await session.commit()
        return True
