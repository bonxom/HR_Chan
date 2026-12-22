"""Admin edits email templates (UC5.14).

The variables a template may use are exactly the required variables of its default in
``seeds``: senders only supply those. Preview and test mail use the same renderer as real
mail. Test mail goes straight to SMTP, so it never appears in the outbox.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.adapters import field_errors
from app.core.config import Settings
from app.core.email_address import strip_line_breaks
from app.core.exceptions import AppError
from app.integrations.email.message import EmailMessage
from app.modules.accounts.models import Account
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.auth.rate_limits import LimitRule, consume
from app.modules.auth.tokens import limiter_identifier
from app.modules.notifications.models import SUBJECT_MAX, EmailTemplate
from app.modules.notifications.rendering import (
    PLACEHOLDER,
    VARIABLE_NAME,
    RenderedEmail,
    render_template,
)
from app.modules.notifications.samples import SAMPLE_VALUES
from app.modules.notifications.schemas import TEMPLATE_SECRET_VARS
from app.modules.notifications.seeds import TEMPLATE_SEEDS, TemplateSeed
from app.modules.notifications.service import send_classified

logger = logging.getLogger(__name__)

BODY_MAX = 10_000
TEST_LIMIT = LimitRule(max_attempts=10, window_seconds=3600)
SEEDS = {seed.code.value: seed for seed in TEMPLATE_SEEDS}


@dataclass(frozen=True)
class TemplateContent:
    subject: str
    body: str


def _secret_vars(seed: TemplateSeed) -> frozenset[str]:
    return TEMPLATE_SECRET_VARS.get(seed.code.value, frozenset())


def _names(names) -> str:
    # Tên lạ do Admin gõ: cắt ngắn để thông báo không phình to.
    return ", ".join("{" + name[:60] + "}" for name in names)


def _unknown(seed: TemplateSeed, value: str) -> list[str]:
    found = dict.fromkeys(match.group(1) for match in PLACEHOLDER.finditer(value))
    return [
        name
        for name in found
        if not VARIABLE_NAME.fullmatch(name) or name not in seed.required_vars
    ]


def content_errors(seed: TemplateSeed, subject: str, body: str) -> dict[str, str]:
    """Vietnamese message per invalid field, naming the variables concerned."""
    errors: dict[str, str] = {}
    unknown = _unknown(seed, subject)
    secrets = [name for name in sorted(_secret_vars(seed)) if "{" + name + "}" in subject]
    if not 1 <= len(subject) <= SUBJECT_MAX:
        errors["subject"] = f"Tiêu đề dài 1–{SUBJECT_MAX} ký tự."
    elif unknown:
        errors["subject"] = f"Biến không dùng được cho mẫu này: {_names(unknown)}."
    elif secrets:
        errors["subject"] = f"Không đặt thông tin bí mật ở tiêu đề: {_names(secrets)}."

    unknown = _unknown(seed, body)
    missing = [name for name in seed.required_vars if "{" + name + "}" not in subject + "\n" + body]
    if not body.strip() or len(body) > BODY_MAX:
        errors["body"] = f"Nội dung dài 1–{BODY_MAX} ký tự."
    elif any(ord(char) < 32 and char not in "\n\t" for char in body):
        errors["body"] = "Nội dung chứa ký tự điều khiển không hợp lệ."
    elif unknown:
        errors["body"] = f"Biến không dùng được cho mẫu này: {_names(unknown)}."
    elif missing:
        errors["body"] = f"Thiếu biến bắt buộc: {_names(missing)}."
    return errors


def _seed(code: str) -> TemplateSeed:
    seed = SEEDS.get(code)
    if seed is None:
        raise AppError("Không tìm thấy mẫu email.", status_code=404, code="template_not_found")
    return seed


def _content(seed: TemplateSeed, subject: str, body: str) -> TemplateContent:
    cleaned = TemplateContent(
        strip_line_breaks(subject), body.replace("\r\n", "\n").replace("\r", "\n")
    )
    errors = content_errors(seed, cleaned.subject, cleaned.body)
    if errors:
        raise field_errors(errors)
    return cleaned


def _out(seed: TemplateSeed, row: EmailTemplate, editor: str | None) -> dict:
    return {
        "code": row.code,
        "subject": row.subject,
        "body": row.body,
        "variables": list(seed.required_vars),
        "secret_variables": sorted(_secret_vars(seed)),
        "is_default": (row.subject, row.body) == (seed.subject, seed.body),
        "updated_at": row.updated_at,
        "updated_by": editor,
    }


async def list_templates(session: AsyncSession) -> list[dict]:
    rows = (
        await session.execute(
            select(EmailTemplate, Account.full_name)
            .outerjoin(Account, Account.id == EmailTemplate.updated_by)
            .where(EmailTemplate.code.in_(SEEDS))
        )
    ).all()
    found = {row.code: (row, editor) for row, editor in rows}
    return [_out(seed, *found[code]) for code, seed in SEEDS.items() if code in found]


async def _store(
    session: AsyncSession,
    seed: TemplateSeed,
    content: TemplateContent,
    *,
    actor_id: uuid.UUID,
    expected_updated_at: datetime,
) -> dict:
    # key_share: không chặn thư mới đang tham chiếu mẫu này qua khóa ngoại.
    row = await session.get(
        EmailTemplate, seed.code.value, with_for_update={"key_share": True}, populate_existing=True
    )
    if row is None:
        raise AppError("Không tìm thấy mẫu email.", status_code=404, code="template_not_found")
    if row.updated_at != expected_updated_at:
        raise AppError(
            "Mẫu email vừa được người khác thay đổi. Vui lòng tải lại trước khi lưu.",
            status_code=409,
            code="stale_template",
        )
    changed = [name for name in ("subject", "body") if getattr(row, name) != getattr(content, name)]
    if changed:
        row.subject = content.subject
        row.body = content.body
        row.required_vars = list(seed.required_vars)
        row.updated_by = actor_id
        row.updated_at = clock.utcnow()
        await record_event(
            session,
            AuditEventInput(
                action=AuditAction.EMAIL_TEMPLATE_UPDATED,
                outcome=AuditOutcome.SUCCESS,
                actor_id=actor_id,
                target_type="email_template",
                target_id=seed.code.value,
                metadata={"changed_fields": changed},
            ),
        )
    editor = (
        await session.scalar(select(Account.full_name).where(Account.id == row.updated_by))
        if row.updated_by is not None
        else None
    )
    result = _out(seed, row, editor)
    await session.commit()
    return result


async def save_template(
    session: AsyncSession,
    code: str,
    *,
    subject: str,
    body: str,
    expected_updated_at: datetime,
    actor_id: uuid.UUID,
) -> dict:
    seed = _seed(code)
    return await _store(
        session,
        seed,
        _content(seed, subject, body),
        actor_id=actor_id,
        expected_updated_at=expected_updated_at,
    )


async def reset_template(
    session: AsyncSession, code: str, *, expected_updated_at: datetime, actor_id: uuid.UUID
) -> dict:
    seed = _seed(code)
    return await _store(
        session,
        seed,
        TemplateContent(seed.subject, seed.body),
        actor_id=actor_id,
        expected_updated_at=expected_updated_at,
    )


def preview(code: str, *, subject: str, body: str) -> RenderedEmail:
    seed = _seed(code)
    content = _content(seed, subject, body)
    return render_template(
        content.subject, content.body, SAMPLE_VALUES, required_vars=seed.required_vars
    ).full


def _email_unavailable(message: str) -> AppError:
    return AppError(message, status_code=503, code="email_unavailable")


async def send_test(
    session: AsyncSession,
    settings: Settings,
    email_service,
    code: str,
    *,
    subject: str,
    body: str,
    actor_id: uuid.UUID,
) -> None:
    """Send the edited content, with sample data, only to the signed-in Admin."""
    rendered = preview(code, subject=subject, body=body)
    if getattr(email_service, "simulated", False):
        raise _email_unavailable("Hệ thống đang mô phỏng gửi email nên không gửi thử được.")
    recipient = await session.scalar(select(Account.email).where(Account.id == actor_id))
    key = limiter_identifier(
        settings.require_limiter_secret(), "template-test-account", str(actor_id)
    )
    decision = await consume(session, key, TEST_LIMIT, clock.utcnow())
    # Ghi bộ đếm và trả kết nối trước khi chờ SMTP.
    await session.commit()
    if decision.blocked:
        raise AppError(
            "Bạn đã gửi thử quá 10 lần trong một giờ. Vui lòng thử lại sau.",
            status_code=429,
            code="rate_limited",
            headers={"Retry-After": str(decision.retry_after or 60)},
        )
    domain = settings.mail_from_address.rpartition("@")[2] or "localhost"
    error = await send_classified(
        email_service,
        EmailMessage(
            to=recipient,
            subject=rendered.subject,
            text_body=rendered.text_body,
            html_body=rendered.html_body,
            message_id=f"<template-test.{uuid.uuid4().hex}@{domain}>",
        ),
    )
    if error is not None:
        logger.warning("Template test mail failed (%s)", error.code)
        raise _email_unavailable(
            "Không gửi được thư thử lúc này. Nội dung mẫu vẫn lưu được bình thường."
        )
