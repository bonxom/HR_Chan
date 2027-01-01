"""Candidate response to a probation offer (accept / decline / expiry)."""

from app.core.exceptions import AppError
from app.core.response_handler import ResponseHandler
from app.core.response_links import LinkOutcome, invalid_link
from app.modules.accounts.models import Account
from app.modules.applications.models import ApplicationStatus
from app.modules.audit.schemas import AuditAction
from app.modules.departments.models import Department
from app.modules.notifications.schemas import TemplateCode
from app.modules.notifications.service import NotificationService
from app.modules.probation.provisioning_service import TraineeProvisioningService
from app.modules.probation.repository import active_admins
from app.modules.responses.notifications import audit_response, display_time, notify_hr

EXPIRED_REASON = "Không phản hồi trong thời hạn"


def display_date(value):
    return value.strftime("%d/%m/%Y")


class ProbationOfferResponseHandler(ResponseHandler):
    def validate(self, context):
        offer, application, link = context.offer, context.application, context.link
        if (
            offer is None
            or application.status != ApplicationStatus.INTERVIEW_PASSED
            or offer.application_id != application.id
            or link.offer_id != offer.id
        ):
            raise invalid_link()

    async def view(self, context):
        self.validate(context)
        manager = await self.session.get(Account, context.offer.manager_id)
        return {
            "start_date": context.offer.start_date,
            "duration_days": context.offer.duration_days,
            "location": context.offer.location,
            "manager_name": manager.full_name if manager is not None else None,
            "allowed_actions": ["ACCEPTED", "DECLINED"],
        }

    def _decline(self, context, reason):
        context.offer.decline_reason = reason
        context.application.status = ApplicationStatus.PROBATION_DECLINED
        context.application.version += 1
        context.application.updated_at = context.now

    async def apply(self, context, payload):
        self.validate(context)
        if payload.action not in (LinkOutcome.ACCEPTED, LinkOutcome.DECLINED):
            raise AppError("Phản hồi không hợp lệ", 422, "invalid_action")
        action = LinkOutcome(payload.action)
        note = (payload.note or "").strip()
        if len(note) > 500:
            raise AppError("Lý do tối đa 500 ký tự", 422, "invalid_note")
        application = context.application
        if action == LinkOutcome.ACCEPTED:
            application.status = ApplicationStatus.AWAITING_ACCOUNT
            application.version += 1
            application.updated_at = context.now
            audit = AuditAction.PROBATION_OFFER_ACCEPTED
            message = "Bạn đã đồng ý lời mời thử việc. Thông tin tài khoản sẽ được gửi qua email."
            if self.settings.email_provisioning_mode == "gmail-alias":
                await TraineeProvisioningService(self.session, self.settings).provision_accepted(
                    application, context.now
                )
            else:
                await self._notify_admin(context)
        else:
            self._decline(context, note or None)
            audit = AuditAction.PROBATION_OFFER_DECLINED
            message = "Đã ghi nhận bạn từ chối lời mời thử việc."
        await audit_response(self.session, context, audit, {"outcome": action.value, "note": note})
        await notify_hr(
            self.session,
            self.settings,
            context,
            TemplateCode.PROBATION_RESPONSE_HR,
            {
                "application_id": application.id,
                "job_title": context.job.title,
                "response": action.value,
                "response_time": display_time(context.now),
                "note": note or "—",
            },
        )
        return {
            "outcome": action.value,
            "application_status": application.status,
            "message": message,
        }

    async def _notify_admin(self, context):
        # Chỉ thông tin cần để cấp tài khoản; không CV, không điểm (Admin không xem dữ liệu
        # nghiệp vụ).
        department = await self.session.get(Department, context.job.department_id)
        notifications = NotificationService(self.settings)
        for admin in await active_admins(self.session):
            await notifications.enqueue(
                self.session,
                template_code=TemplateCode.PROBATION_ACCEPTED_ADMIN,
                to=admin.email,
                user_id=admin.id,
                application_id=context.application.id,
                vars={
                    "full_name": context.candidate.full_name,
                    "job_title": context.job.title,
                    "department": department.name if department is not None else "—",
                    "start_date": display_date(context.offer.start_date),
                },
            )

    async def expire(self, context):
        self.validate(context)
        self._decline(context, EXPIRED_REASON)
