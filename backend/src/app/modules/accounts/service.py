"""Account lifecycle services. Each service owns its transaction boundaries."""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.config import Settings
from app.core.exceptions import AppError, Failure, failure
from app.core.pagination import CursorError, decode_cursor, encode_cursor
from app.integrations.email.client import EmailClient
from app.integrations.email.templates import password_link_url
from app.modules.accounts import repository
from app.modules.accounts.models import Account
from app.modules.accounts.rules import (
    PROBATION_ROLE,
    AccountStatus,
    AccountType,
    EmployeeRole,
    RuleViolation,
    ensure_company_email,
    validate_account_roles,
    validate_employee_roles,
    validate_full_name,
    validate_page_size,
    validate_password,
    validate_reason,
)
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.auth import password_links, recovery_otp, sessions
from app.modules.auth.models import PasswordLinkPurpose
from app.modules.auth.passwords import hash_password_async
from app.modules.auth.rate_limits import LimitRule, consume
from app.modules.auth.tokens import limiter_identifier
from app.modules.departments.models import Department
from app.modules.notifications.schemas import TemplateCode
from app.modules.notifications.service import NotificationService
from app.modules.probation import repository as probation_repository

# Thư tài khoản đi qua hộp thư đi: "queued" nghĩa là đã ghi vào outbox cùng giao dịch,
# worker sẽ gửi sau; không bao giờ báo "đã gửi" trước khi worker gửi xong.
EMAIL_QUEUED = "queued"

INVALID_LINK_MESSAGE = "This password link is invalid or has expired. Request a new email."
EMAIL_UNAVAILABLE_MESSAGE = (
    "Email is temporarily unavailable; nothing was changed. Try again later."
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AccountDeliveryResult:
    account: Account
    email_delivery: str


def invalid_link() -> Failure:
    return failure(400, "invalid_password_link", INVALID_LINK_MESSAGE)


def email_unavailable() -> Failure:
    return failure(503, "email_unavailable", EMAIL_UNAVAILABLE_MESSAGE)


class LinkEmailNotQueued(Exception):
    """The link email could not be written to the outbox; the caller must roll back."""


async def _queue_link_email(
    session: AsyncSession,
    account: Account,
    token: str,
    purpose: PasswordLinkPurpose,
    *,
    settings: Settings,
) -> str:
    """Write the link email to the outbox in the caller's (uncommitted) transaction.

    The link is a secret variable: encrypted while queued, removed after delivery.
    Any failure (missing template, missing OUTBOX_ENCRYPTION_KEY, invalid recipient)
    raises ``LinkEmailNotQueued`` so the whole operation is rolled back.
    """
    if purpose is PasswordLinkPurpose.INVITATION:
        template = TemplateCode.ACCOUNT_INVITATION
        ttl = {"ttl_hours": str(max(1, settings.invitation_ttl_seconds // 3600))}
    else:
        template = TemplateCode.PASSWORD_RECOVERY
        ttl = {"ttl_minutes": str(max(1, settings.recovery_ttl_seconds // 60))}
    try:
        await NotificationService(settings).enqueue(
            session,
            template_code=template,
            to=account.email,
            vars={
                "full_name": account.full_name,
                "set_password_url": password_link_url(settings.frontend_url, token),
                **ttl,
            },
            user_id=account.id,
            secret_vars=frozenset({"set_password_url"}),
        )
    except (AppError, LookupError, ValueError) as exc:
        logger.error("Account email could not be queued (%s)", type(exc).__name__)
        raise LinkEmailNotQueued from None
    return EMAIL_QUEUED


def _probation_role_managed() -> Failure:
    return failure(
        409,
        "probation_role_managed",
        "Vai trò Nhân viên thử việc chỉ được cấp qua Cấp tài khoản thử việc và chỉ được "
        "thay sau kết luận, tại trang Tài khoản thử việc chờ xử lý",
    )


async def create_account(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID | None,
    full_name: str,
    email: str,
    account_type: AccountType,
    roles: list[str],
    settings: Settings,
    email_client: EmailClient | None,
    now: datetime | None = None,
    department_id: int | None = None,
) -> AccountDeliveryResult | Failure:
    moment = now or clock.utcnow()
    try:
        normalized_email = ensure_company_email(email, settings)
        validated_name = validate_full_name(full_name)
        validated_roles = validate_account_roles(account_type, roles)
    except RuleViolation as exc:
        return failure(400, "invalid_account", str(exc))
    if EmployeeRole.PROBATION in validated_roles:
        # BR30: tài khoản thử việc chỉ sinh ra qua Cấp tài khoản thử việc.
        return _probation_role_managed()
    if department_id is not None:
        department = await session.get(Department, department_id)
        if AccountType(account_type) is AccountType.ADMIN or department is None:
            return failure(400, "invalid_account", "Department is not valid for this account")

    await repository.acquire_administration_lock(session)
    if await repository.get_by_email(session, normalized_email) is not None:
        await session.rollback()
        return failure(409, "duplicate_email", "An account with this email already exists")

    account = Account(
        full_name=validated_name,
        email=normalized_email,
        account_type=AccountType(account_type),
        roles=[role.value for role in validated_roles],
        status=AccountStatus.PENDING_SETUP,
        password_hash=None,
        department_id=department_id,
    )
    try:
        await repository.add_account(session, account)
    except IntegrityError:
        await session.rollback()
        return failure(409, "duplicate_email", "An account with this email already exists")

    _, token = await password_links.create_link(
        session,
        account.id,
        PasswordLinkPurpose.INVITATION,
        settings=settings,
        now=moment,
    )
    await record_event(
        session,
        AuditEventInput(
            action=AuditAction.ACCOUNT_CREATED,
            outcome=AuditOutcome.SUCCESS,
            actor_id=actor_id,
            target_type="account",
            target_id=str(account.id),
            metadata={"roles": account.roles, "status": account.status.value},
        ),
    )
    # Tài khoản, liên kết, nhật ký và thư mời cùng một giao dịch: không xếp được thư
    # thì không tạo gì cả.
    try:
        delivery = await _queue_link_email(
            session, account, token, PasswordLinkPurpose.INVITATION, settings=settings
        )
    except LinkEmailNotQueued:
        await session.rollback()
        return email_unavailable()
    await session.commit()
    return AccountDeliveryResult(account=account, email_delivery=delivery)


async def bootstrap_admin(
    session: AsyncSession,
    *,
    full_name: str,
    email: str,
    settings: Settings,
    email_client: EmailClient | None,
    now: datetime | None = None,
) -> AccountDeliveryResult | Failure:
    """Create the first Admin; only valid while no Admin account row exists."""
    moment = now or clock.utcnow()
    try:
        normalized_email = ensure_company_email(email, settings)
        validated_name = validate_full_name(full_name)
    except RuleViolation as exc:
        return failure(400, "invalid_account", str(exc))

    await repository.acquire_administration_lock(session)
    if await repository.admin_exists(session):
        await session.rollback()
        return failure(
            409, "admin_already_exists", "An Admin account already exists; bootstrap refused"
        )

    account = Account(
        full_name=validated_name,
        email=normalized_email,
        account_type=AccountType.ADMIN,
        roles=[],
        status=AccountStatus.PENDING_SETUP,
        password_hash=None,
    )
    try:
        await repository.add_account(session, account)
    except IntegrityError:
        await session.rollback()
        return failure(409, "duplicate_email", "An account with this email already exists")

    _, token = await password_links.create_link(
        session,
        account.id,
        PasswordLinkPurpose.INVITATION,
        settings=settings,
        now=moment,
    )
    await record_event(
        session,
        AuditEventInput(
            action=AuditAction.ACCOUNT_CREATED,
            outcome=AuditOutcome.SUCCESS,
            target_type="account",
            target_id=str(account.id),
            metadata={"roles": [], "status": account.status.value},
        ),
    )
    try:
        delivery = await _queue_link_email(
            session, account, token, PasswordLinkPurpose.INVITATION, settings=settings
        )
    except LinkEmailNotQueued:
        await session.rollback()
        return email_unavailable()
    await session.commit()
    return AccountDeliveryResult(account=account, email_delivery=delivery)


async def request_password_email(
    session: AsyncSession,
    *,
    email: str,
    settings: Settings,
    email_client: EmailClient | None,
    client_ip: str | None = None,
    now: datetime | None = None,
) -> Failure | None:
    """Public recovery: identical outcome for every account state and delivery result."""
    moment = now or clock.utcnow()
    ip_decision = await consume(
        session,
        limiter_identifier(
            settings.require_limiter_secret(), "recovery-ip", client_ip or "unidentified"
        ),
        LimitRule(
            max_attempts=settings.recovery_ip_limit,
            window_seconds=settings.recovery_ip_window_seconds,
            block_seconds=settings.recovery_ip_block_seconds,
        ),
        moment,
    )
    if ip_decision.blocked:
        await session.commit()
        return failure(
            429, "rate_limited", "Too many requests", retry_after=ip_decision.retry_after
        )

    try:
        normalized_email = ensure_company_email(email, settings)
    except RuleViolation:
        await session.commit()
        return None

    account = await repository.get_by_email(session, normalized_email, for_update=True)
    # Tài khoản Admin do hệ thống công ty quản lý: không gửi gì, vẫn trả lời chung.
    if (
        account is None
        or account.account_type is AccountType.ADMIN
        or account.status
        not in (
            AccountStatus.PENDING_SETUP,
            AccountStatus.PASSWORD_RESET_REQUIRED,
            AccountStatus.ACTIVE,
        )
    ):
        await session.commit()
        return None

    retry_after = await password_links.reserve_email_quota(
        session, account.id, settings=settings, now=moment
    )
    if retry_after is not None:
        await session.commit()
        return None

    purpose = password_links.purpose_for_status(account.status)
    await record_event(
        session,
        AuditEventInput(
            action=AuditAction.PASSWORD_RECOVERY_REQUESTED,
            outcome=AuditOutcome.SUCCESS,
            target_type="account",
            target_id=str(account.id),
            metadata={"purpose": purpose.value},
        ),
    )
    try:
        if settings.email_provisioning_mode == "gmail-alias":
            await recovery_otp.issue(session, account, settings, moment)
        else:
            _, token = await password_links.create_link(
                session, account.id, purpose, settings=settings, now=moment
            )
            await _queue_link_email(session, account, token, purpose, settings=settings)
    except (LinkEmailNotQueued, AppError, LookupError, ValueError):
        # Luôn trả cùng một kết quả chung để không lộ tài khoản; không tạo liên kết treo.
        await session.rollback()
        return None
    await session.commit()
    return None


async def resend_invitation(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    account_id: uuid.UUID,
    settings: Settings,
    email_client: EmailClient | None,
    now: datetime | None = None,
) -> AccountDeliveryResult | Failure:
    moment = now or clock.utcnow()
    account = await repository.get_by_id(session, account_id, for_update=True)
    if account is None:
        await session.rollback()
        return failure(404, "account_not_found", "Account not found")
    if account.status not in (
        AccountStatus.PENDING_SETUP,
        AccountStatus.PASSWORD_RESET_REQUIRED,
    ):
        await session.rollback()
        return failure(
            409,
            "invalid_status_transition",
            "Invitations can only be resent for accounts awaiting setup or reset",
        )

    retry_after = await password_links.reserve_email_quota(
        session, account.id, settings=settings, now=moment
    )
    if retry_after is not None:
        await session.commit()
        return failure(
            429,
            "rate_limited",
            "Please wait before requesting another email",
            retry_after=retry_after,
        )

    purpose = password_links.purpose_for_status(account.status)
    _, token = await password_links.create_link(
        session, account.id, purpose, settings=settings, now=moment
    )
    await record_event(
        session,
        AuditEventInput(
            action=AuditAction.ACCOUNT_INVITATION_RESENT,
            outcome=AuditOutcome.SUCCESS,
            actor_id=actor_id,
            target_type="account",
            target_id=str(account.id),
            metadata={"purpose": purpose.value},
        ),
    )
    try:
        delivery = await _queue_link_email(session, account, token, purpose, settings=settings)
    except LinkEmailNotQueued:
        await session.rollback()
        return email_unavailable()
    await session.commit()
    return AccountDeliveryResult(account=account, email_delivery=delivery)


async def complete_password_link(
    session: AsyncSession,
    *,
    token: str,
    new_password: str,
    settings: Settings,
    now: datetime | None = None,
) -> Account | Failure:
    moment = now or clock.utcnow()
    try:
        validated_password = validate_password(new_password)
    except RuleViolation as exc:
        return failure(400, "invalid_password", str(exc))

    account_id = await password_links.peek_link_account_id(session, token)
    if account_id is None:
        await session.rollback()
        return invalid_link()

    # Lock ordering: account, then password link.
    account = await repository.get_by_id(session, account_id, for_update=True)
    link = await password_links.lock_link(session, token)
    if account is None or link is None or not password_links.link_is_usable(link, moment):
        await session.rollback()
        return invalid_link()

    eligible_statuses = (
        (AccountStatus.PENDING_SETUP,)
        if link.purpose is PasswordLinkPurpose.INVITATION
        else (AccountStatus.ACTIVE, AccountStatus.PASSWORD_RESET_REQUIRED)
    )
    if account.status not in eligible_statuses:
        await session.rollback()
        return invalid_link()

    link.consumed_at = moment
    return await _finish_password(session, account, validated_password, moment, link.purpose)


async def complete_password_otp(session, *, email, code, new_password, settings):
    rejected = failure(400, "invalid_password_otp", "Mã xác thực không hợp lệ hoặc đã hết hạn.")
    if settings.email_provisioning_mode != "gmail-alias":
        return rejected
    try:
        normalized = ensure_company_email(email, settings)
    except RuleViolation:
        return rejected
    try:
        validated = validate_password(new_password)
    except RuleViolation as exc:
        return failure(400, "invalid_password", str(exc))
    moment = clock.utcnow()
    account = await repository.get_by_email(session, normalized, for_update=True)
    if (
        account is None
        or account.account_type == AccountType.ADMIN
        or account.status
        not in (
            AccountStatus.PENDING_SETUP,
            AccountStatus.ACTIVE,
            AccountStatus.PASSWORD_RESET_REQUIRED,
        )
        or not await recovery_otp.consume(session, account, code, settings, moment)
    ):
        await session.commit()
        return rejected
    purpose = password_links.purpose_for_status(account.status)
    return await _finish_password(session, account, validated, moment, purpose)


async def _finish_password(session, account, validated_password, moment, purpose):
    account.password_hash = await hash_password_async(validated_password)
    account.status = AccountStatus.ACTIVE
    await password_links.invalidate_outstanding(session, account.id, now=moment)
    await sessions.revoke_all_sessions(
        session,
        account.id,
        now=moment,
        reason=sessions.REASON_PASSWORD_RESET,
    )
    await record_event(
        session,
        AuditEventInput(
            action=AuditAction.PASSWORD_SETUP,
            outcome=AuditOutcome.SUCCESS,
            target_type="account",
            target_id=str(account.id),
            metadata={"purpose": purpose.value},
        ),
    )
    await session.commit()
    return account


@dataclass(frozen=True)
class AccountPage:
    items: list[Account]
    next_cursor: str | None


def _forbidden() -> Failure:
    return failure(403, "forbidden", "Administrator permission required")


async def live_admin(session: AsyncSession, actor_id: uuid.UUID) -> Account | None:
    """Revalidate the actor after the administration lock, never trusting a stale principal."""
    actor = await repository.get_by_id(session, actor_id, for_update=True)
    if (
        actor is None
        or actor.account_type is not AccountType.ADMIN
        or actor.status is not AccountStatus.ACTIVE
    ):
        return None
    return actor


async def list_accounts(
    session: AsyncSession,
    *,
    cursor: str | None = None,
    limit: int = 25,
    status: AccountStatus | None = None,
    account_type: AccountType | None = None,
) -> AccountPage | Failure:
    try:
        page_size = validate_page_size(limit)
        decoded = decode_cursor(cursor) if cursor else None
    except (CursorError, RuleViolation) as exc:
        return failure(400, "invalid_cursor", str(exc))

    rows, has_more = await repository.list_accounts(
        session,
        limit=page_size,
        cursor=decoded,
        status=status,
        account_type=account_type,
    )
    next_cursor = encode_cursor(rows[-1].created_at, rows[-1].id) if has_more and rows else None
    return AccountPage(items=rows, next_cursor=next_cursor)


async def replace_roles(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    account_id: uuid.UUID,
    roles: list[EmployeeRole],
) -> Account | Failure:
    await repository.acquire_administration_lock(session)
    if await live_admin(session, actor_id) is None:
        await session.rollback()
        return _forbidden()

    target = await repository.get_by_id(session, account_id, for_update=True)
    if target is None:
        await session.rollback()
        return failure(404, "account_not_found", "Account not found")
    if target.account_type is not AccountType.EMPLOYEE:
        await session.rollback()
        return failure(
            409, "invalid_account_type", "Employee roles apply only to employee accounts"
        )
    try:
        validated = validate_employee_roles([role.value for role in roles])
    except RuleViolation as exc:
        await session.rollback()
        return failure(400, "invalid_roles", str(exc))
    if PROBATION_ROLE in target.roles or PROBATION_ROLE in validated:
        # BR30: vai trò Nhân viên thử việc chỉ cấp qua Cấp tài khoản thử việc và chỉ gỡ
        # sau kết luận, qua trang "Tài khoản thử việc chờ xử lý".
        await session.rollback()
        return _probation_role_managed()

    await apply_roles(session, actor_id=actor_id, target=target, roles=validated)
    await session.commit()
    return target


async def apply_roles(
    session: AsyncSession, *, actor_id: uuid.UUID, target: Account, roles: list[EmployeeRole]
) -> None:
    """Replace roles and audit, in the caller's transaction (caller checked the rules)."""
    previous_roles = list(target.roles)
    target.roles = [role.value for role in roles]
    await record_event(
        session,
        AuditEventInput(
            action=AuditAction.ACCOUNT_ROLES_REPLACED,
            outcome=AuditOutcome.SUCCESS,
            actor_id=actor_id,
            target_type="account",
            target_id=str(target.id),
            metadata={"roles": target.roles, "previous_roles": previous_roles},
        ),
    )


async def lock_account(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    account_id: uuid.UUID,
    reason: str,
    now: datetime | None = None,
) -> Account | Failure:
    moment = now or clock.utcnow()
    try:
        validated_reason = validate_reason(reason)
    except RuleViolation as exc:
        return failure(400, "invalid_reason", str(exc))

    await repository.acquire_administration_lock(session)
    if await live_admin(session, actor_id) is None:
        await session.rollback()
        return _forbidden()
    if actor_id == account_id:
        await session.rollback()
        return failure(
            409,
            "self_administration_forbidden",
            "Administrators cannot lock or disable their own account",
        )

    target = await repository.get_by_id(session, account_id, for_update=True)
    if target is None:
        await session.rollback()
        return failure(404, "account_not_found", "Account not found")
    if target.status in (AccountStatus.LOCKED, AccountStatus.DISABLED):
        await session.rollback()
        return failure(
            409, "invalid_status_transition", "Account cannot be locked from its current status"
        )
    if (
        target.account_type is AccountType.ADMIN
        and target.status is AccountStatus.ACTIVE
        and await repository.active_admin_count(session) <= 1
    ):
        await session.rollback()
        return failure(
            409, "final_admin_protected", "The final active Administrator cannot be locked"
        )

    await apply_lock(session, actor_id=actor_id, target=target, reason=validated_reason, now=moment)
    await session.commit()
    return target


async def apply_lock(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID | None,
    target: Account,
    reason: str,
    now: datetime,
) -> None:
    """Lock, end sessions, void password links and audit, in the caller's transaction.

    ``actor_id`` is None when the worker locks (BR44 auto-lock after a failed probation).
    """
    previous_status = target.status
    target.status = AccountStatus.LOCKED
    await sessions.revoke_all_sessions(session, target.id, now=now, reason=sessions.REASON_LOCKED)
    await password_links.invalidate_outstanding(session, target.id, now=now)
    await record_event(
        session,
        AuditEventInput(
            action=AuditAction.ACCOUNT_LOCKED,
            outcome=AuditOutcome.SUCCESS,
            actor_id=actor_id,
            target_type="account",
            target_id=str(target.id),
            metadata={"reason": reason, "previous_status": previous_status.value},
        ),
    )


async def disable_account(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    account_id: uuid.UUID,
    reason: str,
    now: datetime | None = None,
) -> Account | Failure:
    moment = now or clock.utcnow()
    try:
        validated_reason = validate_reason(reason)
    except RuleViolation as exc:
        return failure(400, "invalid_reason", str(exc))

    await repository.acquire_administration_lock(session)
    if await live_admin(session, actor_id) is None:
        await session.rollback()
        return _forbidden()
    if actor_id == account_id:
        await session.rollback()
        return failure(
            409,
            "self_administration_forbidden",
            "Administrators cannot lock or disable their own account",
        )

    target = await repository.get_by_id(session, account_id, for_update=True)
    if target is None:
        await session.rollback()
        return failure(404, "account_not_found", "Account not found")
    if target.status is AccountStatus.DISABLED:
        await session.rollback()
        return failure(409, "invalid_status_transition", "Account is already disabled")
    if (
        target.account_type is AccountType.ADMIN
        and target.status is AccountStatus.ACTIVE
        and await repository.active_admin_count(session) <= 1
    ):
        await session.rollback()
        return failure(
            409, "final_admin_protected", "The final active Administrator cannot be disabled"
        )

    previous_status = target.status
    target.status = AccountStatus.DISABLED
    await sessions.revoke_all_sessions(
        session, target.id, now=moment, reason=sessions.REASON_DISABLED
    )
    await password_links.invalidate_outstanding(session, target.id, now=moment)
    await record_event(
        session,
        AuditEventInput(
            action=AuditAction.ACCOUNT_DISABLED,
            outcome=AuditOutcome.SUCCESS,
            actor_id=actor_id,
            target_type="account",
            target_id=str(target.id),
            metadata={"reason": validated_reason, "previous_status": previous_status.value},
        ),
    )
    await session.commit()
    return target


async def unlock_account(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    account_id: uuid.UUID,
    settings: Settings,
    email_client: EmailClient | None,
    now: datetime | None = None,
) -> AccountDeliveryResult | Failure:
    moment = now or clock.utcnow()
    await repository.acquire_administration_lock(session)
    if await live_admin(session, actor_id) is None:
        await session.rollback()
        return _forbidden()

    target = await repository.get_by_id(session, account_id, for_update=True)
    if target is None:
        await session.rollback()
        return failure(404, "account_not_found", "Account not found")
    if target.status is not AccountStatus.LOCKED:
        await session.rollback()
        return failure(409, "invalid_status_transition", "Only locked accounts can be unlocked")
    if PROBATION_ROLE in target.roles and await repository.has_concluded_probation(
        session, target.id
    ):
        # UC5.05/BR44: một tài khoản thử việc đã có kết luận không được mở khóa lại;
        # Admin xử lý tiếp bằng cách gán vai trò chính thức, không mở lại tài khoản thử việc.
        await session.rollback()
        return failure(
            409,
            "probation_concluded",
            "Tài khoản thử việc đã có kết luận nên không thể mở khóa",
        )

    target.status = AccountStatus.PASSWORD_RESET_REQUIRED
    target.password_hash = None
    await password_links.invalidate_outstanding(session, target.id, now=moment)
    _, token = await password_links.create_link(
        session,
        target.id,
        PasswordLinkPurpose.RECOVERY,
        settings=settings,
        now=moment,
    )
    await record_event(
        session,
        AuditEventInput(
            action=AuditAction.ACCOUNT_UNLOCKED,
            outcome=AuditOutcome.SUCCESS,
            actor_id=actor_id,
            target_type="account",
            target_id=str(target.id),
            metadata={"previous_status": AccountStatus.LOCKED.value},
        ),
    )
    try:
        delivery = await _queue_link_email(
            session, target, token, PasswordLinkPurpose.RECOVERY, settings=settings
        )
    except LinkEmailNotQueued:
        await session.rollback()
        return email_unavailable()
    await session.commit()
    return AccountDeliveryResult(account=target, email_delivery=delivery)


@dataclass(frozen=True)
class AccountUpdateResult:
    account: Account
    email_delivery: str | None


UPDATABLE_FIELDS = frozenset({"full_name", "email", "department_id"})


async def update_account(
    session: AsyncSession,
    *,
    actor_id: uuid.UUID,
    account_id: uuid.UUID,
    changes: dict[str, object],
    expected_updated_at: datetime,
    settings: Settings,
    now: datetime | None = None,
) -> AccountUpdateResult | Failure:
    """Sửa họ tên, email công ty, phòng ban (UC5.04).

    ``changes`` chỉ chứa trường Admin gửi lên. Đổi email kết thúc mọi phiên và gửi link
    đặt mật khẩu (hoặc thư mời nếu chưa thiết lập) tới email mới (BR36).
    """
    moment = now or clock.utcnow()
    unknown = set(changes) - UPDATABLE_FIELDS
    if unknown:
        return failure(400, "invalid_account", "Unknown account fields")
    try:
        if "full_name" in changes:
            changes["full_name"] = validate_full_name(changes["full_name"])
        if "email" in changes:
            changes["email"] = ensure_company_email(changes["email"], settings)
    except (RuleViolation, TypeError) as exc:
        return failure(400, "invalid_account", str(exc))

    await repository.acquire_administration_lock(session)
    if await live_admin(session, actor_id) is None:
        await session.rollback()
        return _forbidden()
    target = await repository.get_by_id(session, account_id, for_update=True)
    if target is None:
        await session.rollback()
        return failure(404, "account_not_found", "Account not found")
    if target.account_type is not AccountType.EMPLOYEE:
        await session.rollback()
        return failure(
            409,
            "invalid_account_type",
            "Chỉ sửa được tài khoản nhân viên; Admin do công ty mẹ quản lý",
        )
    if target.status is AccountStatus.DISABLED:
        await session.rollback()
        return failure(409, "invalid_status_transition", "Tài khoản đã vô hiệu hóa không sửa được")
    if target.updated_at != expected_updated_at:
        await session.rollback()
        return failure(
            409, "stale_account", "Tài khoản vừa được người khác sửa; hãy tải lại rồi thử lại"
        )

    changed = {field: value for field, value in changes.items() if getattr(target, field) != value}
    if not changed:
        # Commit (không rollback) để nhả khóa mà vẫn giữ dữ liệu đã nạp cho phản hồi.
        await session.commit()
        return AccountUpdateResult(account=target, email_delivery=None)

    if "department_id" in changed:
        new_department = changed["department_id"]
        if new_department is not None:
            department = await session.get(Department, new_department)
            if department is None or not department.is_active:
                await session.rollback()
                return failure(
                    400, "invalid_account", "Phòng ban không hợp lệ hoặc đã ngừng hoạt động"
                )
        ongoing = await probation_repository.ongoing_count_for_account(session, target.id)
        if ongoing:
            await session.rollback()
            return failure(
                409,
                "probation_in_progress",
                f"Tài khoản đang gắn với {ongoing} đợt thử việc chưa kết luận; "
                "chỉ đổi phòng ban sau khi các đợt đó kết luận",
            )
    if "email" in changed:
        existing = await repository.get_by_email(session, changed["email"])
        if existing is not None and existing.id != target.id:
            await session.rollback()
            return failure(409, "duplicate_email", "An account with this email already exists")

    previous_department = target.department_id
    for field, value in changed.items():
        setattr(target, field, value)

    token: str | None = None
    purpose: PasswordLinkPurpose | None = None
    if "email" in changed:
        await sessions.revoke_all_sessions(
            session, target.id, now=moment, reason=sessions.REASON_EMAIL_CHANGE
        )
        await password_links.invalidate_outstanding(session, target.id, now=moment)
        if target.status is AccountStatus.PENDING_SETUP:
            purpose = PasswordLinkPurpose.INVITATION
        elif target.status in (AccountStatus.ACTIVE, AccountStatus.PASSWORD_RESET_REQUIRED):
            target.status = AccountStatus.PASSWORD_RESET_REQUIRED
            target.password_hash = None
            purpose = PasswordLinkPurpose.RECOVERY
        # LOCKED: chỉ đổi email; link gửi khi mở khóa.
        if purpose is not None:
            _, token = await password_links.create_link(
                session, target.id, purpose, settings=settings, now=moment
            )

    metadata: dict[str, object] = {"changed_fields": sorted(changed)}
    if "department_id" in changed:
        metadata["changes"] = {
            "department_id": {"before": previous_department, "after": target.department_id}
        }
    await record_event(
        session,
        AuditEventInput(
            action=AuditAction.ACCOUNT_UPDATED,
            outcome=AuditOutcome.SUCCESS,
            actor_id=actor_id,
            target_type="account",
            target_id=str(target.id),
            metadata=metadata,
        ),
    )
    delivery: str | None = None
    if token is not None and purpose is not None:
        try:
            delivery = await _queue_link_email(session, target, token, purpose, settings=settings)
        except LinkEmailNotQueued:
            await session.rollback()
            return email_unavailable()
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        return failure(409, "duplicate_email", "An account with this email already exists")
    return AccountUpdateResult(account=target, email_delivery=delivery)
