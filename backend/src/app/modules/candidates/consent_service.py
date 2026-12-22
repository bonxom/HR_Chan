"""Atomic talent-pool consent recording at verified application submission."""

from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.candidates.consent_models import ConsentSource, TalentPoolConsent
from app.modules.responses.consent_policy import policy_text
from app.modules.settings.repository import TALENT_POOL_MONTHS, get_int


def _grant_snapshot(grant: TalentPoolConsent | None) -> dict | None:
    if grant is None:
        return None
    return {
        "id": grant.id,
        "application_id": grant.application_id,
        "source": grant.source.value,
        "policy_ver": grant.policy_ver,
        "consented_at": grant.consented_at.isoformat(),
        "expires_at": grant.expires_at.isoformat(),
        "revoked_at": grant.revoked_at.isoformat() if grant.revoked_at else None,
    }


async def grant_submission_consent(
    session: AsyncSession,
    settings: Settings,
    *,
    candidate_id: int,
    application_id: int,
    agreed_months: int,
    now: datetime,
) -> TalentPoolConsent:
    """Create or refresh the candidate's active talent-pool consent in the caller's transaction.

    Caller must already hold a row lock on ``candidates`` for ``candidate_id`` so concurrent
    applications by the same candidate serialize cleanly against ``talent_pool_one_active``.
    ``agreed_months`` is the retention period shown to the candidate; a different current
    setting raises 409 ``consent_changed`` and the caller rolls everything back.
    """
    months = await get_int(session, TALENT_POOL_MONTHS)
    if agreed_months != months:
        # Admin đổi thời hạn giữa chừng: không lưu khác mức ứng viên đã đồng ý.
        raise AppError(
            f"Thời hạn lưu hồ sơ đã đổi thành {months} tháng. Vui lòng xem và đồng ý lại.",
            status_code=409,
            code="consent_changed",
        )
    version = settings.talent_pool_policy_version
    display_policy = policy_text(version, months)

    expires_at = await session.scalar(
        text(
            "SELECT ((CAST(:at AS timestamptz) AT TIME ZONE 'Asia/Ho_Chi_Minh')"
            " + make_interval(months => :months)) AT TIME ZONE 'Asia/Ho_Chi_Minh'"
        ),
        {"at": now, "months": months},
    )

    grant = await session.scalar(
        select(TalentPoolConsent)
        .where(
            TalentPoolConsent.candidate_id == candidate_id,
            TalentPoolConsent.revoked_at.is_(None),
        )
        .execution_options(populate_existing=True)
    )
    before = _grant_snapshot(grant)
    if grant is None:
        grant = TalentPoolConsent(candidate_id=candidate_id)
        session.add(grant)
    grant.application_id = application_id
    grant.source = ConsentSource.SUBMISSION_FORM
    grant.policy_ver = version
    grant.consented_at = now
    grant.expires_at = expires_at
    await session.flush()

    after = _grant_snapshot(grant)
    assert after is not None
    after.update(policy_text=display_policy, retention_months=months)
    await record_event(
        session,
        AuditEventInput(
            action=AuditAction.TALENT_POOL_CONSENT_GRANTED,
            outcome=AuditOutcome.SUCCESS,
            target_type="application",
            target_id=str(application_id),
            metadata={"changes": {"consent_id": grant.id, "before": before, "after": after}},
        ),
    )
    return grant
