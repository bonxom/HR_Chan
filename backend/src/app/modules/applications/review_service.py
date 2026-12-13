import asyncio
from urllib.parse import quote

from pydantic import ValidationError
from sqlalchemy import delete, null, select, text

from app.core import clock
from app.core.exceptions import AppError
from app.integrations.storage.client import StorageError
from app.modules.applications import review_repository as repository
from app.modules.applications.models import AiScoreStatus, ApplicationScore, ApplicationStatus
from app.modules.applications.review_schemas import CvPreviewOut
from app.modules.applications.screening_contracts import AiResult
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.candidates.documents import CvRejected, extract_cv_text
from app.modules.candidates.envelope import EnvelopeFormatError, unpack
from app.modules.interviews.models import Interview
from app.modules.notifications.service import NotificationService
from app.modules.recruitment.models import CriteriaSet


async def audit_access(session, actor_id, action, application_id=None):
    await record_event(
        session,
        AuditEventInput(
            action=action,
            outcome=AuditOutcome.SUCCESS,
            actor_id=actor_id,
            target_type="application",
            target_id=str(application_id) if application_id else None,
        ),
    )


def _saved_ai_result(application) -> AiResult | None:
    if application.ai_status == AiScoreStatus.PENDING or application.ai_result is None:
        return None
    try:
        return AiResult.model_validate(application.ai_result)
    except ValidationError:
        return None


def summary(
    application,
    candidate,
    job,
    criteria_set=None,
    ai_result: AiResult | None = None,
    ai_temporarily_unavailable=False,
):
    result = ai_result if ai_result is not None else _saved_ai_result(application)
    job_threshold = (
        result.job_threshold
        if result is not None
        else (criteria_set.auto_invite_threshold if criteria_set is not None else None)
    )
    return dict(
        id=application.id,
        job_id=job.id,
        job_title=job.title,
        full_name=candidate.full_name,
        email=candidate.email,
        submitted_at=application.submitted_at,
        status=application.status,
        ai_status=application.ai_status,
        ai_budget_waiting_since=application.ai_budget_waiting_since,
        ai_temporarily_unavailable=(
            ai_temporarily_unavailable if application.ai_status == AiScoreStatus.PENDING else False
        ),
        ai_total_score=application.ai_total_score,
        job_threshold=job_threshold,
        recommendation=result.recommendation.value if result is not None else None,
        review_due_at=application.review_due_at,
        email_issue=application.email_issue,
        version=application.version,
    )


class ApplicationReviewService:
    def __init__(self, session, ai_usage_meter=None):
        self.session = session
        self.ai_usage_meter = ai_usage_meter

    async def _ai_unavailable(self):
        from app.modules.ai_usage.contracts import AiBudgetDenied, AiUsageError

        meter = self.ai_usage_meter
        if meter is None:
            return False
        try:
            await meter.check_admission()
            return False
        except AiBudgetDenied:
            return False
        except AiUsageError:
            return True

    async def retry_ai(self, actor_id, application_id, version):
        from app.modules.ai_usage.contracts import AiBudgetUnverifiable

        # Metadata/network and accounting checks must finish before locking the
        # application. The worker still reserves atomically for every actual call.
        if self.ai_usage_meter is None:
            raise AiBudgetUnverifiable()
        await self.ai_usage_meter.check_admission()
        try:
            application, _, cv, _ = await self._load(application_id, lock=True)
            if application.version != version:
                raise AppError("Hồ sơ đã thay đổi, vui lòng tải lại", 409, "version_conflict")
            if (
                application.status != ApplicationStatus.PENDING_HR_REVIEW
                or application.ai_status not in {AiScoreStatus.NEEDS_REVIEW, AiScoreStatus.FAILED}
            ):
                raise AppError(
                    "Hồ sơ không ở trạng thái cho phép chấm lại AI",
                    409,
                    "invalid_application_state",
                )
            now = clock.utcnow()
            if application.ai_claim_token is not None and application.ai_claim_expires_at > now:
                raise AppError("Hồ sơ đang được AI xử lý", 409, "invalid_application_state")
            if cv.cv_scan_status.value != "CLEAN":
                raise AppError("CV chưa sẵn sàng để chấm lại", 409, "cv_unavailable")
            await self.session.execute(
                text("SELECT set_config('app.actor_id', :actor, true)"), {"actor": str(actor_id)}
            )
            application.status = ApplicationStatus.SCORING
            application.ai_status = AiScoreStatus.PENDING
            application.ai_total_score = application.ai_failure_reason = None
            application.ai_result = null()
            application.ai_attempt_count = 0
            application.ai_next_attempt_at = now
            application.ai_claim_token = application.ai_claim_expires_at = None
            application.ai_budget_waiting_since = None
            application.version += 1
            application.updated_at = now
            await self.session.execute(
                delete(ApplicationScore).where(ApplicationScore.application_id == application_id)
            )
            await audit_access(
                self.session, actor_id, AuditAction.APPLICATION_AI_RETRY_REQUESTED, application_id
            )
            result = dict(
                application_id=application_id,
                status=application.status,
                ai_status=application.ai_status,
                version=application.version,
            )
            await self.session.commit()
            return result
        except Exception:
            await self.session.rollback()
            raise

    async def _load(self, application_id, *, lock=False):
        row = await repository.joined_application(self.session, application_id, lock=lock)
        if row is None:
            raise AppError("Không tìm thấy hồ sơ", 404, "application_not_found")
        return row

    async def list(self, actor_id, filters):
        rows, total = await repository.list_applications(self.session, filters, clock.utcnow())
        unavailable = (
            await self._ai_unavailable()
            if any(row[0].ai_status == AiScoreStatus.PENDING for row in rows)
            else False
        )
        result = dict(
            items=[summary(*row, ai_temporarily_unavailable=unavailable) for row in rows],
            total=total,
            page=filters.page,
            page_size=filters.page_size,
        )
        await audit_access(self.session, actor_id, AuditAction.APPLICATION_LISTED)
        await self.session.commit()
        return result

    async def counts(self, actor_id):
        by_status = {status: 0 for status in ApplicationStatus}
        overdue = 0
        for status, total, late in await repository.count_by_status(self.session, clock.utcnow()):
            by_status[ApplicationStatus(status)] = total
            overdue += late
        await audit_access(self.session, actor_id, AuditAction.APPLICATION_LISTED)
        await self.session.commit()
        return dict(total=sum(by_status.values()), overdue=overdue, by_status=by_status)

    async def detail(self, actor_id, application_id):
        application, candidate, cv, job = await self._load(application_id)
        criteria_set = (
            await self.session.get(CriteriaSet, application.criteria_set_id)
            if application.criteria_set_id is not None
            else None
        )
        ai_result = _saved_ai_result(application)
        quotes = (
            {item.criterion_id: item.evidence_quote for item in ai_result.criteria}
            if ai_result is not None
            else {}
        )
        unavailable = (
            await self._ai_unavailable()
            if application.ai_status == AiScoreStatus.PENDING
            else False
        )
        result = summary(
            application,
            candidate,
            job,
            criteria_set,
            ai_result,
            ai_temporarily_unavailable=unavailable,
        )
        explanations = []
        for score, criterion in await repository.score_explanations(self.session, application_id):
            item = dict(
                criterion_id=criterion.id,
                name=criterion.name,
                is_mandatory=criterion.is_mandatory,
                score=score.score,
                weight_snapshot=score.weight_snapshot,
                ai_comment=score.ai_comment,
                evidence_quote=quotes.get(criterion.id),
            )
            if criterion.is_mandatory:
                item.update(min_score=criterion.min_score, meets_mandatory=score.meets_mandatory)
            explanations.append(item)
        history = []
        for event in await repository.status_history(self.session, application_id):
            change = event.event_metadata.get("changes", {}).get("status", {})
            history.append(dict(at=event.timestamp, actor_id=event.actor_id, **change))
        result.update(
            candidate=dict(
                id=candidate.id,
                full_name=candidate.full_name,
                email=candidate.email,
                phone=candidate.phone,
            ),
            parsed_data=cv.parsed_data,
            criteria_set_id=application.criteria_set_id,
            criteria_version_no=(
                ai_result.criteria_version_no
                if ai_result is not None
                else (criteria_set.version_no if criteria_set is not None else None)
            ),
            ai_failure_reason=application.ai_failure_reason,
            ai_model=ai_result.model if ai_result is not None else None,
            ai_scored_at=ai_result.scored_at if ai_result is not None else None,
            ai_reason_codes=(
                [code.value for code in ai_result.reason_codes] if ai_result is not None else []
            ),
            hr_note=application.hr_note,
            cv_mime_type=cv.cv_mime_type,
            scores=explanations,
            status_history=history,
        )
        interview = await self.session.scalar(
            select(Interview)
            .where(Interview.application_id == application_id)
            .order_by(Interview.id.desc())
            .limit(1)
        )
        result["interview"] = (
            {
                "id": interview.id,
                "status": interview.status,
                "needs_manual_calendar_fix": interview.needs_manual_calendar_fix,
            }
            if interview is not None
            else None
        )
        from app.modules.probation.offer_service import load_offer_summary

        result["probation_offer"] = await load_offer_summary(self.session, application_id)
        await audit_access(self.session, actor_id, AuditAction.APPLICATION_VIEWED, application_id)
        await self.session.commit()
        return result

    async def _load_cv_bytes(self, application_id, storage):
        _, _, cv, _ = await self._load(application_id)
        if storage is None:
            raise AppError("Kho CV chưa sẵn sàng", 503, "cv_unavailable")
        try:
            blob = await storage.get(cv.cv_storage_key)
            content, _ = unpack(blob)
        except (StorageError, OSError, EnvelopeFormatError):
            raise AppError("Không đọc được CV", 503, "cv_unavailable") from None
        filename = cv.cv_original_name.replace("\\", "/").split("/")[-1]
        return content, cv, filename

    async def download_cv(self, actor_id, application_id, storage):
        content, cv, filename = await self._load_cv_bytes(application_id, storage)
        headers = {
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename),
            "Cache-Control": "private, no-store",
        }
        await audit_access(
            self.session, actor_id, AuditAction.APPLICATION_CV_DOWNLOADED, application_id
        )
        await self.session.commit()
        return content, cv.cv_mime_type, headers

    async def preview_cv(self, actor_id, application_id, storage) -> CvPreviewOut:
        content, _, filename = await self._load_cv_bytes(application_id, storage)
        try:
            extracted = await asyncio.to_thread(extract_cv_text, content, filename)
        except CvRejected as exc:
            raise AppError(exc.message, 422, "cv_unreadable") from None
        await audit_access(
            self.session, actor_id, AuditAction.APPLICATION_CV_PREVIEWED, application_id
        )
        await self.session.commit()
        return CvPreviewOut(
            filename=filename,
            mime_type=extracted.mime_type,
            text=extracted.text,
            is_truncated=extracted.is_truncated,
        )

    async def reject(self, actor_id, application_id, payload, settings):
        try:
            application, candidate, _, job = await self._load(application_id, lock=True)
            if application.version != payload.version:
                raise AppError("Hồ sơ đã thay đổi, vui lòng tải lại", 409, "version_conflict")
            if application.status != ApplicationStatus.PENDING_HR_REVIEW:
                raise AppError("Hồ sơ không còn chờ xét duyệt", 409, "invalid_application_state")
            now = clock.utcnow()
            await NotificationService(settings).enqueue(
                self.session,
                template_code="REJECT_THANK_YOU",
                to=candidate.email,
                vars=dict(
                    full_name=candidate.full_name,
                    job_title=job.title,
                ),
                application_id=application_id,
            )
            await self.session.execute(
                text("SELECT set_config('app.actor_id', :actor, true)"), {"actor": str(actor_id)}
            )
            application.status = ApplicationStatus.REJECTED
            application.decided_by = actor_id
            application.decided_at = application.updated_at = now
            application.reject_reason_code = payload.reason_code.value
            application.reject_reason_text = payload.reason_text
            application.version += 1
            await audit_access(
                self.session, actor_id, AuditAction.APPLICATION_REJECTED, application_id
            )
            result = dict(
                application_id=application_id,
                status=application.status,
                version=application.version,
            )
            await self.session.commit()
            return result
        except Exception:
            await self.session.rollback()
            raise
