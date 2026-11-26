"""Read transactions and mapping of immutable screening results for HR."""

from collections.abc import Mapping
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.modules.applications import review_repository
from app.modules.applications.models import AiScoreStatus
from app.modules.applications.review_schemas import (
    ApplicationCountsOut,
    ApplicationDetailOut,
    ApplicationListItemOut,
    ApplicationPageOut,
    StatusGroup,
)
from app.modules.applications.screening_contracts import AiResult, ReasonCode


def _saved_result(row: Mapping[str, Any]) -> AiResult | None:
    if row["ai_status"] == AiScoreStatus.PENDING or row["ai_result"] is None:
        return None
    return AiResult.model_validate(row["ai_result"])


def _summary(row: Mapping[str, Any], result: AiResult | None) -> ApplicationListItemOut:
    # Historical failure strings are not necessarily allowlisted. Do not expose raw
    # provider diagnostics through an otherwise safe review projection.
    raw_reason = row["ai_failure_reason"]
    reason = ReasonCode(raw_reason) if raw_reason in ReasonCode._value2member_map_ else None
    return ApplicationListItemOut(
        id=row["id"],
        candidate_id=row["candidate_id"],
        candidate_name=row["candidate_name"],
        candidate_email=row["candidate_email"],
        candidate_phone=row["candidate_phone"],
        job_id=row["job_id"],
        job_title=row["job_title"],
        department_name=row["department_name"],
        status=row["status"],
        submitted_at=row["submitted_at"],
        version=row["version"],
        ai_status=row["ai_status"],
        ai_total_score=row["ai_total_score"],
        job_threshold=result.job_threshold if result else row["saved_job_threshold"],
        recommendation=result.recommendation if result else None,
        ai_failure_reason=reason,
    )


async def list_applications(
    session: AsyncSession,
    *,
    q: str | None,
    status_group: StatusGroup,
    page: int,
    page_size: int,
) -> ApplicationPageOut:
    # Authentication may already have autobegun a transaction on this session.
    # A service-owned savepoint nests safely; the single query supplies consistency
    # without changing isolation after authentication has already read the database.
    async with session.begin_nested() if session.in_transaction() else session.begin():
        rows, totals = await review_repository.list_page(
            session,
            q=q.strip() if q else None,
            status_group=status_group,
            offset=(page - 1) * page_size,
            limit=page_size,
        )
        counts = ApplicationCountsOut(
            all=totals["count_all"],
            pending_hr_review=totals["count_pending_hr_review"],
            interviews=totals["count_interviews"],
            probation=totals["count_probation"],
        )
        total = {
            StatusGroup.ALL: counts.all,
            StatusGroup.PENDING_HR_REVIEW: counts.pending_hr_review,
            StatusGroup.INTERVIEWS: counts.interviews,
            StatusGroup.PROBATION: counts.probation,
        }[status_group]
        return ApplicationPageOut(
            items=[_summary(row, _saved_result(row)) for row in rows],
            total=total,
            page=page,
            page_size=page_size,
            counts=counts,
        )


async def get_application_detail(
    session: AsyncSession, application_id: int
) -> ApplicationDetailOut:
    async with session.begin_nested() if session.in_transaction() else session.begin():
        row = await review_repository.get_detail(session, application_id)
        if row is None:
            raise AppError("Application not found", status_code=404, code="application_not_found")
        result = _saved_result(row)
        return ApplicationDetailOut(
            **_summary(row, result).model_dump(),
            criteria_set_id=row["criteria_set_id"],
            criteria_version_no=result.criteria_version_no
            if result
            else row["saved_criteria_version_no"],
            review_due_at=row["review_due_at"],
            ai_result=result,
        )
