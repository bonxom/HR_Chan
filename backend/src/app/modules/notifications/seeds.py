"""Idempotent default email templates.

Only missing codes are inserted; a template an Admin already edited is never
overwritten. Every required variable appears in the body (trigger
``trg_template_required_vars`` checks it again in the database).
"""

import logging
from dataclasses import dataclass

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.notifications.models import EmailTemplate
from app.modules.notifications.schemas import TemplateCode

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class TemplateSeed:
    code: TemplateCode
    subject: str
    body: str
    required_vars: tuple[str, ...]


TEMPLATE_SEEDS: tuple[TemplateSeed, ...] = (
    TemplateSeed(
        TemplateCode.INTERVIEW_RESPONSE_HR,
        "Phản hồi phỏng vấn – hồ sơ #{application_id}",
        "Hồ sơ #{application_id}, vị trí {job_title}.\n"
        "Phản hồi: {response}, lúc {response_time}.\n"
        "Ghi chú: {note}\nHạn xử lý đổi lịch: {handle_due_at}",
        ("application_id", "job_title", "response", "response_time", "note", "handle_due_at"),
    ),
    TemplateSeed(
        TemplateCode.RESPONSE_EXPIRED_CANDIDATE,
        "Hết hạn phản hồi – {job_title}",
        "Xin chào {full_name},\n{response_subject} cho vị trí {job_title} "
        "đã hết hạn lúc {response_deadline}.\n"
        "Hệ thống đã ghi nhận không phản hồi trong thời hạn.",
        ("full_name", "job_title", "response_subject", "response_deadline"),
    ),
    TemplateSeed(
        TemplateCode.RESPONSE_EXPIRED_HR,
        "Hết hạn phản hồi – hồ sơ #{application_id}",
        "Hồ sơ #{application_id}, vị trí {job_title}: {response_subject} "
        "đã hết hạn lúc {response_deadline}.",
        ("application_id", "job_title", "response_subject", "response_deadline"),
    ),
    TemplateSeed(
        TemplateCode.CALENDAR_SYNC_REQUIRED_HR,
        "Đang đồng bộ hủy lịch – hồ sơ #{application_id}",
        "Hồ sơ #{application_id}, buổi #{interview_id}: {action}.\n"
        "Hủy sự kiện lịch đang chờ đồng bộ tại thời điểm ghi nhận quyết định. "
        "Kiểm tra trạng thái hiện tại trên chi tiết hồ sơ.",
        ("application_id", "interview_id", "action"),
    ),
    TemplateSeed(
        TemplateCode.INTERVIEW_INVITE,
        "Lời mời phỏng vấn – {job_title}",
        "Xin chào {full_name},\nMời bạn phỏng vấn vị trí {job_title} lúc {interview_time}.\n"
        "Tham gia qua {meet_link}\nXác nhận tại {confirm_url}\n"
        "Vui lòng phản hồi trước {response_deadline} (giờ Việt Nam).",
        (
            "full_name",
            "job_title",
            "interview_time",
            "meet_link",
            "confirm_url",
            "response_deadline",
        ),
    ),
    TemplateSeed(
        TemplateCode.INTERVIEW_RESCHEDULED,
        "Lịch phỏng vấn mới – {job_title}",
        "Xin chào {full_name},\nLịch phỏng vấn vị trí {job_title} đã được đổi sang"
        " {interview_time}.\nTham gia qua {meet_link}\nXác nhận lịch mới tại {confirm_url}\n"
        "Vui lòng phản hồi trước {response_deadline} (giờ Việt Nam). Link cũ không còn dùng được.",
        (
            "full_name",
            "job_title",
            "interview_time",
            "meet_link",
            "confirm_url",
            "response_deadline",
        ),
    ),
    TemplateSeed(
        TemplateCode.INTERVIEW_CANCELLED,
        "Hủy lịch phỏng vấn – {job_title}",
        "Xin chào {full_name},\nBuổi phỏng vấn vị trí {job_title} lúc {interview_time} đã bị hủy."
        "\nBộ phận tuyển dụng sẽ liên hệ lại với bạn. Xin lỗi vì sự bất tiện này.",
        ("full_name", "job_title", "interview_time"),
    ),
    TemplateSeed(
        TemplateCode.INTERVIEW_UPDATE_INTERVIEWER,
        "Thay đổi lịch phỏng vấn – {candidate_name}",
        "Buổi phỏng vấn ứng viên {candidate_name}, vị trí {job_title}: {change}.",
        ("candidate_name", "job_title", "change"),
    ),
    TemplateSeed(
        TemplateCode.INTERVIEW_OVERDUE_DIGEST,
        "Nhắc việc phỏng vấn quá hạn",
        "Xin chào {full_name},\nCó {overdue_count} buổi phỏng vấn đang quá hạn xử lý:\n"
        "{overdue_list}",
        ("full_name", "overdue_count", "overdue_list"),
    ),
    TemplateSeed(
        TemplateCode.REJECT_THANK_YOU,
        "Cảm ơn bạn đã ứng tuyển – {job_title}",
        "Xin chào {full_name},\nCảm ơn bạn đã quan tâm đến vị trí {job_title}.\n"
        "Chúng tôi mong được gặp bạn trong đợt tuyển dụng phù hợp tiếp theo.\n"
        "Đồng ý lưu hồ sơ tại {consent_url} trước {response_deadline} (giờ Việt Nam).",
        ("full_name", "job_title", "consent_url", "response_deadline"),
    ),
    # Ứng viên đã đồng ý lưu hồ sơ (còn hiệu lực): thư cảm ơn không kèm link.
    TemplateSeed(
        TemplateCode.THANK_YOU,
        "Cảm ơn bạn đã ứng tuyển – {job_title}",
        "Xin chào {full_name},\nCảm ơn bạn đã quan tâm đến vị trí {job_title}.\n"
        "Chúng tôi mong được gặp bạn trong đợt tuyển dụng phù hợp tiếp theo.",
        ("full_name", "job_title"),
    ),
    TemplateSeed(
        TemplateCode.REVIEW_OVERDUE_DIGEST,
        "Nhắc xét duyệt hồ sơ quá hạn",
        "Xin chào {full_name},\nCó {overdue_count} hồ sơ cần xét duyệt.\n{overdue_list}",
        ("full_name", "overdue_count", "overdue_list"),
    ),
    TemplateSeed(
        TemplateCode.OTP_APPLY,
        "Mã xác thực nộp hồ sơ – {job_title}",
        "Xin chào {full_name},\n\n"
        "Mã xác thực để nộp hồ sơ vào vị trí {job_title} là: {otp_code}\n"
        "Mã có hiệu lực trong {ttl_minutes} phút. Không chia sẻ mã này với bất kỳ ai.\n\n"
        "Nếu bạn không thực hiện yêu cầu này, hãy bỏ qua email.",
        ("full_name", "otp_code", "ttl_minutes", "job_title"),
    ),
    TemplateSeed(
        TemplateCode.ACCOUNT_INVITATION,
        "Kích hoạt tài khoản HR Chan",
        "Xin chào {full_name},\n\n"
        "Một tài khoản HR Chan đã được tạo cho bạn. Hãy đặt mật khẩu trong vòng "
        "{ttl_hours} giờ tại liên kết sau:\n\n{set_password_url}\n\n"
        "Nếu bạn không mong đợi email này, hãy bỏ qua.",
        ("full_name", "set_password_url", "ttl_hours"),
    ),
    TemplateSeed(
        TemplateCode.PASSWORD_RECOVERY,
        "Đặt lại mật khẩu HR Chan",
        "Xin chào {full_name},\n\n"
        "Dùng liên kết dưới đây trong vòng {ttl_minutes} phút để đặt mật khẩu mới:\n\n"
        "{set_password_url}\n\n"
        "Nếu bạn không yêu cầu, hãy bỏ qua email; mật khẩu hiện tại không thay đổi.",
        ("full_name", "set_password_url", "ttl_minutes"),
    ),
    TemplateSeed(
        TemplateCode.EMAIL_DELIVERY_FAILED,
        "[Nội bộ] Gửi email thất bại – hồ sơ #{application_id}",
        "[Thông báo nội bộ của hệ thống]\n\n"
        "Email mẫu {failed_template} gửi cho hồ sơ #{application_id} đã thất bại "
        "(mã lỗi: {error_code}).\n"
        "Hồ sơ đã được gắn cờ lỗi email; vui lòng kiểm tra và liên hệ ứng viên nếu cần.",
        ("application_id", "failed_template", "error_code"),
    ),
)


async def seed_email_templates(session: AsyncSession) -> int:
    """Insert missing templates in the caller's transaction; return how many were added."""
    inserted = 0
    for seed in TEMPLATE_SEEDS:
        result = await session.execute(
            insert(EmailTemplate)
            .values(
                code=seed.code.value,
                subject=seed.subject,
                body=seed.body,
                required_vars=list(seed.required_vars),
                updated_at=func.now(),
            )
            .on_conflict_do_nothing(index_elements=["code"])
            .returning(EmailTemplate.code)
        )
        if result.scalar_one_or_none() is not None:
            inserted += 1
    return inserted


async def ensure_email_templates(session_factory) -> int:
    """Startup step for the API and the worker: add templates missing after a deploy.

    Never overwrites edited templates; a database error is logged and does not stop startup
    (`seed-email-templates` remains available for operators).
    """
    try:
        async with session_factory.begin() as session:
            inserted = await seed_email_templates(session)
    except Exception as exc:
        logger.warning("Email templates not checked at startup (%s)", type(exc).__name__)
        return 0
    if inserted:
        logger.info("Added %d missing email template(s) at startup", inserted)
    return inserted
