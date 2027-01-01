"""Account-locked, single-use OTP for the demo password recovery flow."""

from datetime import timedelta

from sqlalchemy import select

from app.core.otp import crypto, repository
from app.core.otp.models import OtpCode, OtpPurpose
from app.modules.notifications.models import EmailOutbox, EmailStatus
from app.modules.notifications.schemas import TemplateCode
from app.modules.notifications.service import NotificationService
from app.modules.settings.repository import OTP_TTL_MINUTES, get_int

PURPOSE = OtpPurpose.RESET_PASSWORD
MAX_ATTEMPTS = 5


def _binding(account, code):
    # A password or lifecycle change also invalidates a previously issued code.
    return {
        "email": account.email,
        "code": code,
        "purpose": f"{PURPOSE}:{account.id}:{account.status}:{account.password_hash or ''}",
    }


async def issue(session, account, settings, now):
    ttl = await get_int(session, OTP_TTL_MINUTES)
    await repository.invalidate_live_for_email(session, account.email, PURPOSE, now)
    code = crypto.generate_code()
    delivery_id = await NotificationService(settings).enqueue(
        session,
        template_code=TemplateCode.OTP_PASSWORD,
        to=account.email,
        user_id=account.id,
        vars={"full_name": account.full_name, "otp_code": code, "ttl_minutes": str(ttl)},
    )
    session.add(
        OtpCode(
            purpose=PURPOSE,
            email=account.email,
            user_id=account.id,
            delivery_id=delivery_id,
            code_hash=crypto.hash_code(settings.require_otp_secret(), **_binding(account, code)),
            created_at=now,
            expires_at=now + timedelta(minutes=ttl),
        )
    )


async def consume(session, account, code, settings, now):
    otp = await repository.lock_live_code(session, account.email, PURPOSE)
    if otp is None or otp.user_id != account.id or otp.expires_at <= now:
        return False
    delivered = await session.scalar(
        select(EmailOutbox.status).where(EmailOutbox.id == otp.delivery_id)
    )
    if delivered != EmailStatus.SENT:
        return False
    if not crypto.verify_code(
        settings.require_otp_secret(), otp.code_hash, **_binding(account, code)
    ):
        otp.attempts += 1
        if otp.attempts >= MAX_ATTEMPTS:
            otp.invalidated_at = now
        return False
    otp.consumed_at = now
    return True
