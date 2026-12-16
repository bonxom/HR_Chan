from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
from app.modules.settings.models import SystemSetting

WORKING_HOURS = "working_hours"
INTERVIEW_DURATION_MINUTES = "interview_duration_minutes"
INTERVIEW_GAP_DAYS = "interview_gap_days"
MAX_RESCHEDULE_REQUESTS = "max_reschedule_requests"
RESPONSE_DEADLINE_DAYS = "response_deadline_days"
HR_REVIEW_DAYS = "hr_review_days"
OTP_TTL_MINUTES = "otp_ttl_minutes"
SUBMISSION_TTL_HOURS = "submission_ttl_hours"
TALENT_POOL_MONTHS = "talent_pool_months"
SESSION_IDLE_MINUTES = "session_idle_minutes"
AUTO_INVITE_THRESHOLD = "auto_invite_threshold"
JOB_SUGGESTION_LIMIT = "job_suggestion_limit"


async def get_numeric(session: AsyncSession, key: str) -> Decimal | None:
    # Trả None khi thiếu hàng/giá trị để service quyết định báo lỗi cấu hình.
    # Chọn thẳng cột (không qua identity map) để luôn thấy giá trị mới nhất.
    return await session.scalar(select(SystemSetting.value).where(SystemSetting.key == key))


async def get_int(session: AsyncSession, key: str) -> int:
    """Current integer value; a missing row is a deployment error, never a silent default."""
    value = await get_numeric(session, key)
    if value is None:
        raise AppError(
            "Thiếu tham số cấu hình hệ thống. Vui lòng báo quản trị viên.",
            status_code=503,
            code="configuration_error",
        )
    return int(value)
