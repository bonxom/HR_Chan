from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.accounts.models import Account
from app.modules.accounts.rules import AccountStatus, AccountType
from app.modules.applications.models import Application
from app.modules.departments.models import Department
from app.modules.interviews.models import ProbationOffer
from app.modules.probation.models import (
    Probation,
    ProbationStatus,
    ProbationTask,
    TaskSubmission,
)
from app.modules.recruitment.models import JobPosting


async def lock_application(session, application_id):
    return await session.scalar(
        select(Application)
        .where(Application.id == application_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def offer_for(session, application_id):
    return await session.scalar(
        select(ProbationOffer).where(ProbationOffer.application_id == application_id)
    )


async def department_managers(session, department_id):
    return list(
        await session.scalars(
            select(Account)
            .where(
                Account.department_id == department_id,
                Account.account_type == AccountType.EMPLOYEE,
                Account.status == AccountStatus.ACTIVE,
                Account.roles.any("DEPT_MANAGER"),
            )
            .order_by(Account.full_name, Account.id)
        )
    )


async def active_admins(session):
    return list(
        await session.scalars(
            select(Account).where(
                Account.account_type == AccountType.ADMIN,
                Account.status == AccountStatus.ACTIVE,
            )
        )
    )


# ---- round D1: tasks and submissions ---------------------------------------------------


def _probation_rows():
    trainee = Account.__table__.alias("trainee")
    return (
        select(
            Probation,
            trainee.c.full_name.label("trainee_name"),
            trainee.c.email.label("trainee_email"),
            JobPosting.title.label("job_title"),
            Department.name.label("department_name"),
            Application.version.label("version"),
        )
        .join(trainee, trainee.c.id == Probation.trainee_id)
        .join(Application, Application.id == Probation.application_id)
        .join(JobPosting, JobPosting.id == Application.job_id)
        .join(Department, Department.id == Probation.department_id)
    )


async def manager_probations(session, manager_id):
    rows = await session.execute(
        _probation_rows()
        .where(Probation.manager_id == manager_id)
        .order_by(Probation.status != "ONGOING", Probation.end_date, Probation.id)
    )
    return list(rows)


async def probation_row(session, probation_id=None, *, manager_id=None, trainee_id=None):
    """One probation with display fields, scoped to its manager or trainee (else None)."""
    query = _probation_rows()
    if probation_id is not None:
        query = query.where(Probation.id == probation_id)
    if manager_id is not None:
        query = query.where(Probation.manager_id == manager_id)
    if trainee_id is not None:
        # Một tài khoản thử việc chỉ có một đợt (vai trò cấp theo đúng một hồ sơ).
        query = query.where(Probation.trainee_id == trainee_id).order_by(Probation.id.desc())
    return (await session.execute(query.limit(1))).one_or_none()


async def lock_probation(session, probation_id):
    return await session.scalar(
        select(Probation)
        .where(Probation.id == probation_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def task_probation_id(session, task_id):
    return await session.scalar(
        select(ProbationTask.probation_id).where(
            ProbationTask.id == task_id, ProbationTask.deleted_at.is_(None)
        )
    )


async def lock_task(session, task_id):
    return await session.scalar(
        select(ProbationTask)
        .where(ProbationTask.id == task_id, ProbationTask.deleted_at.is_(None))
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def submission_for(session, task_id, *, lock=False):
    query = select(TaskSubmission).where(TaskSubmission.task_id == task_id)
    if lock:
        query = query.with_for_update().execution_options(populate_existing=True)
    return await session.scalar(query)


async def tasks_with_submissions(session, probation_ids):
    """Live tasks (not deleted) of the given probations with their submission, by due date."""
    if not probation_ids:
        return []
    rows = await session.execute(
        select(ProbationTask, TaskSubmission)
        .outerjoin(TaskSubmission, TaskSubmission.task_id == ProbationTask.id)
        .where(ProbationTask.probation_id.in_(probation_ids), ProbationTask.deleted_at.is_(None))
        .order_by(ProbationTask.due_at, ProbationTask.id)
    )
    return list(rows)


# ---- round D2: accounts after the conclusion (BR44) --------------------------------------

_CLOSED_ACCOUNT = (AccountStatus.LOCKED, AccountStatus.DISABLED)


def _trainee_still_probation():
    """The trainee account still holds only the PROBATION role and is not locked/disabled."""
    return (
        Account.account_type == AccountType.EMPLOYEE,
        Account.roles == ["PROBATION"],
        Account.status.not_in(_CLOSED_ACCOUNT),
    )


async def pending_admin_accounts(session, account_id=None):
    """BR44 "Chờ Admin xử lý": PASSED probation whose trainee is still PROBATION, not locked."""
    query = (
        select(
            Account.id.label("account_id"),
            Account.full_name,
            Account.email,
            JobPosting.title.label("job_title"),
            Department.name.label("department_name"),
            Probation.end_date,
            Probation.concluded_at,
        )
        .join(Probation, Probation.trainee_id == Account.id)
        .join(Application, Application.id == Probation.application_id)
        .join(JobPosting, JobPosting.id == Application.job_id)
        .join(Department, Department.id == Probation.department_id)
        .where(Probation.status == "PASSED", *_trainee_still_probation())
        .order_by(Probation.concluded_at, Account.id)
    )
    if account_id is not None:
        query = query.where(Account.id == account_id)
    return list(await session.execute(query))


async def failed_trainees_to_lock(session, today):
    """BR44: FAILED probations past their end date whose trainee account is still open."""
    return list(
        await session.scalars(
            select(Account.id)
            .join(Probation, Probation.trainee_id == Account.id)
            .where(
                Probation.status == "FAILED",
                Probation.end_date < today,
                *_trainee_still_probation(),
            )
            .order_by(Account.id)
        )
    )


async def ongoing_count_for_account(session: AsyncSession, account_id) -> int:
    """Đợt thử việc đang diễn ra mà tài khoản là quản lý phụ trách hoặc nhân viên thử việc."""
    return await session.scalar(
        select(func.count())
        .select_from(Probation)
        .where(
            Probation.status == ProbationStatus.ONGOING,
            or_(Probation.manager_id == account_id, Probation.trainee_id == account_id),
        )
    )


# ---- Google Calendar mirror of probation tasks (migration 0022) -------------------------


async def calendar_pending_tasks(session, limit):
    """Live tasks of ongoing probations whose event is missing or older than the task."""
    rows = await session.execute(
        select(ProbationTask, Account.email)
        .join(Probation, Probation.id == ProbationTask.probation_id)
        .join(Account, Account.id == Probation.trainee_id)
        .where(
            ProbationTask.deleted_at.is_(None),
            ProbationTask.calendar_synced_version.is_distinct_from(ProbationTask.version),
            Probation.status == ProbationStatus.ONGOING,
        )
        .order_by(ProbationTask.id)
        .limit(limit)
    )
    return rows.all()


async def calendar_stale_events(session, limit):
    """Events of deleted tasks or of concluded probations, still on the calendar."""
    rows = await session.execute(
        select(ProbationTask.id, ProbationTask.calendar_event_id)
        .join(Probation, Probation.id == ProbationTask.probation_id)
        .where(
            ProbationTask.calendar_event_id.is_not(None),
            or_(
                ProbationTask.deleted_at.is_not(None),
                Probation.status != ProbationStatus.ONGOING,
            ),
        )
        .order_by(ProbationTask.id)
        .limit(limit)
    )
    return rows.all()


async def mark_calendar_synced(session, task_id, event_id, version):
    await session.execute(
        update(ProbationTask)
        .where(ProbationTask.id == task_id)
        .values(calendar_event_id=event_id, calendar_synced_version=version)
    )


async def clear_calendar_event(session, task_id, event_id):
    await session.execute(
        update(ProbationTask)
        .where(ProbationTask.id == task_id, ProbationTask.calendar_event_id == event_id)
        .values(calendar_event_id=None, calendar_synced_version=ProbationTask.version)
    )
