"""Screening SQL. Services own transactions and release locks before AI calls."""

import math
from datetime import datetime, timedelta
from uuid import uuid4

from pydantic import ValidationError
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.config import Settings
from app.modules.applications.models import AiScoreStatus, Application, ApplicationStatus
from app.modules.applications.screening_contracts import (
    CriterionSnapshot,
    ParsedProfile,
    ReasonCode,
    ScoringContext,
    ScreeningClaim,
    ScreeningValidationError,
)
from app.modules.candidates.models import CvSubmission, ParseStatus
from app.modules.recruitment.models import CriteriaSet, Criterion, JobPosting

MAX_ATTEMPTS = 3
CLAIM_LEASE_SECONDS = 180


def claim_lease_seconds(settings: Settings) -> int:
    if settings.llm_timeout_seconds <= 10:
        return CLAIM_LEASE_SECONDS
    return max(CLAIM_LEASE_SECONDS, math.ceil(2 * settings.llm_timeout_seconds + 130))


async def claim_due(
    session: AsyncSession,
    now: datetime,
    *,
    lease_seconds: int = CLAIM_LEASE_SECONDS,
    exclude_ids: set[int] | None = None,
) -> ScreeningClaim | None:
    row = await session.scalar(
        select(Application)
        .where(
            Application.status == ApplicationStatus.SCORING,
            Application.ai_status == AiScoreStatus.PENDING,
            Application.id.not_in(exclude_ids or set()),
            or_(Application.ai_next_attempt_at.is_(None), Application.ai_next_attempt_at <= now),
            or_(Application.ai_claim_token.is_(None), Application.ai_claim_expires_at <= now),
        )
        .order_by(Application.submitted_at, Application.id)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    if row is None:
        return None
    exhausted = row.ai_attempt_count >= MAX_ATTEMPTS
    row.ai_attempt_count = min(row.ai_attempt_count + 1, MAX_ATTEMPTS)
    row.ai_claim_token = uuid4()
    row.ai_claim_expires_at = now + timedelta(seconds=lease_seconds)
    row.ai_budget_waiting_since = None
    await session.flush()
    return ScreeningClaim(
        row.id, row.ai_claim_token, row.ai_attempt_count, row.ai_claim_expires_at, exhausted
    )


async def pause_for_ai_budget(session, claim, now):
    row = await lock_owned_application(session, claim, now)
    if row is None:
        return False
    row.ai_attempt_count = max(0, row.ai_attempt_count - 1)
    row.ai_claim_token = None
    row.ai_claim_expires_at = None
    row.ai_next_attempt_at = None
    row.ai_budget_waiting_since = row.ai_budget_waiting_since or now
    return True


async def mark_budget_waiting(session, now):
    from sqlalchemy import update

    await session.execute(
        update(Application)
        .where(
            Application.status == ApplicationStatus.SCORING,
            Application.ai_status == AiScoreStatus.PENDING,
            Application.ai_budget_waiting_since.is_(None),
            or_(Application.ai_claim_token.is_(None), Application.ai_claim_expires_at <= now),
        )
        .values(ai_budget_waiting_since=now)
    )


async def lock_owned_application(
    session: AsyncSession,
    claim: ScreeningClaim,
    now: datetime,
) -> Application | None:
    row = await session.scalar(
        select(Application)
        .where(
            Application.id == claim.application_id,
            Application.ai_claim_token == claim.token,
            Application.ai_claim_expires_at > now,
            Application.status == ApplicationStatus.SCORING,
            Application.ai_status == AiScoreStatus.PENDING,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is None:
        return None
    current_time = clock.utcnow()
    if row.ai_claim_expires_at is None or row.ai_claim_expires_at <= current_time:
        return None
    return row


async def load_inputs(session: AsyncSession, claim: ScreeningClaim):
    row = await session.get(Application, claim.application_id)
    if row is None:
        raise ScreeningValidationError(ReasonCode.CRITERIA_UNAVAILABLE)
    cv = await session.get(CvSubmission, row.submission_id)
    if cv is None:
        raise ScreeningValidationError(ReasonCode.CV_UNAVAILABLE)
    job = await session.get(JobPosting, row.job_id)
    criteria_set = (
        await session.get(CriteriaSet, row.criteria_set_id) if row.criteria_set_id else None
    )
    if job is None or criteria_set is None or criteria_set.job_id != row.job_id:
        raise ScreeningValidationError(ReasonCode.CRITERIA_UNAVAILABLE)
    criteria = (
        await session.scalars(
            select(Criterion)
            .where(Criterion.criteria_set_id == criteria_set.id)
            .order_by(Criterion.id)
        )
    ).all()
    try:
        context = ScoringContext(
            job_id=job.id,
            job_title=job.title,
            job_description=job.description,
            job_requirements=job.requirements,
            criteria_set_id=criteria_set.id,
            criteria_version_no=criteria_set.version_no,
            job_threshold=criteria_set.auto_invite_threshold,
            criteria=[
                CriterionSnapshot(
                    criterion_id=item.id,
                    name=item.name,
                    description=item.description,
                    weight=item.weight,
                    is_mandatory=item.is_mandatory,
                    min_score=item.min_score,
                )
                for item in criteria
            ],
        )
    except ValidationError:
        raise ScreeningValidationError(ReasonCode.CRITERIA_INVALID) from None
    if not criteria or sum(item.weight for item in criteria) != 100:
        raise ScreeningValidationError(ReasonCode.CRITERIA_INVALID)
    return row, cv, context


def cached_profile(data: object) -> ParsedProfile | None:
    if (
        not isinstance(data, dict)
        or type(data.get("schema_version")) is not int
        or data.get("schema_version") != 1
        or data.get("prompt_version") != "cv-parser-v1"
    ):
        return None
    try:
        return ParsedProfile.model_validate(data)
    except ValidationError:
        return None


async def save_profile_if_needed(
    session: AsyncSession,
    submission_id: int,
    profile: dict,
) -> dict:
    row = await session.scalar(
        select(CvSubmission)
        .where(CvSubmission.id == submission_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    existing = cached_profile(row.parsed_data)
    if existing is not None:
        return existing.model_dump(mode="json")
    validated = ParsedProfile.model_validate(profile)
    row.parsed_data = validated.model_dump(mode="json")
    row.parse_status = ParseStatus.PARSED
    return row.parsed_data


async def mark_parse_failed(session: AsyncSession, submission_id: int) -> None:
    row = await session.scalar(
        select(CvSubmission)
        .where(CvSubmission.id == submission_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if row is not None and cached_profile(row.parsed_data) is None:
        row.parse_status = ParseStatus.FAILED
