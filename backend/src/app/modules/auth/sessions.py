"""Session lifecycle helpers shared by login, refresh, and administration."""

import uuid
from datetime import datetime, timedelta

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth.models import AuthSession
from app.modules.settings.repository import SESSION_IDLE_MINUTES, get_numeric

REASON_LOGOUT = "logout"
REASON_PASSWORD_CHANGE = "password_change"
REASON_PASSWORD_RESET = "password_reset"
REASON_LOCKED = "account_locked"
REASON_DISABLED = "account_disabled"
REASON_REPLAY = "refresh_replay"
REASON_EMAIL_CHANGE = "email_change"
DEFAULT_IDLE_MINUTES = 30


async def idle_timeout(session: AsyncSession) -> timedelta:
    """Current idle limit, applied to open sessions too.

    A missing row falls back to the default instead of failing: a configuration mistake
    must not lock everyone, including the Admin who can fix it, out of the system.
    """
    minutes = await get_numeric(session, SESSION_IDLE_MINUTES)
    return timedelta(minutes=int(minutes) if minutes is not None else DEFAULT_IDLE_MINUTES)


async def revoke_all_sessions(
    session: AsyncSession,
    account_id: uuid.UUID,
    *,
    now: datetime,
    reason: str,
    except_session_id: uuid.UUID | None = None,
) -> None:
    statement = update(AuthSession).where(
        AuthSession.account_id == account_id, AuthSession.revoked_at.is_(None)
    )
    if except_session_id is not None:
        statement = statement.where(AuthSession.id != except_session_id)
    await session.execute(statement.values(revoked_at=now, revoked_reason=reason))
