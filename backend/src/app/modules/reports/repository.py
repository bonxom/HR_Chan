"""Read-only PostgreSQL repository for HR recruitment reports."""

import uuid
from datetime import UTC, datetime

from sqlalchemy import Select, and_, false, func, literal, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.response_links import LinkOutcome, LinkPurpose, ResponseLink
from app.modules.accounts.models import Account
from app.modules.applications.models import AiScoreStatus, Application, ApplicationStatus
from app.modules.applications.screening_contracts import Recommendation
from app.modules.departments.models import Department
from app.modules.interviews.models import Interview, InterviewResult, PassFail
from app.modules.recruitment.models import CriteriaSet, JobPosting
from app.modules.reports.calculations import NormalizedApplicationRow
from app.modules.reports.schemas import (
    CriteriaVersionOptionOut,
    DepartmentOptionOut,
    JobOptionOut,
)

EXPIRY_DECLINE_REASON = "Không phản hồi trong thời hạn"


async def snapshot_timestamp(session: AsyncSession) -> datetime:
    """Return PostgreSQL statement_timestamp() in UTC and establish the REPEATABLE READ snapshot."""
    ts = await session.scalar(text("SELECT statement_timestamp()"))
    assert isinstance(ts, datetime)
    return ts.astimezone(UTC)


async def fetch_account_full_name(session: AsyncSession, account_id: uuid.UUID) -> str:
    name = await session.scalar(select(Account.full_name).where(Account.id == account_id))
    return name or "HR"


async def fetch_department(session: AsyncSession, department_id: int) -> tuple[int, str] | None:
    row = (
        await session.execute(
            select(Department.id, Department.name).where(Department.id == department_id)
        )
    ).one_or_none()
    if row is None:
        return None
    return int(row.id), str(row.name)


async def fetch_job(session: AsyncSession, job_id: int) -> tuple[int, str, int, str] | None:
    row = (
        await session.execute(
            select(
                JobPosting.id,
                JobPosting.title,
                JobPosting.department_id,
                Department.name.label("department_name"),
            )
            .join(Department, Department.id == JobPosting.department_id)
            .where(JobPosting.id == job_id)
        )
    ).one_or_none()
    if row is None:
        return None
    return int(row.id), str(row.title), int(row.department_id), str(row.department_name)


async def fetch_criteria_set(
    session: AsyncSession, criteria_set_id: int
) -> tuple[int, int, int] | None:
    row = (
        await session.execute(
            select(CriteriaSet.id, CriteriaSet.job_id, CriteriaSet.version_no).where(
                CriteriaSet.id == criteria_set_id
            )
        )
    ).one_or_none()
    if row is None:
        return None
    return int(row.id), int(row.job_id), int(row.version_no)


async def fetch_filter_options(
    session: AsyncSession,
) -> tuple[list[DepartmentOptionOut], list[JobOptionOut]]:
    dept_rows = (
        await session.execute(
            select(Department.id, Department.name).order_by(
                Department.name.asc(), Department.id.asc()
            )
        )
    ).all()
    departments = [DepartmentOptionOut(id=int(r.id), name=str(r.name)) for r in dept_rows]

    job_rows = (
        await session.execute(
            select(
                JobPosting.id,
                JobPosting.title,
                JobPosting.department_id,
                Department.name.label("department_name"),
                JobPosting.status,
            )
            .join(Department, Department.id == JobPosting.department_id)
            .order_by(JobPosting.created_at.desc(), JobPosting.id.desc())
        )
    ).all()

    cs_rows = (
        await session.execute(
            select(
                CriteriaSet.id,
                CriteriaSet.job_id,
                CriteriaSet.version_no,
                CriteriaSet.auto_invite_threshold,
            ).order_by(CriteriaSet.job_id.asc(), CriteriaSet.version_no.desc())
        )
    ).all()
    cs_by_job: dict[int, list[CriteriaVersionOptionOut]] = {}
    for cs in cs_rows:
        cs_by_job.setdefault(int(cs.job_id), []).append(
            CriteriaVersionOptionOut(
                id=int(cs.id),
                version_no=int(cs.version_no),
                job_threshold=cs.auto_invite_threshold,
            )
        )

    jobs = [
        JobOptionOut(
            id=int(j.id),
            title=str(j.title),
            department_id=int(j.department_id),
            department_name=str(j.department_name),
            status=str(j.status.value if hasattr(j.status, "value") else j.status),
            criteria_versions=cs_by_job.get(int(j.id), []),
        )
        for j in job_rows
    ]
    return departments, jobs


def build_cohort_query(
    *,
    start_utc: datetime,
    end_utc: datetime,
    department_id: int | None,
    job_id: int | None,
    criteria_set_id: int | None,
) -> Select:
    """Build one non-PII normalized query returning one row per cohort application."""
    conditions = [
        Application.submitted_at >= start_utc,
        Application.submitted_at < end_utc,
    ]
    if department_id is not None:
        conditions.append(JobPosting.department_id == department_id)
    if job_id is not None:
        conditions.append(Application.job_id == job_id)
    if criteria_set_id is not None:
        conditions.append(Application.criteria_set_id == criteria_set_id)

    cohort = (
        select(
            Application.id.label("application_id"),
            Application.job_id.label("job_id"),
            JobPosting.title.label("job_title"),
            JobPosting.department_id.label("department_id"),
            Department.name.label("department_name"),
            Application.criteria_set_id.label("criteria_set_id"),
            CriteriaSet.version_no.label("criteria_version_no"),
            CriteriaSet.auto_invite_threshold.label("job_threshold"),
            Application.submitted_at.label("submitted_at"),
            Application.status.label("status"),
            Application.ai_status.label("ai_status"),
            Application.ai_total_score.label("ai_total_score"),
            Application.ai_result["recommendation"].astext.label("ai_recommendation"),
            Application.ai_result["scored_at"].astext.label("ai_scored_at"),
        )
        .select_from(Application)
        .join(JobPosting, JobPosting.id == Application.job_id)
        .join(Department, Department.id == JobPosting.department_id)
        .outerjoin(CriteriaSet, CriteriaSet.id == Application.criteria_set_id)
        .where(and_(*conditions))
        .cte("cohort")
    )

    first_iv = (
        select(
            Interview.application_id.label("application_id"),
            func.min(Interview.created_at).label("first_interview_created_at"),
        )
        .join(cohort, cohort.c.application_id == Interview.application_id)
        .group_by(Interview.application_id)
        .cte("first_iv")
    )

    # Project ONLY the boolean expiry comparison; never project raw decline_reason.
    expiry_match = func.coalesce(
        Interview.decline_reason == literal(EXPIRY_DECLINE_REASON), false()
    )
    latest_iv = (
        select(
            Interview.application_id.label("application_id"),
            Interview.id.label("latest_interview_id"),
            expiry_match.label("latest_interview_is_expiry_decline"),
        )
        .distinct(Interview.application_id)
        .join(cohort, cohort.c.application_id == Interview.application_id)
        .order_by(Interview.application_id, Interview.id.desc())
        .cte("latest_iv")
    )

    latest_link = (
        select(
            ResponseLink.interview_id.label("interview_id"),
            ResponseLink.outcome.label("latest_confirm_link_outcome"),
        )
        .distinct(ResponseLink.interview_id)
        .join(latest_iv, latest_iv.c.latest_interview_id == ResponseLink.interview_id)
        .where(
            ResponseLink.purpose == LinkPurpose.CONFIRM_INTERVIEW,
            ResponseLink.outcome.is_not(None),
        )
        .order_by(ResponseLink.interview_id, ResponseLink.id.desc())
        .cte("latest_link")
    )

    latest_res = (
        select(
            Interview.application_id.label("application_id"),
            InterviewResult.result.label("latest_result"),
            InterviewResult.no_show.label("latest_result_no_show"),
        )
        .distinct(Interview.application_id)
        .select_from(InterviewResult)
        .join(Interview, Interview.id == InterviewResult.interview_id)
        .join(cohort, cohort.c.application_id == Interview.application_id)
        .order_by(
            Interview.application_id,
            InterviewResult.entered_at.desc(),
            InterviewResult.interview_id.desc(),
        )
        .cte("latest_res")
    )

    return (
        select(
            cohort.c.application_id,
            cohort.c.job_id,
            cohort.c.job_title,
            cohort.c.department_id,
            cohort.c.department_name,
            cohort.c.criteria_set_id,
            cohort.c.criteria_version_no,
            cohort.c.job_threshold,
            cohort.c.submitted_at,
            cohort.c.status,
            cohort.c.ai_status,
            cohort.c.ai_total_score,
            cohort.c.ai_recommendation,
            cohort.c.ai_scored_at,
            first_iv.c.application_id.is_not(None).label("has_any_interview"),
            first_iv.c.first_interview_created_at,
            func.coalesce(latest_iv.c.latest_interview_is_expiry_decline, false()).label(
                "latest_interview_is_expiry_decline"
            ),
            latest_link.c.latest_confirm_link_outcome,
            latest_res.c.latest_result,
            latest_res.c.latest_result_no_show,
        )
        .select_from(cohort)
        .outerjoin(first_iv, first_iv.c.application_id == cohort.c.application_id)
        .outerjoin(latest_iv, latest_iv.c.application_id == cohort.c.application_id)
        .outerjoin(latest_link, latest_link.c.interview_id == latest_iv.c.latest_interview_id)
        .outerjoin(latest_res, latest_res.c.application_id == cohort.c.application_id)
    )


def _parse_recommendation(raw: str | None) -> Recommendation | None:
    if not raw:
        return None
    try:
        return Recommendation(raw)
    except ValueError:
        return None


def _parse_iso_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


async def fetch_cohort_applications(
    session: AsyncSession,
    *,
    start_utc: datetime,
    end_utc: datetime,
    department_id: int | None,
    job_id: int | None,
    criteria_set_id: int | None,
) -> list[NormalizedApplicationRow]:
    stmt = build_cohort_query(
        start_utc=start_utc,
        end_utc=end_utc,
        department_id=department_id,
        job_id=job_id,
        criteria_set_id=criteria_set_id,
    )
    result = await session.execute(stmt)
    rows: list[NormalizedApplicationRow] = []
    for r in result.all():
        rows.append(
            NormalizedApplicationRow(
                application_id=int(r.application_id),
                job_id=int(r.job_id),
                job_title=str(r.job_title),
                department_id=int(r.department_id),
                department_name=str(r.department_name),
                criteria_set_id=int(r.criteria_set_id) if r.criteria_set_id is not None else None,
                criteria_version_no=(
                    int(r.criteria_version_no) if r.criteria_version_no is not None else None
                ),
                job_threshold=r.job_threshold,
                submitted_at=r.submitted_at,
                status=ApplicationStatus(r.status),
                ai_status=AiScoreStatus(r.ai_status),
                ai_total_score=r.ai_total_score,
                ai_recommendation=_parse_recommendation(r.ai_recommendation),
                ai_scored_at=_parse_iso_datetime(r.ai_scored_at),
                has_any_interview=bool(r.has_any_interview),
                first_interview_created_at=r.first_interview_created_at,
                latest_interview_is_expiry_decline=bool(r.latest_interview_is_expiry_decline),
                latest_confirm_link_outcome=(
                    LinkOutcome(r.latest_confirm_link_outcome)
                    if r.latest_confirm_link_outcome is not None
                    else None
                ),
                latest_result=PassFail(r.latest_result) if r.latest_result is not None else None,
                latest_result_no_show=(
                    bool(r.latest_result_no_show) if r.latest_result_no_show is not None else None
                ),
            )
        )
    return rows
