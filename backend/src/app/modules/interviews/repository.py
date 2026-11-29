from sqlalchemy import func, select

from app.modules.accounts.models import Account
from app.modules.applications.models import Application
from app.modules.candidates.models import Candidate
from app.modules.interviews.models import Interview
from app.modules.recruitment.models import JobPosting


async def list_interviews(session, filters):
    """One page of interviews joined with candidate, posting and interviewer, plus the total."""
    query = (
        select(Interview, Application, Candidate, JobPosting, Account)
        .join(Application, Application.id == Interview.application_id)
        .join(Candidate, Candidate.id == Application.candidate_id)
        .join(JobPosting, JobPosting.id == Application.job_id)
        .join(Account, Account.id == Interview.interviewer_id)
    )
    conditions = []
    if filters.status:
        conditions.append(Interview.status.in_(filters.status))
    if filters.start_from is not None:
        conditions.append(Interview.start_at >= filters.start_from)
    if filters.start_to is not None:
        conditions.append(Interview.start_at <= filters.start_to)
    query = query.where(*conditions)
    total = await session.scalar(select(func.count()).select_from(query.subquery()))
    ordering = (
        (Interview.start_at.asc(), Interview.id.asc())
        if filters.order == "asc"
        else (Interview.start_at.desc(), Interview.id.desc())
    )
    rows = (
        await session.execute(
            query.order_by(*ordering)
            .offset((filters.page - 1) * filters.page_size)
            .limit(filters.page_size)
        )
    ).all()
    return rows, total
