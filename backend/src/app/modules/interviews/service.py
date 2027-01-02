"""Lịch phỏng vấn, hồ sơ được giao và nhập kết quả phỏng vấn (đợt A)."""

import logging

from sqlalchemy import select, text

from app.core import clock
from app.core.exceptions import AppError
from app.modules.accounts.rules import AccountType, EmployeeRole
from app.modules.applications.models import ApplicationStatus
from app.modules.applications.review_service import (
    ApplicationReviewService,
    audit_access,
)
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.interviews import repository
from app.modules.interviews.calendar_operations import public_meet_link
from app.modules.interviews.models import Interview, InterviewResult, InterviewStatus, PassFail
from app.modules.interviews.schemas import Outcome
from app.modules.notifications.service import NotificationService

logger = logging.getLogger(__name__)

DECIDABLE = repository.GRADABLE_APPLICATION


def _is_hr(principal):
    return principal.account_type is AccountType.EMPLOYEE and EmployeeRole.HR in principal.roles


def _is_assigned_interviewer(principal, interview):
    """Chỉ người phỏng vấn được giao chấm điểm; HR chỉ xem kết quả."""
    return (
        EmployeeRole.INTERVIEWER in principal.roles
        and interview.interviewer_id == principal.account_id
    )


def _result_out(result):
    if result is None:
        return None
    outcome = Outcome.NO_SHOW if result.no_show else Outcome(result.result.value)
    return dict(
        outcome=outcome,
        comment=result.comment,
        evaluation=result.evaluation,
        entered_by=result.entered_by,
        entered_at=result.entered_at,
    )


def _can_enter(interview, application, result, now):
    return (
        result is None
        and interview.status == InterviewStatus.CONFIRMED
        and interview.start_at <= now
        and application.status in DECIDABLE
    )


# Cặp trạng thái buổi → hồ sơ mà HR còn xếp lại hoặc hủy được.
MANAGEABLE = {
    InterviewStatus.SCHEDULED: ApplicationStatus.INTERVIEW_INVITED,
    InterviewStatus.RESCHEDULE_REQUESTED: ApplicationStatus.INTERVIEW_INVITED,
    InterviewStatus.CONFIRMED: ApplicationStatus.INTERVIEW_CONFIRMED,
}


def can_manage(interview, application, result, now):
    """Chưa có kết quả, đúng cặp trạng thái và chưa bắt đầu.

    Yêu cầu đổi lịch chưa xử lý vẫn quản lý được dù giờ cũ đã qua, để hồ sơ không bị kẹt.
    """
    return (
        result is None
        and MANAGEABLE.get(interview.status) == application.status
        and (interview.start_at > now or interview.status == InterviewStatus.RESCHEDULE_REQUESTED)
    )


NO_DUE = {"reschedule_due_at": None, "result_due_at": None, "overdue": False}


def _summary(
    principal,
    interview,
    application,
    candidate,
    job,
    interviewer,
    result,
    now,
    manage=False,
    due=None,
):
    return dict(
        id=interview.id,
        application_id=application.id,
        start_at=interview.start_at,
        end_at=interview.end_at,
        status=interview.status,
        meet_link=public_meet_link(interview),
        calendar_provider=interview.calendar_provider,
        candidate_name=candidate.full_name,
        job_title=job.title,
        interviewer_id=interviewer.id,
        interviewer_name=interviewer.full_name,
        application_status=application.status,
        result=_result_out(result),
        can_enter_result=_is_assigned_interviewer(principal, interview)
        and _can_enter(interview, application, result, now),
        reschedule_note=interview.reschedule_note,
        application_version=application.version,
        can_manage=manage and can_manage(interview, application, result, now),
        **(due or NO_DUE),
    )


class InterviewService:
    def __init__(self, session):
        self.session = session

    async def list(self, principal, filters, interviewer_id=None):
        # Cùng một mốc now cho bộ lọc view và can_enter_result.
        now = clock.utcnow()
        rows, total = await repository.list_interviews(self.session, filters, now, interviewer_id)
        # Chỉ danh sách HR (không lọc theo người phỏng vấn) mới có thao tác quản lý; lời mời
        # đã quá hạn thì không xếp lại/hủy được (POST trả invitation_expired).
        manage = interviewer_id is None
        expired = (
            await repository.expired_invites(self.session, [row[0].id for row in rows], now)
            if manage
            else set()
        )
        dues = await repository.overdue_info(
            self.session, [(row[0], row[1], row[5]) for row in rows], now
        )
        return dict(
            items=[
                _summary(
                    principal,
                    *row,
                    now,
                    manage=manage and row[0].id not in expired,
                    due=dues.get(row[0].id),
                )
                for row in rows
            ],
            total=total,
            page=filters.page,
            page_size=filters.page_size,
        )

    async def _visible_row(self, principal, interview_id):
        """Chỉ HR hoặc người phỏng vấn được giao xem được buổi phỏng vấn."""
        row = await repository.interview_row(self.session, interview_id)
        if row is None:
            raise AppError("Không tìm thấy buổi phỏng vấn", 404, "interview_not_found")
        if not (_is_hr(principal) or row[0].interviewer_id == principal.account_id):
            raise AppError("Bạn không có quyền xem buổi phỏng vấn này", 403, "forbidden")
        return row

    async def detail(self, principal, interview_id):
        interview, application, candidate, job, interviewer, result = await self._visible_row(
            principal, interview_id
        )
        criteria = [
            dict(
                id=criterion.id,
                name=criterion.name,
                description=criterion.description,
                is_mandatory=criterion.is_mandatory,
                weight=criterion.weight,
                ai_score=score.score if score else None,
                ai_comment=score.ai_comment if score else None,
            )
            for criterion, score in await repository.criteria_with_scores(self.session, application)
        ]
        now = clock.utcnow()
        body = _summary(
            principal,
            interview,
            application,
            candidate,
            job,
            interviewer,
            result,
            now,
            manage=_is_hr(principal)
            and not await repository.expired_invites(self.session, [interview.id], now),
            due=(
                await repository.overdue_info(self.session, [(interview, application, result)], now)
            ).get(interview.id),
        )
        body.update(
            candidate=dict(
                full_name=candidate.full_name, email=candidate.email, phone=candidate.phone
            ),
            ai_total_score=application.ai_total_score,
            criteria=criteria,
        )
        await audit_access(
            self.session, principal.account_id, AuditAction.APPLICATION_VIEWED, application.id
        )
        await self.session.commit()
        return body

    async def download_cv(self, principal, interview_id, storage):
        interview, *_ = await self._visible_row(principal, interview_id)
        return await ApplicationReviewService(self.session).download_cv(
            principal.account_id, interview.application_id, storage
        )

    async def enter_result(self, principal, interview_id, payload, settings):
        try:
            row = await self._visible_row(principal, interview_id)
            if not _is_assigned_interviewer(principal, row[0]):
                raise AppError("Chỉ người phỏng vấn được giao mới được chấm điểm", 403, "forbidden")
            application, interview = await repository.lock_for_decision(
                self.session, row[1].id, interview_id
            )
            # Đọc lại sau khi khóa: buổi có thể vừa có kết quả hoặc đổi trạng thái.
            existing = await self.session.get(InterviewResult, interview_id, populate_existing=True)
            if existing is not None:
                raise AppError("Kết quả đã lưu, không sửa được", 409, "result_exists")
            now = clock.utcnow()
            if interview.status != InterviewStatus.CONFIRMED or application.status not in DECIDABLE:
                raise AppError(
                    "Buổi phỏng vấn không còn ở trạng thái nhập kết quả", 409, "invalid_state"
                )
            if interview.start_at > now:
                raise AppError("Chưa đến giờ phỏng vấn", 409, "interview_not_started")
            evaluation = await self._checked_evaluation(application, payload)

            no_show = payload.outcome == Outcome.NO_SHOW
            self.session.add(
                InterviewResult(
                    interview_id=interview_id,
                    result=None if no_show else PassFail(payload.outcome.value),
                    no_show=no_show,
                    evaluation=evaluation,
                    comment=payload.comment or None,
                    entered_by=principal.account_id,
                    entered_at=now,
                )
            )
            interview.status = InterviewStatus.COMPLETED
            await self.session.execute(
                text("SELECT set_config('app.actor_id', :actor, true)"),
                {"actor": str(principal.account_id)},
            )
            passed = payload.outcome == Outcome.PASS
            application.status = (
                ApplicationStatus.INTERVIEW_PASSED if passed else ApplicationStatus.INTERVIEW_FAILED
            )
            application.updated_at = now
            application.version += 1
            await self.session.flush()
            await record_event(
                self.session,
                AuditEventInput(
                    action=AuditAction.INTERVIEW_RESULT_ENTERED,
                    outcome=AuditOutcome.SUCCESS,
                    actor_id=principal.account_id,
                    target_type="application",
                    target_id=str(application.id),
                    metadata={"interview_id": interview_id},
                ),
            )
            if not passed:
                await self._thank_you(settings, application, row[2], row[3], now)
            saved = await self.session.get(InterviewResult, interview_id)
            body = dict(
                interview_id=interview_id,
                result=_result_out(saved),
                application_status=application.status,
                application_version=application.version,
            )
            await self.session.commit()
            return body
        except Exception:
            await self.session.rollback()
            raise

    async def _checked_evaluation(self, application, payload):
        if payload.outcome == Outcome.NO_SHOW:
            return None
        expected = {
            str(criterion.id)
            for criterion, _ in await repository.criteria_with_scores(self.session, application)
        }
        if set(payload.evaluation) != expected:
            raise AppError(
                "Phiếu đánh giá phải chấm đủ và đúng các tiêu chí của tin",
                422,
                "invalid_evaluation",
            )
        return dict(payload.evaluation)

    async def _thank_you(self, settings, application, candidate, job, now):
        # Luồng consent đã được thu thập khi ứng viên nộp hồ sơ; thư cảm ơn không kèm link.
        del now
        await NotificationService(settings).enqueue(
            self.session,
            template_code="REJECT_THANK_YOU",
            to=candidate.email,
            vars=dict(full_name=candidate.full_name, job_title=job.title),
            application_id=application.id,
        )


async def advance_started_interviews(session_factory, batch_size=32):
    """Buổi đã xác nhận đã qua giờ bắt đầu → hồ sơ Chờ kết quả phỏng vấn.

    Duyệt hết theo con trỏ id nên bản ghi đang bị khóa hoặc lỗi không chặn các bản ghi sau.
    """
    now = clock.utcnow()
    moved = 0
    after_id = 0
    while True:
        async with session_factory() as session:
            ids = await repository.due_interview_ids(session, now, batch_size, after_id)
        if not ids:
            return moved
        after_id = ids[-1]
        for interview_id in ids:
            try:
                moved += await _advance_one(session_factory, interview_id, now)
            except Exception as exc:
                logger.error("Advance interview %s failed (%s)", interview_id, type(exc).__name__)


async def _advance_one(session_factory, interview_id, now):
    async with session_factory.begin() as session:
        application_id = await session.scalar(
            select(Interview.application_id).where(Interview.id == interview_id)
        )
        application, interview = await repository.lock_for_decision(
            session, application_id, interview_id, skip_locked=True
        )
        if (
            application is None
            or interview is None
            or interview.status != InterviewStatus.CONFIRMED
            or interview.start_at > now
            or application.status != ApplicationStatus.INTERVIEW_CONFIRMED
        ):
            return 0
        application.status = ApplicationStatus.AWAITING_INTERVIEW_RESULT
        application.updated_at = now
        application.version += 1
        return 1
