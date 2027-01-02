"""Notification contracts shared with callers."""

import uuid
from dataclasses import dataclass
from enum import StrEnum

from app.modules.notifications.models import EmailStatus


class TemplateCode(StrEnum):
    # Đã seed ở bước này.
    OTP_APPLY = "OTP_APPLY"
    OTP_PASSWORD = "OTP_PASSWORD"
    APPLICATION_RECEIVED = "APPLICATION_RECEIVED"
    ACCOUNT_INVITATION = "ACCOUNT_INVITATION"
    PASSWORD_RECOVERY = "PASSWORD_RECOVERY"
    EMAIL_DELIVERY_FAILED = "EMAIL_DELIVERY_FAILED"
    INTERVIEW_INVITE = "INTERVIEW_INVITE"
    REJECT_THANK_YOU = "REJECT_THANK_YOU"
    REVIEW_OVERDUE_DIGEST = "REVIEW_OVERDUE_DIGEST"
    INTERVIEW_RESPONSE_HR = "INTERVIEW_RESPONSE_HR"
    RESPONSE_EXPIRED_CANDIDATE = "RESPONSE_EXPIRED_CANDIDATE"
    RESPONSE_EXPIRED_HR = "RESPONSE_EXPIRED_HR"
    CALENDAR_SYNC_REQUIRED_HR = "CALENDAR_SYNC_REQUIRED_HR"
    INTERVIEW_RESCHEDULED = "INTERVIEW_RESCHEDULED"
    INTERVIEW_CANCELLED = "INTERVIEW_CANCELLED"
    INTERVIEW_UPDATE_INTERVIEWER = "INTERVIEW_UPDATE_INTERVIEWER"
    INTERVIEW_OVERDUE_DIGEST = "INTERVIEW_OVERDUE_DIGEST"
    PROBATION_OFFER = "PROBATION_OFFER"
    PROBATION_ACCEPTED_ADMIN = "PROBATION_ACCEPTED_ADMIN"
    PROBATION_RESPONSE_HR = "PROBATION_RESPONSE_HR"
    TRAINEE_ALIAS_CREATED = "TRAINEE_ALIAS_CREATED"
    TRAINEE_WELCOME = "TRAINEE_WELCOME"
    TRAINEE_PROVISIONED = "TRAINEE_PROVISIONED"
    PROBATION_TASK_ASSIGNED = "PROBATION_TASK_ASSIGNED"
    PROBATION_PLAN_ASSIGNED = "PROBATION_PLAN_ASSIGNED"
    PROBATION_TASK_UPDATED = "PROBATION_TASK_UPDATED"
    PROBATION_TASK_SUBMITTED = "PROBATION_TASK_SUBMITTED"
    PROBATION_TASK_REVIEWED = "PROBATION_TASK_REVIEWED"
    PROBATION_CONCLUDED = "PROBATION_CONCLUDED"
    PROBATION_PASSED_ADMIN = "PROBATION_PASSED_ADMIN"
    PROBATION_CONCLUSION_REMINDER = "PROBATION_CONCLUSION_REMINDER"
    PROBATION_CONCLUSION_OVERDUE = "PROBATION_CONCLUSION_OVERDUE"
    PROBATION_TASK_DUE_REMINDER = "PROBATION_TASK_DUE_REMINDER"
    # Chỉ dành tên mã cho chức năng sau; chưa có nội dung nên không seed.
    INTERVIEW_INVITATION = "INTERVIEW_INVITATION"
    THANK_YOU = "THANK_YOU"


# Biến luôn bí mật theo mẫu, bất kể caller có khai báo secret_vars hay không: mã OTP
# không bao giờ được lưu rõ (NFR22). Token khác vẫn do caller chỉ định secret_vars.
TEMPLATE_SECRET_VARS: dict[str, frozenset[str]] = {
    TemplateCode.OTP_APPLY.value: frozenset({"otp_code"}),
    TemplateCode.OTP_PASSWORD.value: frozenset({"otp_code"}),
    TemplateCode.ACCOUNT_INVITATION.value: frozenset({"set_password_url"}),
    TemplateCode.PASSWORD_RECOVERY.value: frozenset({"set_password_url"}),
    TemplateCode.INTERVIEW_INVITE.value: frozenset({"confirm_url"}),
    TemplateCode.INTERVIEW_RESCHEDULED.value: frozenset({"confirm_url"}),
    TemplateCode.PROBATION_OFFER.value: frozenset({"response_url"}),
    TemplateCode.TRAINEE_WELCOME.value: frozenset({"set_password_url"}),
}


@dataclass(frozen=True)
class DeliveryResult:
    """Outcome of ``sendNow``; never carries message content or secrets."""

    outbox_id: int
    status: EmailStatus
    attempts: int
    error_code: str | None


@dataclass(frozen=True)
class HrRecipient:
    account_id: uuid.UUID
    email: str
