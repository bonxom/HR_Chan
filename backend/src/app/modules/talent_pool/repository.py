from datetime import datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.applications.models import Application
from app.modules.candidates.consent_models import TalentPoolConsent
from app.modules.candidates.models import Candidate, CvSubmission
from app.modules.recruitment.models import JobPosting
from app.modules.talent_pool.schemas import TalentPoolFilters

EXPIRING_SOON_WINDOW = timedelta(days=30)


def _base_conditions():
    return (
        TalentPoolConsent.revoked_at.is_(None),
        Candidate.anonymized_at.is_(None),
    )


async def count_by_expiry(session: AsyncSession, now: datetime) -> tuple[int, int, int]:
    soon_cutoff = now + EXPIRING_SOON_WINDOW
    row = (
        await session.execute(
            select(
                func.count().filter(TalentPoolConsent.expires_at > now),
                func.count().filter(
                    (TalentPoolConsent.expires_at > now)
                    & (TalentPoolConsent.expires_at <= soon_cutoff)
                ),
                func.count().filter(TalentPoolConsent.expires_at <= now),
            )
            .select_from(TalentPoolConsent)
            .join(Candidate, Candidate.id == TalentPoolConsent.candidate_id)
            .where(*_base_conditions())
        )
    ).one()
    return int(row[0] or 0), int(row[1] or 0), int(row[2] or 0)


async def list_talent_pool(
    session: AsyncSession, filters: TalentPoolFilters, now: datetime
) -> tuple[list, int]:
    query = (
        select(TalentPoolConsent, Candidate, Application, JobPosting, CvSubmission)
        .join(Candidate, Candidate.id == TalentPoolConsent.candidate_id)
        .outerjoin(Application, Application.id == TalentPoolConsent.application_id)
        .outerjoin(JobPosting, JobPosting.id == Application.job_id)
        .outerjoin(CvSubmission, CvSubmission.id == Application.submission_id)
    )
    conditions = list(_base_conditions())
    if filters.status == "active":
        conditions.append(TalentPoolConsent.expires_at > now)
    elif filters.status == "expiring_soon":
        conditions.append(TalentPoolConsent.expires_at > now)
        conditions.append(TalentPoolConsent.expires_at <= now + EXPIRING_SOON_WINDOW)
    elif filters.status == "expired":
        conditions.append(TalentPoolConsent.expires_at <= now)

    if filters.q and filters.q.strip():
        term = filters.q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        pattern = f"%{term}%"
        conditions.append(
            or_(
                Candidate.full_name.ilike(pattern, escape="\\"),
                Candidate.email.ilike(pattern, escape="\\"),
                Candidate.phone.ilike(pattern, escape="\\"),
                JobPosting.title.ilike(pattern, escape="\\"),
            )
        )

    query = query.where(*conditions)
    total = int(await session.scalar(select(func.count()).select_from(query.subquery())) or 0)

    sort_map = {
        "consented_at": TalentPoolConsent.consented_at,
        "expires_at": TalentPoolConsent.expires_at,
        "full_name": Candidate.full_name,
    }
    column = sort_map[filters.sort]
    ordering = column.asc() if filters.order == "asc" else column.desc()
    rows = (
        await session.execute(
            query.order_by(ordering, TalentPoolConsent.id.desc())
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
    ).all()
    return list(rows), total


async def load_active_consent_cv(
    session: AsyncSession, candidate_id: int, now: datetime
) -> tuple[TalentPoolConsent | None, CvSubmission | None]:
    row = (
        await session.execute(
            select(TalentPoolConsent, CvSubmission)
            .join(Candidate, Candidate.id == TalentPoolConsent.candidate_id)
            .outerjoin(Application, Application.id == TalentPoolConsent.application_id)
            .outerjoin(CvSubmission, CvSubmission.id == Application.submission_id)
            .where(
                TalentPoolConsent.candidate_id == candidate_id,
                TalentPoolConsent.revoked_at.is_(None),
                TalentPoolConsent.expires_at > now,
                Candidate.anonymized_at.is_(None),
            )
        )
    ).one_or_none()
    if row is None:
        return None, None
    consent, cv = row
    if cv is None:
        # Fallback for consents without an application_id (e.g., NO_MATCH_SCREEN).
        cv = await session.scalar(
            select(CvSubmission)
            .where(CvSubmission.candidate_id == candidate_id)
            .order_by(CvSubmission.created_at.desc(), CvSubmission.id.desc())
            .limit(1)
        )
    return consent, cv
