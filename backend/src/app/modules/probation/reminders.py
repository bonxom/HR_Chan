"""ProbationReminderJob: daily digests for probations (BR60, BR62, NFR43).

- Manager: own ONGOING probations from 3 working days before the end date until concluded.
- HR: ONGOING probations past their end date.
- Trainee: own unsubmitted tasks due on the next working day.

Runs only on a working day after the working-hours start. At most one email per recipient
per template per company day, as in the interview digest: advisory lock per recipient+day,
then check ``email_outbox`` (any state) and enqueue in the same transaction.
"""

from datetime import datetime, time, timedelta

from sqlalchemy import func, select, text

from app.core import clock
from app.core.interview_scheduler import COMPANY_TZ
from app.modules.accounts.models import Account
from app.modules.accounts.rules import AccountStatus, AccountType, EmployeeRole
from app.modules.applications.models import Application
from app.modules.departments.models import Department
from app.modules.interviews.reminders import working_time
from app.modules.notifications.models import EmailOutbox
from app.modules.notifications.schemas import TemplateCode
from app.modules.notifications.service import NotificationService
from app.modules.probation.models import Probation, ProbationTask, TaskSubmission
from app.modules.probation.task_service import (
    display_time,
    load_holidays,
    next_working_day,
    working_days_before,
)
from app.modules.recruitment.models import JobPosting

MANAGER_WINDOW_WORKING_DAYS = 3


def _date(value):
    return value.strftime("%d/%m/%Y")


async def _ongoing_probations(session):
    trainee = Account.__table__.alias("trainee")
    manager = Account.__table__.alias("manager")
    pending = (
        select(func.count())
        .select_from(TaskSubmission)
        .join(ProbationTask, ProbationTask.id == TaskSubmission.task_id)
        .where(
            ProbationTask.probation_id == Probation.id,
            ProbationTask.deleted_at.is_(None),
            TaskSubmission.result.is_(None),
        )
        .scalar_subquery()
    )
    return list(
        await session.execute(
            select(
                Probation.manager_id,
                Probation.end_date,
                trainee.c.full_name.label("trainee_name"),
                manager.c.full_name.label("manager_name"),
                JobPosting.title.label("job_title"),
                Department.name.label("department_name"),
                pending.label("pending_reviews"),
            )
            .join(trainee, trainee.c.id == Probation.trainee_id)
            .join(manager, manager.c.id == Probation.manager_id)
            .join(Application, Application.id == Probation.application_id)
            .join(JobPosting, JobPosting.id == Application.job_id)
            .join(Department, Department.id == Probation.department_id)
            .where(Probation.status == "ONGOING")
            .order_by(Probation.end_date, Probation.id)
        )
    )


async def _tasks_due_between(session, start, end):
    return list(
        await session.execute(
            select(Probation.trainee_id, ProbationTask.title, ProbationTask.due_at)
            .join(Probation, Probation.id == ProbationTask.probation_id)
            .outerjoin(TaskSubmission, TaskSubmission.task_id == ProbationTask.id)
            .where(
                Probation.status == "ONGOING",
                ProbationTask.deleted_at.is_(None),
                TaskSubmission.id.is_(None),
                ProbationTask.due_at >= start,
                ProbationTask.due_at < end,
            )
            .order_by(ProbationTask.due_at, ProbationTask.id)
        )
    )


def _start_of(day):
    return datetime.combine(day, time.min, COMPANY_TZ)


async def _plans(session, today, holidays):
    """{(account_id, template): (role, lines)} for today's digests."""
    plans = {}

    def add(account_id, template, role, line):
        plans.setdefault((account_id, template), (role, []))[1].append(line)

    hr_ids = list(
        await session.scalars(
            select(Account.id).where(
                Account.account_type == AccountType.EMPLOYEE,
                Account.status == AccountStatus.ACTIVE,
                Account.roles.any(EmployeeRole.HR.value),
            )
        )
    )
    for row in await _ongoing_probations(session):
        overdue = today > row.end_date
        opens = working_days_before(row.end_date, MANAGER_WINDOW_WORKING_DAYS, holidays)
        if today >= opens:
            line = f"{row.trainee_name} – {row.job_title} – kết thúc {_date(row.end_date)}"
            if overdue:
                line += " (quá hạn)"
            if row.pending_reviews:
                line += f" – {row.pending_reviews} bài chờ đánh giá"
            add(
                row.manager_id,
                TemplateCode.PROBATION_CONCLUSION_REMINDER,
                EmployeeRole.DEPT_MANAGER,
                line,
            )
        if overdue:
            line = (
                f"{row.trainee_name} – {row.job_title} – {row.department_name} – "
                f"quản lý {row.manager_name} – kết thúc {_date(row.end_date)}"
            )
            for hr_id in hr_ids:
                add(hr_id, TemplateCode.PROBATION_CONCLUSION_OVERDUE, EmployeeRole.HR, line)

    due_day = next_working_day(today, holidays)
    for row in await _tasks_due_between(
        session, _start_of(due_day), _start_of(due_day + timedelta(days=1))
    ):
        add(
            row.trainee_id,
            TemplateCode.PROBATION_TASK_DUE_REMINDER,
            EmployeeRole.PROBATION,
            f"{row.title} – hạn {display_time(row.due_at)}",
        )
    return plans


def _vars(template, account, lines, settings):
    base_url = settings.frontend_url.rstrip("/")
    listing = "\n".join(f"- {line}" for line in lines)
    if template == TemplateCode.PROBATION_TASK_DUE_REMINDER:
        return dict(
            full_name=account.full_name,
            task_count=len(lines),
            task_list=listing,
            task_url=f"{base_url}/app/trainee",
        )
    result = dict(full_name=account.full_name, probation_count=len(lines), probation_list=listing)
    if template == TemplateCode.PROBATION_CONCLUSION_REMINDER:
        result["manager_url"] = f"{base_url}/app/manager"
    return result


async def send_probation_reminders(session_factory, settings, now=None):
    now = now or clock.utcnow()
    local = now.astimezone(COMPANY_TZ)
    today = local.date()
    async with session_factory() as session:
        if not await working_time(session, local):
            return 0
        holidays = await load_holidays(session)
        plans = await _plans(session, today, holidays)

    day_start = _start_of(today)
    day_end = day_start + timedelta(days=1)
    notifications = NotificationService(settings)
    sent = 0
    for (account_id, template), (role, lines) in sorted(
        plans.items(), key=lambda pair: (str(pair[0][0]), pair[0][1].value)
    ):
        async with session_factory.begin() as session:
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                {"key": f"probation-digest:{template.value}:{account_id}:{today}"},
            )
            existing = await session.scalar(
                select(EmailOutbox.id)
                .where(
                    EmailOutbox.template_code == template.value,
                    EmailOutbox.user_id == account_id,
                    EmailOutbox.created_at >= day_start,
                    EmailOutbox.created_at < day_end,
                )
                .limit(1)
            )
            if existing:
                continue
            account = await session.get(Account, account_id)
            if (
                account is None
                or account.status != AccountStatus.ACTIVE
                or account.account_type != AccountType.EMPLOYEE
                or role.value not in account.roles
            ):
                continue
            outbox_id = await notifications.enqueue(
                session,
                template_code=template,
                to=account.email,
                user_id=account.id,
                vars=_vars(template, account, lines, settings),
            )
            # Gắn email với ngày công ty của lượt chạy này (chống gửi trùng trong ngày).
            outbox = await session.get(EmailOutbox, outbox_id)
            outbox.created_at = now
            sent += 1
    return sent
