"""Read queries for job matching; only OPEN postings still accepting applications."""

from dataclasses import dataclass
from datetime import date

from sqlalchemy import select, update

from app.modules.departments.models import Department
from app.modules.recruitment.models import Criterion, JobPosting, JobStatus

FALLBACK_LIMIT = 10


@dataclass(frozen=True)
class JobRow:
    """Plain snapshot, safe to use after the session releases its connection."""

    id: int
    title: str
    department_name: str
    work_mode: str | None
    location: str | None
    deadline: date | None
    requirements: str | None
    description: str | None
    current_criteria_set_id: int | None
    version: int


_COLUMNS = (
    JobPosting.id,
    JobPosting.title,
    Department.name,
    JobPosting.work_mode,
    JobPosting.location,
    JobPosting.deadline,
    JobPosting.requirements,
    JobPosting.description,
    JobPosting.current_criteria_set_id,
    JobPosting.version,
)


def _select(*extra):
    return select(*_COLUMNS, *extra).join(Department, Department.id == JobPosting.department_id)


def _visible(today: date):
    return (JobPosting.status == JobStatus.OPEN, JobPosting.deadline >= today)


async def semantic_search(
    session, vector: list[float], today: date, *, k: int
) -> list[tuple[JobRow, float]]:
    """Nearest OPEN postings by cosine distance (HNSW index), with cosine similarity."""
    distance = JobPosting.embedding.cosine_distance(vector).label("distance")
    rows = await session.execute(
        _select(distance)
        .where(*_visible(today), JobPosting.embedding.is_not(None))
        .order_by(distance, JobPosting.id)
        .limit(k)
    )
    return [(JobRow(*row[:-1]), 1.0 - float(row[-1])) for row in rows]


async def open_job(session, job_id: int) -> JobRow | None:
    """One OPEN posting (deadline not checked: HR may search for a posting just closing)."""
    row = (
        await session.execute(
            _select().where(JobPosting.id == job_id, JobPosting.status == JobStatus.OPEN)
        )
    ).one_or_none()
    return JobRow(*row) if row is not None else None


async def newest_open_jobs(session, today: date, *, limit: int = FALLBACK_LIMIT) -> list[JobRow]:
    rows = await session.execute(
        _select()
        .where(*_visible(today))
        .order_by(JobPosting.created_at.desc(), JobPosting.id.desc())
        .limit(limit)
    )
    return [JobRow(*row) for row in rows]


async def criteria_for(session, criteria_set_ids) -> dict[int, list[tuple[str, bool]]]:
    """(name, mandatory) per criteria set in stored order; weights and scores stay internal."""
    result: dict[int, list[tuple[str, bool]]] = {}
    ids = [value for value in criteria_set_ids if value is not None]
    if not ids:
        return result
    rows = await session.execute(
        select(Criterion.criteria_set_id, Criterion.name, Criterion.is_mandatory)
        .where(Criterion.criteria_set_id.in_(ids))
        .order_by(Criterion.id)
    )
    for set_id, name, mandatory in rows:
        result.setdefault(set_id, []).append((name, bool(mandatory)))
    return result


async def unindexed_open_jobs(session, today: date, *, limit: int) -> list[JobRow]:
    rows = await session.execute(
        _select()
        .where(*_visible(today), JobPosting.embedding.is_(None))
        .order_by(JobPosting.id)
        .limit(limit)
    )
    return [JobRow(*row) for row in rows]


async def store_embedding(
    session, job_id: int, version: int, criteria_set_id: int | None, vector: list[float]
) -> bool:
    """Write only if the posting is unchanged since it was read: same version and
    criteria set, and still without a vector (edits clear it)."""
    result = await session.execute(
        update(JobPosting)
        .where(
            JobPosting.id == job_id,
            JobPosting.version == version,
            JobPosting.current_criteria_set_id.is_not_distinct_from(criteria_set_id),
            JobPosting.embedding.is_(None),
        )
        .values(embedding=vector)
    )
    return result.rowcount == 1
