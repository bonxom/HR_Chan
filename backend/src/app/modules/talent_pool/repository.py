from dataclasses import dataclass, replace
from datetime import datetime, timedelta

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.applications.models import Application
from app.modules.candidates.consent_models import TalentPoolConsent
from app.modules.candidates.models import Candidate, CvSubmission, ParseStatus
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


# ---- Semantic search -------------------------------------------------------------


@dataclass(frozen=True)
class IndexableCv:
    """A consented CV still without a vector; plain values outlive the session."""

    cv_id: int
    parsed_data: dict | None
    pii: tuple[str, ...]


@dataclass(frozen=True)
class TalentRow:
    candidate_id: int
    full_name: str
    email: str
    phone: str
    expires_at: datetime
    cv_original_name: str | None
    cv_mime_type: str | None
    parsed_data: dict | None
    similarity: float
    last_job_title: str | None = None
    last_applied_at: datetime | None = None


def _active_consent(now: datetime):
    return (
        *_base_conditions(),
        TalentPoolConsent.expires_at > now,
    )


def _consent_cv_id():
    """The CV a consent covers: its application's CV, else the candidate's newest CV."""
    newest = (
        select(CvSubmission.id)
        .where(CvSubmission.candidate_id == TalentPoolConsent.candidate_id)
        .order_by(CvSubmission.created_at.desc(), CvSubmission.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    return func.coalesce(Application.submission_id, newest)


async def unindexed_talent_cvs(
    session: AsyncSession, now: datetime, *, limit: int
) -> list[IndexableCv]:
    covered = (
        select(_consent_cv_id())
        .select_from(TalentPoolConsent)
        .join(Candidate, Candidate.id == TalentPoolConsent.candidate_id)
        .outerjoin(Application, Application.id == TalentPoolConsent.application_id)
        .where(*_active_consent(now))
    )
    rows = await session.execute(
        select(
            CvSubmission.id,
            CvSubmission.parsed_data,
            Candidate.full_name,
            Candidate.email,
            Candidate.phone,
        )
        .join(Candidate, Candidate.id == CvSubmission.candidate_id)
        .where(
            CvSubmission.id.in_(covered),
            CvSubmission.parse_status == ParseStatus.PARSED,
            CvSubmission.embedding.is_(None),
        )
        .order_by(CvSubmission.id)
        .limit(limit)
    )
    return [
        IndexableCv(cv_id, parsed, (name or "", str(email or ""), phone or ""))
        for cv_id, parsed, name, email, phone in rows
    ]


async def store_cv_embedding(session: AsyncSession, cv_id: int, vector: list[float]) -> bool:
    """Write once; a vector that appeared meanwhile is kept."""
    result = await session.execute(
        update(CvSubmission)
        .where(CvSubmission.id == cv_id, CvSubmission.embedding.is_(None))
        .values(embedding=vector)
    )
    return result.rowcount == 1


async def has_indexed_talent(session: AsyncSession, now: datetime) -> bool:
    found = await session.scalar(
        select(CvSubmission.id)
        .join(TalentPoolConsent, TalentPoolConsent.candidate_id == CvSubmission.candidate_id)
        .join(Candidate, Candidate.id == CvSubmission.candidate_id)
        .where(*_active_consent(now), CvSubmission.embedding.is_not(None))
        .limit(1)
    )
    return found is not None


async def semantic_search_talent(
    session: AsyncSession, vector: list[float], now: datetime, *, k: int
) -> list[TalentRow]:
    """Nearest consented CVs by cosine distance, one (best) CV per candidate."""
    distance = CvSubmission.embedding.cosine_distance(vector).label("distance")
    best = (
        select(CvSubmission.candidate_id, CvSubmission.id.label("cv_id"), distance)
        .join(TalentPoolConsent, TalentPoolConsent.candidate_id == CvSubmission.candidate_id)
        .join(Candidate, Candidate.id == CvSubmission.candidate_id)
        .where(*_active_consent(now), CvSubmission.embedding.is_not(None))
        .order_by(CvSubmission.candidate_id, distance, CvSubmission.id)
        .distinct(CvSubmission.candidate_id)
        .subquery()
    )
    rows = (
        await session.execute(
            select(
                Candidate.id,
                Candidate.full_name,
                Candidate.email,
                Candidate.phone,
                TalentPoolConsent.expires_at,
                CvSubmission.cv_original_name,
                CvSubmission.cv_mime_type,
                CvSubmission.parsed_data,
                best.c.distance,
            )
            .select_from(best)
            .join(Candidate, Candidate.id == best.c.candidate_id)
            .join(CvSubmission, CvSubmission.id == best.c.cv_id)
            .join(
                TalentPoolConsent,
                (TalentPoolConsent.candidate_id == Candidate.id)
                & TalentPoolConsent.revoked_at.is_(None),
            )
            .order_by(best.c.distance, Candidate.id)
            .limit(k)
        )
    ).all()
    found = [
        TalentRow(
            candidate_id=row[0],
            full_name=row[1],
            email=str(row[2]),
            phone=(row[3] or "").strip(),
            expires_at=row[4],
            cv_original_name=row[5],
            cv_mime_type=row[6],
            parsed_data=row[7],
            similarity=1.0 - float(row[8]),
        )
        for row in rows
    ]
    latest = await _latest_applications(session, [row.candidate_id for row in found])
    return [replace(row, **latest.get(row.candidate_id, {})) for row in found]


async def _latest_applications(session: AsyncSession, candidate_ids: list[int]) -> dict:
    if not candidate_ids:
        return {}
    rows = await session.execute(
        select(Application.candidate_id, JobPosting.title, Application.submitted_at)
        .join(JobPosting, JobPosting.id == Application.job_id)
        .where(Application.candidate_id.in_(candidate_ids))
        .order_by(Application.candidate_id, Application.submitted_at.desc(), Application.id.desc())
        .distinct(Application.candidate_id)
    )
    return {
        candidate_id: {"last_job_title": title, "last_applied_at": submitted_at}
        for candidate_id, title, submitted_at in rows
    }
