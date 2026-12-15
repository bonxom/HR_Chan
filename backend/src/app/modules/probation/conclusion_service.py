"""Conclude a probation (UC4.07, BR60, BR61); on PASSED tell Admin (BR44, round D2).

Locks the probation row (task writes take the same lock, so nothing changes during the
check) and the application; one transaction with the emails and the audit event.
"""

from sqlalchemy import text

from app.core import clock
from app.core.exceptions import AppError
from app.modules.applications.models import ApplicationStatus
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.departments.models import Department
from app.modules.notifications.repository import active_hr_recipients
from app.modules.notifications.schemas import TemplateCode
from app.modules.notifications.service import NotificationService
from app.modules.probation import repository
from app.modules.probation.models import ProbationStatus
from app.modules.probation.task_service import (
    ProbationTaskService,
    company_today,
    conclusion_opens_on,
    load_holidays,
    not_found,
)
from app.modules.recruitment.models import JobPosting

NOTE_MAX = 2000
OUTCOMES = {
    "PASSED": (ProbationStatus.PASSED, ApplicationStatus.PROBATION_PASSED, "Đạt"),
    "FAILED": (ProbationStatus.FAILED, ApplicationStatus.PROBATION_FAILED, "Không đạt"),
}
HR_NOTE = "(Nhận xét chỉ gửi cho nhân viên thử việc)"


def display_date(value):
    return value.strftime("%d/%m/%Y")


class ProbationConclusionService:
    def __init__(self, session, settings):
        self.session = session
        self.settings = settings

    async def conclude(self, probation_id, manager_id, payload):
        note = payload.note.strip()
        if not note or len(note) > NOTE_MAX:
            raise AppError("Nhận xét kết luận là bắt buộc, tối đa 2.000 ký tự", 422, "invalid_note")
        probation_status, application_status, label = OUTCOMES[payload.result]
        now = clock.utcnow()
        try:
            probation = await repository.lock_probation(self.session, probation_id)
            if probation is None or probation.manager_id != manager_id:
                raise not_found()
            if probation.status != ProbationStatus.ONGOING:
                raise AppError("Đợt thử việc đã kết luận", 409, "probation_concluded")
            opens_on = conclusion_opens_on(probation.end_date, await load_holidays(self.session))
            if company_today(now) < opens_on:
                raise AppError(
                    f"Chỉ kết luận được từ ngày {display_date(opens_on)}"
                    " (5 ngày làm việc trước ngày kết thúc thử việc)",
                    422,
                    "conclusion_too_early",
                )
            rows = await repository.tasks_with_submissions(self.session, [probation.id])
            pending = sum(1 for _task, sub in rows if sub is not None and sub.result is None)
            if pending:
                raise AppError(f"Còn {pending} bài nộp chưa được đánh giá", 422, "pending_review")
            application = await repository.lock_application(self.session, probation.application_id)
            if application.version != payload.version:
                raise AppError("Hồ sơ đã thay đổi, vui lòng tải lại", 409, "version_conflict")
            if application.status != ApplicationStatus.ON_PROBATION:
                raise AppError("Hồ sơ không ở trạng thái Đang thử việc", 409, "invalid_state")

            await self.session.execute(
                text("SELECT set_config('app.actor_id',:actor,true)"), {"actor": str(manager_id)}
            )
            probation.status = probation_status
            probation.concluded_by = manager_id
            probation.concluded_at = now
            probation.conclusion_note = note
            application.status = application_status
            application.version += 1
            application.updated_at = now
            await self.session.flush()
            await self._emails(probation, application, label, note)
            await record_event(
                self.session,
                AuditEventInput(
                    action=AuditAction.PROBATION_CONCLUDED,
                    outcome=AuditOutcome.SUCCESS,
                    actor_id=manager_id,
                    target_type="probation",
                    target_id=str(probation.id),
                ),
            )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return await ProbationTaskService(self.session, self.settings).detail(
            probation_id, manager_id=manager_id
        )

    async def _emails(self, probation, application, label, note):
        trainee = await self.session.get(repository.Account, probation.trainee_id)
        job = await self.session.get(JobPosting, application.job_id)
        notifications = NotificationService(self.settings)
        base = {
            "full_name": trainee.full_name,
            "job_title": job.title,
            "start_date": display_date(probation.start_date),
            "end_date": display_date(probation.end_date),
            "result": label,
        }
        await notifications.enqueue(
            self.session,
            template_code=TemplateCode.PROBATION_CONCLUDED,
            to=trainee.email,
            user_id=trainee.id,
            application_id=application.id,
            vars={**base, "note": note},
        )
        if probation.status == ProbationStatus.PASSED:
            # BR44: Đạt → tài khoản "Chờ Admin xử lý"; báo Admin, không kèm nhận xét (BR29).
            department = await self.session.get(Department, probation.department_id)
            for admin in await repository.active_admins(self.session):
                await notifications.enqueue(
                    self.session,
                    template_code=TemplateCode.PROBATION_PASSED_ADMIN,
                    to=admin.email,
                    user_id=admin.id,
                    vars={
                        "full_name": trainee.full_name,
                        "job_title": job.title,
                        "department": department.name,
                        "end_date": base["end_date"],
                        "admin_url": self.settings.frontend_url.rstrip("/")
                        + "/app/admin/probation-accounts",
                    },
                )
        for recipient in await active_hr_recipients(self.session):
            await notifications.enqueue(
                self.session,
                template_code=TemplateCode.PROBATION_CONCLUDED,
                to=recipient.email,
                user_id=recipient.account_id,
                application_id=application.id,
                vars={**base, "note": HR_NOTE},
            )
