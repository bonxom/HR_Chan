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
        TemplateCode.APPLICATION_RECEIVED,
        "Đã nhận hồ sơ ứng tuyển – {job_title}",
        "Xin chào {full_name},\nHR-Chan đã nhận hồ sơ ứng tuyển của bạn cho vị trí "
        "{job_title}. Mã hồ sơ của bạn là #{application_id}. Cảm ơn bạn đã ứng tuyển.",
        ("full_name", "job_title", "application_id"),
    ),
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
        " {interview_time}.\n{hr_message}Tham gia qua {meet_link}\n"
        "Xác nhận lịch mới tại {confirm_url}\n"
        "Vui lòng phản hồi trước {response_deadline} (giờ Việt Nam). Link cũ không còn dùng được.",
        (
            "full_name",
            "job_title",
            "interview_time",
            "hr_message",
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
        "Xin chào {full_name},\nCảm ơn bạn đã quan tâm và ứng tuyển vào vị trí {job_title}.\n"
        "Rất tiếc hồ sơ của bạn chưa phù hợp ở đợt tuyển dụng lần này. "
        "Chúng tôi mong được đồng hành cùng bạn ở những cơ hội phù hợp trong tương lai.",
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
        TemplateCode.OTP_PASSWORD,
        "Mã xác thực đặt mật khẩu HR-Chan",
        "Xin chào {full_name},\nMã đặt mật khẩu HR-Chan của bạn là {otp_code}. "
        "Mã có hiệu lực trong {ttl_minutes} phút. Nếu bạn không yêu cầu, hãy bỏ qua thư này.",
        ("full_name", "otp_code", "ttl_minutes"),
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
        TemplateCode.PROBATION_OFFER,
        "Lời mời thử việc – {job_title}",
        "Xin chào {full_name},\nChúc mừng bạn đã đạt phỏng vấn vị trí {job_title}. "
        "Công ty mời bạn tham gia thử việc:\n"
        "- Ngày bắt đầu: {start_date}\n- Thời gian thử việc: {duration_days} ngày\n"
        "- Địa điểm: {location}\n- Quản lý trực tiếp: {manager_name}\n"
        "Đồng ý hoặc từ chối tại {response_url}\n"
        "Vui lòng phản hồi trước {response_deadline} (giờ Việt Nam); "
        "quá hạn được xem là từ chối.",
        (
            "full_name",
            "job_title",
            "start_date",
            "duration_days",
            "location",
            "manager_name",
            "response_url",
            "response_deadline",
        ),
    ),
    TemplateSeed(
        TemplateCode.PROBATION_ACCEPTED_ADMIN,
        "Cần cấp tài khoản thử việc – {full_name}",
        "Ứng viên {full_name} đã đồng ý thử việc vị trí {job_title}, phòng {department}, "
        "bắt đầu từ {start_date}.\nVui lòng nhập email công ty để cấp tài khoản thử việc.",
        ("full_name", "job_title", "department", "start_date"),
    ),
    TemplateSeed(
        TemplateCode.PROBATION_RESPONSE_HR,
        "Phản hồi lời mời thử việc – hồ sơ #{application_id}",
        "Hồ sơ #{application_id}, vị trí {job_title}.\n"
        "Phản hồi: {response}, lúc {response_time}.\nLý do: {note}",
        ("application_id", "job_title", "response", "response_time", "note"),
    ),
    TemplateSeed(
        TemplateCode.TRAINEE_ALIAS_CREATED,
        "Tài khoản thử việc của {full_name}",
        "Xin chào {full_name},\nEmail công ty của bạn là {company_email}. "
        "Bạn bắt đầu thử việc ngày {start_date}, vị trí {job_title}, phòng {department}.\n"
        "Để đặt mật khẩu lần đầu, mở {setup_url}, nhập email công ty và xác thực mã OTP "
        "gửi tới email công ty. Sau đó đăng nhập tại {login_url}.",
        (
            "full_name",
            "company_email",
            "start_date",
            "job_title",
            "department",
            "setup_url",
            "login_url",
        ),
    ),
    TemplateSeed(
        TemplateCode.TRAINEE_WELCOME,
        "Chào mừng bạn đến thử việc – {job_title}",
        "Xin chào {full_name},\nTài khoản thử việc vị trí {job_title} đã được tạo. "
        "Ngày bắt đầu: {start_date}. Quản lý trực tiếp: {manager_name}.\n"
        "Hãy đặt mật khẩu trong vòng {ttl_hours} giờ tại liên kết sau:\n{set_password_url}\n"
        "Nếu liên kết hết hạn, dùng chức năng Quên mật khẩu với email công ty của bạn.",
        ("full_name", "job_title", "start_date", "manager_name", "set_password_url", "ttl_hours"),
    ),
    TemplateSeed(
        TemplateCode.TRAINEE_PROVISIONED,
        "Nhân viên thử việc mới – {full_name}",
        "Tài khoản thử việc cho {full_name}, vị trí {job_title}, phòng {department} "
        "đã được tạo.\nThời gian thử việc: từ {start_date} đến {end_date}.",
        ("full_name", "job_title", "department", "start_date", "end_date"),
    ),
    TemplateSeed(
        TemplateCode.PROBATION_TASK_ASSIGNED,
        "Task thử việc mới – {task_title}",
        "Xin chào {full_name},\nQuản lý của bạn vừa giao task thử việc: {task_title}.\n"
        "Hạn nộp: {due_at} (giờ Việt Nam).\nXem chi tiết và nộp bài tại {task_url}",
        ("full_name", "task_title", "due_at", "task_url"),
    ),
    TemplateSeed(
        TemplateCode.PROBATION_PLAN_ASSIGNED,
        "Kế hoạch thử việc – {task_count} task mới",
        "Xin chào {full_name},\nQuản lý của bạn vừa giao {task_count} task thử việc:\n"
        "{task_list}\nHạn nộp tính theo giờ Việt Nam.\nXem chi tiết và nộp bài tại {task_url}",
        ("full_name", "task_count", "task_list", "task_url"),
    ),
    TemplateSeed(
        TemplateCode.PROBATION_TASK_UPDATED,
        "Task thử việc được cập nhật – {task_title}",
        "Xin chào {full_name},\nTask thử việc {task_title} vừa được cập nhật.\n"
        "Hạn nộp hiện tại: {due_at} (giờ Việt Nam).\nXem chi tiết tại {task_url}",
        ("full_name", "task_title", "due_at", "task_url"),
    ),
    TemplateSeed(
        TemplateCode.PROBATION_TASK_SUBMITTED,
        "Bài nộp mới – {task_title}",
        "Nhân viên thử việc {trainee_name} đã nộp bài cho task {task_title} "
        "lúc {submitted_at} (giờ Việt Nam){late_note}.\nĐánh giá bài nộp tại {task_url}",
        ("trainee_name", "task_title", "submitted_at", "late_note", "task_url"),
    ),
    TemplateSeed(
        TemplateCode.PROBATION_TASK_REVIEWED,
        "Kết quả đánh giá – {task_title}",
        "Xin chào {full_name},\nBài nộp cho task {task_title} đã được đánh giá: {result}.\n"
        "Nhận xét: {comment}\nXem chi tiết tại {task_url}",
        ("full_name", "task_title", "result", "comment", "task_url"),
    ),
    TemplateSeed(
        TemplateCode.PROBATION_CONCLUDED,
        "Kết luận thử việc – {full_name}",
        "Đợt thử việc của {full_name}, vị trí {job_title} (từ {start_date} đến {end_date}) "
        "đã được kết luận: {result}.\nNhận xét: {note}",
        ("full_name", "job_title", "start_date", "end_date", "result", "note"),
    ),
    TemplateSeed(
        TemplateCode.PROBATION_PASSED_ADMIN,
        "Tài khoản thử việc chờ xử lý – {full_name}",
        "Nhân viên thử việc {full_name}, vị trí {job_title}, phòng {department} "
        "(kết thúc thử việc {end_date}) đang chờ Admin xử lý tài khoản.\n"
        "Gán vai trò mới hoặc khóa tài khoản tại {admin_url}",
        ("full_name", "job_title", "department", "end_date", "admin_url"),
    ),
    TemplateSeed(
        TemplateCode.PROBATION_CONCLUSION_REMINDER,
        "Nhắc kết luận thử việc – {probation_count} đợt",
        "Xin chào {full_name},\n{probation_count} đợt thử việc sau sắp đến hoặc đã qua ngày "
        "kết thúc nhưng chưa được kết luận:\n{probation_list}\nKết luận tại {manager_url}",
        ("full_name", "probation_count", "probation_list", "manager_url"),
    ),
    TemplateSeed(
        TemplateCode.PROBATION_CONCLUSION_OVERDUE,
        "Thử việc quá hạn chưa kết luận – {probation_count} đợt",
        "Xin chào {full_name},\n{probation_count} đợt thử việc sau đã qua ngày kết thúc nhưng "
        "quản lý chưa kết luận:\n{probation_list}",
        ("full_name", "probation_count", "probation_list"),
    ),
    TemplateSeed(
        TemplateCode.PROBATION_TASK_DUE_REMINDER,
        "Nhắc hạn nộp task thử việc – {task_count} task",
        "Xin chào {full_name},\n{task_count} task sau đến hạn nộp vào ngày làm việc tới:\n"
        "{task_list}\nNộp bài tại {task_url}",
        ("full_name", "task_count", "task_list", "task_url"),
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


async def ensure_email_templates_status(session_factory) -> tuple[bool, int]:
    """Add templates missing after a deploy and report whether the check succeeded.

    Never overwrites edited templates; a database error is logged and reported as
    ``(False, 0)`` so startup and readiness can surface the failure without crashing.
    """
    try:
        async with session_factory.begin() as session:
            inserted = await seed_email_templates(session)
    except Exception as exc:
        logger.warning("Email templates not checked at startup (%s)", type(exc).__name__)
        return False, 0
    if inserted:
        logger.info("Added %d missing email template(s) at startup", inserted)
    return True, inserted


async def ensure_email_templates(session_factory) -> int:
    """Startup step for the API and the worker: add templates missing after a deploy.

    Never overwrites edited templates; a database error is logged and does not stop startup
    (`seed-email-templates` remains available for operators).
    """
    _ok, inserted = await ensure_email_templates_status(session_factory)
    return inserted
