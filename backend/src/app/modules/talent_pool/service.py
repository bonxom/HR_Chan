import asyncio
from urllib.parse import quote
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.exceptions import AppError
from app.integrations.storage.client import StorageError
from app.modules.applications.review_schemas import CvPreviewOut
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.candidates.documents import CvRejected, extract_cv_text
from app.modules.candidates.envelope import EnvelopeFormatError, unpack
from app.modules.talent_pool import repository
from app.modules.talent_pool.schemas import (
    TalentPoolCountsOut,
    TalentPoolFilters,
    TalentPoolItemOut,
    TalentPoolListOut,
)


async def _audit(
    session: AsyncSession,
    actor_id: UUID,
    action: AuditAction,
    candidate_id: int | None = None,
) -> None:
    await record_event(
        session,
        AuditEventInput(
            action=action,
            outcome=AuditOutcome.SUCCESS,
            actor_id=actor_id,
            target_type="candidate",
            target_id=str(candidate_id) if candidate_id is not None else None,
        ),
    )


class TalentPoolService:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def list(self, actor_id: UUID, filters: TalentPoolFilters) -> TalentPoolListOut:
        now = clock.utcnow()
        active, expiring_soon, expired = await repository.count_by_expiry(self.session, now)
        rows, total = await repository.list_talent_pool(self.session, filters, now)
        items = [
            TalentPoolItemOut(
                consent_id=consent.id,
                candidate_id=candidate.id,
                full_name=candidate.full_name,
                email=candidate.email,
                phone=candidate.phone.strip(),
                application_id=application.id if application is not None else None,
                job_id=job.id if job is not None else None,
                job_title=job.title if job is not None else None,
                application_status=application.status if application is not None else None,
                ai_total_score=application.ai_total_score if application is not None else None,
                source=consent.source,
                policy_ver=consent.policy_ver,
                consented_at=consent.consented_at,
                expires_at=consent.expires_at,
                is_expired=consent.expires_at <= now,
                cv_original_name=cv.cv_original_name if cv is not None else None,
                cv_mime_type=cv.cv_mime_type if cv is not None else None,
            )
            for consent, candidate, application, job, cv in rows
        ]
        await _audit(self.session, actor_id, AuditAction.TALENT_POOL_LISTED)
        await self.session.commit()
        return TalentPoolListOut(
            items=items,
            total=total,
            page=filters.page,
            page_size=filters.page_size,
            counts=TalentPoolCountsOut(
                active=active,
                expiring_soon=expiring_soon,
                expired=expired,
            ),
        )

    async def _load_cv_bytes(self, candidate_id: int, storage):
        now = clock.utcnow()
        consent, cv = await repository.load_active_consent_cv(self.session, candidate_id, now)
        if consent is None:
            raise AppError(
                "Không tìm thấy ứng viên còn hạn trong kho tiềm năng",
                status_code=404,
                code="talent_pool_candidate_not_found",
            )
        if cv is None:
            raise AppError(
                "Không tìm thấy tệp CV của ứng viên",
                status_code=404,
                code="cv_not_found",
            )
        if storage is None:
            raise AppError("Kho CV chưa sẵn sàng", status_code=503, code="cv_unavailable")
        try:
            blob = await storage.get(cv.cv_storage_key)
            content, _ = unpack(blob)
        except (StorageError, OSError, EnvelopeFormatError):
            raise AppError("Không đọc được CV", status_code=503, code="cv_unavailable") from None
        filename = cv.cv_original_name.replace("\\", "/").split("/")[-1]
        return content, cv, filename

    async def download_cv(
        self, actor_id: UUID, candidate_id: int, storage
    ) -> tuple[bytes, str, dict[str, str]]:
        content, cv, filename = await self._load_cv_bytes(candidate_id, storage)
        headers = {
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename),
            "Cache-Control": "private, no-store",
        }
        await _audit(self.session, actor_id, AuditAction.TALENT_POOL_CV_DOWNLOADED, candidate_id)
        await self.session.commit()
        return content, cv.cv_mime_type, headers

    async def preview_cv(self, actor_id: UUID, candidate_id: int, storage) -> CvPreviewOut:
        content, _, filename = await self._load_cv_bytes(candidate_id, storage)
        try:
            extracted = await asyncio.to_thread(extract_cv_text, content, filename)
        except CvRejected as exc:
            raise AppError(exc.message, status_code=422, code="cv_unreadable") from None
        await _audit(self.session, actor_id, AuditAction.TALENT_POOL_CV_PREVIEWED, candidate_id)
        await self.session.commit()
        return CvPreviewOut(
            filename=filename,
            mime_type=extracted.mime_type,
            text=extracted.text,
            is_truncated=extracted.is_truncated,
        )
