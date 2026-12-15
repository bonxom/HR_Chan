"""Email tổng hợp mỗi ngày: buổi phỏng vấn quá hạn xếp lại lịch (BR50) hoặc nhập kết quả (BR52)."""

from datetime import datetime, time, timedelta

from sqlalchemy import select, text

from app.core import clock
from app.core.interview_scheduler import COMPANY_TZ
from app.modules.accounts.models import Account
from app.modules.accounts.rules import AccountStatus, AccountType, EmployeeRole
from app.modules.interviews import repository
from app.modules.notifications.models import EmailOutbox
from app.modules.notifications.service import NotificationService
from app.modules.settings.models import Holiday, SystemSetting

TEMPLATE = "INTERVIEW_OVERDUE_DIGEST"


def _display(moment):
    return moment.astimezone(COMPANY_TZ).strftime("%d/%m/%Y %H:%M")


def _line(interview, application, job, due):
    # Không ghi tên ứng viên, ghi chú hay lý do: chỉ mã hồ sơ, vị trí và giờ.
    if due["reschedule_due_at"] is not None:
        kind, deadline = "quá hạn xếp lại lịch", due["reschedule_due_at"]
    else:
        kind, deadline = "quá hạn nhập kết quả", due["result_due_at"]
    return (
        f"Hồ sơ #{application.id} – {job.title} – buổi {_display(interview.start_at)}: "
        f"{kind} (hạn {_display(deadline)})"
    )


def _eligible(account, role):
    return (
        account is not None
        and account.status == AccountStatus.ACTIVE
        and account.account_type == AccountType.EMPLOYEE
        and role in account.roles
    )


async def working_time(session, local):
    """Working day (no weekend, no holiday) and past the configured working-hours start."""
    hours = await session.get(SystemSetting, "working_hours")
    if hours is None or not hours.value_json:
        return False
    opening = time.fromisoformat(hours.value_json["start"])
    if local.weekday() >= 5 or local.time().replace(tzinfo=None) < opening:
        return False
    return await session.get(Holiday, local.date()) is None


async def remind_overdue_interviews(session_factory, settings, now=None):
    now = now or clock.utcnow()
    local = now.astimezone(COMPANY_TZ)
    async with session_factory() as session:
        if not await working_time(session, local):
            return 0
        items = await repository.overdue_candidates(session, now)
        if not items:
            return 0
        hr_ids = set(
            await session.scalars(
                select(Account.id).where(
                    Account.account_type == AccountType.EMPLOYEE,
                    Account.status == AccountStatus.ACTIVE,
                    Account.roles.any(EmployeeRole.HR.value),
                )
            )
        )
    everything = [_line(*item) for item in items]
    plans = {account_id: (EmployeeRole.HR, everything) for account_id in hr_ids}
    # Người phỏng vấn (không phải HR) chỉ nhận buổi quá hạn nhập kết quả của chính mình.
    for interview, application, job, due in items:
        if due["result_due_at"] is None or interview.interviewer_id in hr_ids:
            continue
        role, lines = plans.setdefault(interview.interviewer_id, (EmployeeRole.INTERVIEWER, []))
        lines.append(_line(interview, application, job, due))

    day_start = datetime.combine(local.date(), time.min, COMPANY_TZ)
    day_end = day_start + timedelta(days=1)
    notifications = NotificationService(settings)
    sent = 0
    for account_id, (role, lines) in sorted(plans.items(), key=lambda pair: str(pair[0])):
        async with session_factory.begin() as session:
            # Khóa theo người + ngày, kiểm tra outbox (mọi trạng thái) rồi enqueue trong cùng
            # giao dịch: tối đa một email nhắc mỗi người mỗi ngày dù nhiều worker cùng chạy.
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
                {"key": f"interview-digest:{account_id}:{local.date()}"},
            )
            existing = await session.scalar(
                select(EmailOutbox.id)
                .where(
                    EmailOutbox.template_code == TEMPLATE,
                    EmailOutbox.user_id == account_id,
                    EmailOutbox.created_at >= day_start,
                    EmailOutbox.created_at < day_end,
                )
                .limit(1)
            )
            if existing:
                continue
            account = await session.get(Account, account_id)
            if not _eligible(account, role):
                continue
            outbox_id = await notifications.enqueue(
                session,
                template_code=TEMPLATE,
                to=account.email,
                user_id=account.id,
                vars=dict(
                    full_name=account.full_name,
                    overdue_count=len(lines),
                    overdue_list="\n".join(lines),
                ),
            )
            # Gắn email với ngày công ty của lượt chạy này.
            outbox = await session.get(EmailOutbox, outbox_id)
            outbox.created_at = now
            sent += 1
    return sent
