from datetime import date

from sqlalchemy import select

from app.modules.departments.models import Department
from app.modules.recruitment.models import Criterion, JobPosting, JobStatus
from app.modules.settings.models import SystemSetting

# Giới hạn an toàn số tin được so khớp trong một lần gọi.
MAX_OPEN_JOBS = 500


async def open_jobs(session, today: date):
    """OPEN postings still accepting applications, with their department name."""
    return (
        await session.execute(
            select(JobPosting, Department.name)
            .join(Department, Department.id == JobPosting.department_id)
            .where(JobPosting.status == JobStatus.OPEN, JobPosting.deadline >= today)
            .order_by(JobPosting.id)
            .limit(MAX_OPEN_JOBS)
        )
    ).all()


async def criteria_names(session, criteria_set_ids):
    """Criterion names grouped by criteria set, in their stored order."""
    names: dict[int, list[str]] = {}
    if not criteria_set_ids:
        return names
    rows = await session.execute(
        select(Criterion.criteria_set_id, Criterion.name)
        .where(Criterion.criteria_set_id.in_(criteria_set_ids))
        .order_by(Criterion.id)
    )
    for set_id, name in rows:
        names.setdefault(set_id, []).append(name)
    return names


async def setting_value(session, key: str):
    setting = await session.get(SystemSetting, key)
    return None if setting is None else setting.value
