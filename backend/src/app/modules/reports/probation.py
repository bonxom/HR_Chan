"""Probation effectiveness report (UC1.14): cohort query and pure calculations.

The cohort is probations whose ``end_date`` falls in the selected range (UTC+7 dates),
optionally one department / job. Deleted tasks are not counted. No names or notes are read.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.interview_scheduler import COMPANY_TZ
from app.modules.applications.models import Application
from app.modules.departments.models import Department
from app.modules.probation.models import Probation, ProbationTask, TaskSubmission
from app.modules.reports.calculations import _pct, _quantize
from app.modules.reports.schemas import (
    ProbationDepartmentRowOut,
    ProbationFiltersOut,
    ProbationReportOut,
    ProbationSummaryOut,
    ProbationTaskStatsOut,
    RateSampleOut,
)


@dataclass
class _Tally:
    probations: int = 0
    ongoing: int = 0
    passed: int = 0
    failed: int = 0
    overdue: int = 0
    duration_days: list[int] = field(default_factory=list)
    tasks: int = 0
    submitted: int = 0
    on_time: int = 0
    task_passed: int = 0
    task_failed: int = 0


async def fetch_probation_cohort(
    session: AsyncSession,
    *,
    from_date: date,
    to_date: date,
    department_id: int | None,
    job_id: int | None,
):
    """(probations, tasks): probation rows and task rows of the cohort."""
    query = (
        select(
            Probation.id,
            Probation.status,
            Probation.start_date,
            Probation.end_date,
            Probation.department_id,
            Department.name.label("department_name"),
        )
        .join(Application, Application.id == Probation.application_id)
        .join(Department, Department.id == Probation.department_id)
        .where(Probation.end_date >= from_date, Probation.end_date <= to_date)
    )
    if department_id is not None:
        query = query.where(Probation.department_id == department_id)
    if job_id is not None:
        query = query.where(Application.job_id == job_id)
    probations = list(await session.execute(query.order_by(Probation.id)))
    if not probations:
        return probations, []
    tasks = list(
        await session.execute(
            select(
                ProbationTask.probation_id,
                ProbationTask.due_at,
                TaskSubmission.submitted_at,
                TaskSubmission.result,
            )
            .outerjoin(TaskSubmission, TaskSubmission.task_id == ProbationTask.id)
            .where(
                ProbationTask.probation_id.in_([row.id for row in probations]),
                ProbationTask.deleted_at.is_(None),
            )
        )
    )
    return probations, tasks


def _sample(count: int) -> RateSampleOut:
    return RateSampleOut(sample_count=count)


def _avg(total: int, count: int) -> Decimal | None:
    return _quantize(Decimal(total) / Decimal(count)) if count else None


def build_probation_report(
    probations, tasks, *, filters: ProbationFiltersOut, as_of: datetime
) -> ProbationReportOut:
    today = as_of.astimezone(COMPANY_TZ).date()
    overall = _Tally()
    by_department: dict[int, _Tally] = defaultdict(_Tally)
    names: dict[int, str] = {}
    department_of: dict[int, int] = {}

    for row in probations:
        department_of[row.id] = row.department_id
        names[row.department_id] = row.department_name
        status = getattr(row.status, "value", row.status)
        for tally in (overall, by_department[row.department_id]):
            tally.probations += 1
            tally.duration_days.append((row.end_date - row.start_date).days + 1)
            if status == "PASSED":
                tally.passed += 1
            elif status == "FAILED":
                tally.failed += 1
            else:
                tally.ongoing += 1
                if row.end_date < today:
                    tally.overdue += 1

    for row in tasks:
        result = getattr(row.result, "value", row.result)
        for tally in (overall, by_department[department_of[row.probation_id]]):
            tally.tasks += 1
            if row.submitted_at is not None:
                tally.submitted += 1
                if row.submitted_at <= row.due_at:
                    tally.on_time += 1
            if result == "PASS":
                tally.task_passed += 1
            elif result == "FAIL":
                tally.task_failed += 1

    concluded = overall.passed + overall.failed
    reviewed = overall.task_passed + overall.task_failed
    summary = ProbationSummaryOut(
        total_probations=overall.probations,
        ongoing_count=overall.ongoing,
        passed_count=overall.passed,
        failed_count=overall.failed,
        overdue_unconcluded_count=overall.overdue,
        pass_rate=_pct(overall.passed, concluded),
        pass_rate_sample=_sample(concluded),
        avg_duration_days=_avg(sum(overall.duration_days), len(overall.duration_days)),
    )
    task_stats = ProbationTaskStatsOut(
        total_tasks=overall.tasks,
        avg_tasks_per_probation=_avg(overall.tasks, overall.probations),
        submitted_count=overall.submitted,
        on_time_count=overall.on_time,
        late_count=overall.submitted - overall.on_time,
        not_submitted_count=overall.tasks - overall.submitted,
        passed_count=overall.task_passed,
        failed_count=overall.task_failed,
        on_time_rate=_pct(overall.on_time, overall.submitted),
        on_time_sample=_sample(overall.submitted),
        task_pass_rate=_pct(overall.task_passed, reviewed),
        task_pass_sample=_sample(reviewed),
    )
    rows = []
    for department_id, tally in sorted(
        by_department.items(), key=lambda item: (names[item[0]], item[0])
    ):
        concluded = tally.passed + tally.failed
        reviewed = tally.task_passed + tally.task_failed
        rows.append(
            ProbationDepartmentRowOut(
                department_id=department_id,
                department_name=names[department_id],
                total_probations=tally.probations,
                passed_count=tally.passed,
                failed_count=tally.failed,
                pass_rate=_pct(tally.passed, concluded),
                pass_rate_sample=_sample(concluded),
                task_pass_rate=_pct(tally.task_passed, reviewed),
                task_pass_sample=_sample(reviewed),
            )
        )
    return ProbationReportOut(
        as_of=as_of, filters=filters, summary=summary, tasks=task_stats, by_department=rows
    )
