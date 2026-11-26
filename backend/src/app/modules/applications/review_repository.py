"""Joined HR projections; each read uses exactly one PostgreSQL snapshot."""

from collections.abc import Mapping
from typing import Any

from sqlalchemy import Select, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.applications.models import Application, ApplicationStatus
from app.modules.applications.review_schemas import StatusGroup
from app.modules.candidates.models import Candidate
from app.modules.departments.models import Department
from app.modules.recruitment.models import CriteriaSet, JobPosting

GROUP_STATUSES = {
    StatusGroup.PENDING_HR_REVIEW: (ApplicationStatus.PENDING_HR_REVIEW,),
    StatusGroup.INTERVIEWS: (
        ApplicationStatus.INTERVIEW_INVITED,
        ApplicationStatus.INTERVIEW_CONFIRMED,
        ApplicationStatus.INTERVIEW_DECLINED,
        ApplicationStatus.AWAITING_INTERVIEW_RESULT,
        ApplicationStatus.INTERVIEW_PASSED,
        ApplicationStatus.INTERVIEW_FAILED,
    ),
    StatusGroup.PROBATION: (
        ApplicationStatus.ON_PROBATION,
        ApplicationStatus.PROBATION_DECLINED,
        ApplicationStatus.PROBATION_PASSED,
        ApplicationStatus.PROBATION_FAILED,
    ),
}


def _projection() -> Select:
    # Select only the review contract and saved provenance, never the processing row.
    return (
        select(
            Application.id,
            Application.candidate_id,
            Candidate.full_name.label("candidate_name"),
            Candidate.email.label("candidate_email"),
            Candidate.phone.label("candidate_phone"),
            Application.job_id,
            JobPosting.title.label("job_title"),
            Department.name.label("department_name"),
            Application.status,
            Application.submitted_at,
            Application.version,
            Application.ai_status,
            Application.ai_total_score,
            Application.ai_failure_reason,
            Application.criteria_set_id,
            CriteriaSet.version_no.label("saved_criteria_version_no"),
            CriteriaSet.auto_invite_threshold.label("saved_job_threshold"),
            Application.review_due_at,
            Application.ai_result,
        )
        .select_from(Application)
        .join(Candidate, Candidate.id == Application.candidate_id)
        .join(JobPosting, JobPosting.id == Application.job_id)
        .join(Department, Department.id == JobPosting.department_id)
        .outerjoin(CriteriaSet, CriteriaSet.id == Application.criteria_set_id)
    )


async def list_page(
    session: AsyncSession,
    *,
    q: str | None,
    status_group: StatusGroup,
    offset: int,
    limit: int,
) -> tuple[list[Mapping[str, Any]], Mapping[str, Any]]:
    statement = _projection()
    if q:
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        statement = statement.where(
            or_(
                *(
                    column.ilike(f"%{escaped}%", escape="\\")
                    for column in (
                        Candidate.full_name,
                        Candidate.email,
                        Candidate.phone,
                        JobPosting.title,
                    )
                )
            )
        )
    searched = statement.cte("searched_applications")
    counts = (
        select(
            func.count().label("count_all"),
            func.count()
            .filter(searched.c.status.in_(GROUP_STATUSES[StatusGroup.PENDING_HR_REVIEW]))
            .label("count_pending_hr_review"),
            func.count()
            .filter(searched.c.status.in_(GROUP_STATUSES[StatusGroup.INTERVIEWS]))
            .label("count_interviews"),
            func.count()
            .filter(searched.c.status.in_(GROUP_STATUSES[StatusGroup.PROBATION]))
            .label("count_probation"),
        )
        .select_from(searched)
        .cte("review_counts")
    )
    page_query = select(searched)
    if status_group is not StatusGroup.ALL:
        page_query = page_query.where(searched.c.status.in_(GROUP_STATUSES[status_group]))
    page = (
        page_query.order_by(searched.c.submitted_at.desc(), searched.c.id.desc())
        .offset(offset)
        .limit(limit)
        .cte("review_page")
    )
    # The aggregate always contributes a row, including empty and out-of-range pages.
    # PostgreSQL evaluates the CTEs and joins within one statement's MVCC snapshot.
    query = (
        select(*page.c, *counts.c)
        .select_from(counts.outerjoin(page, true()))
        .order_by(page.c.submitted_at.desc(), page.c.id.desc())
    )
    rows = (await session.execute(query)).mappings().all()
    return [row for row in rows if row["id"] is not None], rows[0]


async def get_detail(session: AsyncSession, application_id: int) -> Mapping[str, Any] | None:
    return (
        (await session.execute(_projection().where(Application.id == application_id)))
        .mappings()
        .one_or_none()
    )
