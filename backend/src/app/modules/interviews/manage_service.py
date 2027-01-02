"""HR xếp lại lịch và hủy lịch phỏng vấn (đợt B: UC3.04, UC3.05)."""

import logging

from sqlalchemy import select, text, update
from sqlalchemy.exc import DBAPIError

from app.core import clock
from app.core.exceptions import AppError
from app.core.interview_scheduler import COMPANY_TZ, InterviewScheduler
from app.core.response_links import LinkPurpose, ResponseLink, ResponseLinkService
from app.integrations.google_workspace.client import GoogleWorkspaceError
from app.modules.applications.models import ApplicationStatus
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.interviews import repository
from app.modules.interviews.calendar_operations import (
    create_tracked_event,
    link_event,
    queue_cleanup,
)
from app.modules.interviews.models import Interview, InterviewResult, InterviewStatus
from app.modules.interviews.service import can_manage
from app.modules.notifications.repository import active_hr_recipients
from app.modules.notifications.service import NotificationService

logger = logging.getLogger(__name__)


def _display(moment):
    return moment.astimezone(COMPANY_TZ).strftime("%d/%m/%Y %H:%M")


class InterviewManageService:
    def __init__(self, session, settings, google, session_factory):
        self.session = session
        self.settings = settings
        self.google = google
        self.session_factory = session_factory
        self.notifications = NotificationService(settings)

    async def _row(self, interview_id):
        row = await repository.interview_row(self.session, interview_id)
        if row is None:
            raise AppError("Không tìm thấy buổi phỏng vấn", 404, "interview_not_found")
        return row

    def _open_links(self, application_id):
        return (
            ResponseLink.application_id == application_id,
            ResponseLink.purpose == LinkPurpose.CONFIRM_INTERVIEW,
            ResponseLink.used_at.is_(None),
            ResponseLink.invalidated_at.is_(None),
        )

    async def _lock(self, interview_id, version):
        """Khóa hồ sơ → buổi → link đang mở (thứ tự như phản hồi ứng viên), rồi kiểm tra lại."""
        _, application, candidate, job, interviewer, _ = await self._row(interview_id)
        application, interview = await repository.lock_for_decision(
            self.session, application.id, interview_id
        )
        links = list(
            await self.session.scalars(
                select(ResponseLink)
                .where(*self._open_links(application.id))
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        )
        result = await self.session.get(InterviewResult, interview_id, populate_existing=True)
        now = clock.utcnow()
        if application.version != version:
            raise AppError("Hồ sơ đã thay đổi, vui lòng tải lại", 409, "version_conflict")
        if not can_manage(interview, application, result, now):
            raise AppError(
                "Buổi phỏng vấn không còn ở trạng thái xếp lại hoặc hủy được", 409, "invalid_state"
            )
        if interview.status == InterviewStatus.SCHEDULED and any(
            link.expires_at <= now for link in links
        ):
            raise AppError(
                "Lời mời đã quá hạn phản hồi; hệ thống sẽ chuyển hồ sơ sang Từ chối phỏng vấn",
                409,
                "invitation_expired",
            )
        return interview, application, candidate, job, interviewer, now

    async def _set_actor(self, actor_id):
        await self.session.execute(
            text("SELECT set_config('app.actor_id', :actor, true)"), {"actor": str(actor_id)}
        )

    async def _audit(self, action, actor_id, application, interview_id, changes):
        # Nội dung nghiệp vụ nằm trong "changes" để Admin không đọc được (ẩn theo target).
        await record_event(
            self.session,
            AuditEventInput(
                action=action,
                outcome=AuditOutcome.SUCCESS,
                actor_id=actor_id,
                target_type="application",
                target_id=str(application.id),
                metadata={"interview_id": interview_id, "changes": changes},
            ),
        )

    async def _tell_interviewer(self, interviewer, candidate, job, application, change):
        await self.notifications.enqueue(
            self.session,
            template_code="INTERVIEW_UPDATE_INTERVIEWER",
            to=interviewer.email,
            user_id=interviewer.id,
            application_id=application.id,
            vars={"candidate_name": candidate.full_name, "job_title": job.title, "change": change},
        )

    @staticmethod
    def _body(interview, application):
        return {
            "interview_id": interview.id,
            "interview_status": interview.status,
            "application_status": application.status,
            "application_version": application.version,
        }

    # ---- hủy lịch ------------------------------------------------------------------------

    async def cancel(self, actor_id, interview_id, payload):
        try:
            interview, application, candidate, job, interviewer, now = await self._lock(
                interview_id, payload.version
            )
            due = await self.session.scalar(
                text(
                    "SELECT working_deadline(:now, value::integer) FROM system_settings"
                    " WHERE key='hr_review_days'"
                ),
                {"now": now},
            )
            if due is None:
                raise AppError("Thiếu cấu hình hạn xét duyệt", 503, "configuration_error")
            when = _display(interview.start_at)
            # Sweep đồng bộ lịch hủy sự kiện Google sau khi lưu.
            interview.status = InterviewStatus.CANCELLED
            interview.needs_manual_calendar_fix = True
            if interview.calendar_provider == "google":
                await queue_cleanup(
                    self.session,
                    application.id,
                    interview.google_event_id,
                    interview.calendar_provider,
                    interview.calendar_id,
                )
            await self._set_actor(actor_id)
            application.status = ApplicationStatus.PENDING_HR_REVIEW
            application.hr_note = f"Đã hủy lịch phỏng vấn: {payload.reason}"
            application.review_due_at = due
            application.updated_at = now
            application.version += 1
            await self.session.execute(
                update(ResponseLink)
                .where(*self._open_links(application.id))
                .values(invalidated_at=now)
            )
            await self.notifications.enqueue(
                self.session,
                template_code="INTERVIEW_CANCELLED",
                to=candidate.email,
                application_id=application.id,
                vars={
                    "full_name": candidate.full_name,
                    "job_title": job.title,
                    "interview_time": when,
                },
            )
            await self._tell_interviewer(
                interviewer, candidate, job, application, f"đã hủy buổi lúc {when}"
            )
            await self.session.flush()
            await self._audit(
                AuditAction.INTERVIEW_CANCELLED,
                actor_id,
                application,
                interview_id,
                {"reason": payload.reason},
            )
            body = self._body(interview, application)
            await self.session.commit()
            return body
        except Exception:
            await self.session.rollback()
            raise

    # ---- xếp lại lịch --------------------------------------------------------------------

    def _scheduler(self):
        return InterviewScheduler(self.session, self.google)

    async def slots(self, interview_id, date_from, date_to):
        if date_from > date_to:
            raise AppError("Khoảng ngày không hợp lệ", 422, "invalid_date_range")
        _, _, _, _, interviewer, _ = await self._row(interview_id)
        try:
            return await self._scheduler().suggest(interviewer, date_from, date_to, clock.utcnow())
        except GoogleWorkspaceError:
            raise AppError(
                "Không truy cập được lịch phỏng vấn", 503, "calendar_unavailable"
            ) from None

    async def _remind_hr(self, application_id, interview_id, action):
        """Dấu vết bền vững khi lịch Google lệch với dữ liệu: email nhắc HR sửa tay."""
        try:
            async with self.session_factory.begin() as session:
                for recipient in await active_hr_recipients(session):
                    await self.notifications.enqueue(
                        session,
                        template_code="CALENDAR_SYNC_REQUIRED_HR",
                        to=recipient.email,
                        user_id=recipient.account_id,
                        application_id=application_id,
                        vars={
                            "application_id": application_id,
                            "interview_id": interview_id,
                            "action": action,
                        },
                    )
        except Exception:
            logger.error("Calendar sync reminder not queued for interview_id=%s", interview_id)

    async def _compensate(self, event_id, application_id, interview_id):
        try:
            await self.google.cancel_event(event_id)
        except Exception:
            logger.error("Calendar cancellation failed for google_event_id=%s", event_id)
            await self._remind_hr(
                application_id,
                interview_id,
                f"xếp lại lịch không thành công; cần hủy tay sự kiện lịch thừa {event_id}",
            )

    async def _committed(self, event_id):
        """Commit báo lỗi: kiểm tra trong phiên mới xem sự kiện mới đã được lưu chưa.

        Trả None khi không kiểm tra được (giữ nguyên sự kiện, chỉ ghi log).
        """
        try:
            async with self.session_factory() as session:
                stored = await session.scalar(
                    select(Interview.id).where(Interview.google_event_id == event_id)
                )
        except Exception:
            logger.error("Calendar commit unresolved for google_event_id=%s", event_id)
            return None
        return stored is not None

    async def _cancel_queued_old_event(self, event_id, application_id, interview_id):
        from app.modules.interviews.calendar_operations import cancel_owned_event
        from app.modules.interviews.models import CalendarOperation

        if not event_id:
            return
        try:
            async with self.session_factory() as session:
                row = await session.scalar(
                    select(CalendarOperation).where(
                        CalendarOperation.event_id == event_id,
                        CalendarOperation.application_id == application_id,
                        CalendarOperation.state == "CLEANUP",
                    )
                )
                if row is None:
                    return
                await cancel_owned_event(self.google, event_id, row.provider, row.calendar_id)
                row.state = "CLEANED"
                await session.commit()
        except Exception:
            await self._remind_hr(application_id, interview_id, "Chờ đồng bộ hủy lịch cũ")

    async def reschedule(self, actor_id, interview_id, payload):
        event = None
        committing = False
        application_id = old_event = body = None
        try:
            interview, application, candidate, job, interviewer, now = await self._lock(
                interview_id, payload.version
            )
            application_id = application.id
            scheduler = self._scheduler()
            start_at = payload.start_at
            end_at = await scheduler.validate(interviewer, start_at, now)
            expires_at = await scheduler.deadline(now)
            old_event, old_start = interview.google_event_id, interview.start_at
            await queue_cleanup(
                self.session,
                application.id,
                old_event,
                interview.calendar_provider,
                interview.calendar_id,
            )
            event = await create_tracked_event(
                self.session_factory,
                self.google,
                application.id,
                str(interviewer.id) if self.google.provider == "google" else interviewer.email,
                start_at,
                end_at,
                job.title,
            )
            await link_event(self.session, event)
            interview.calendar_provider = event.provider
            interview.calendar_id = event.calendar_id
            interview.start_at = start_at
            interview.end_at = end_at
            interview.google_event_id = event.event_id
            interview.meet_link = event.meet_link
            interview.status = InterviewStatus.SCHEDULED
            interview.reschedule_note = None
            # Cấp link mới làm link chưa dùng hết hiệu lực (BR51).
            link = await ResponseLinkService(self.session, self.settings.public_base_url).issue(
                purpose=LinkPurpose.CONFIRM_INTERVIEW,
                application_id=application.id,
                interview_id=interview.id,
                expires_at=expires_at,
                now=now,
            )
            await self.notifications.enqueue(
                self.session,
                template_code="INTERVIEW_RESCHEDULED",
                to=candidate.email,
                application_id=application.id,
                vars={
                    "full_name": candidate.full_name,
                    "job_title": job.title,
                    "interview_time": _display(start_at),
                    "hr_message": f"\n{payload.message}\n" if payload.message else "",
                    "meet_link": event.meet_link,
                    "confirm_url": link.url,
                    "response_deadline": _display(expires_at),
                },
                secret_vars={"confirm_url"},
            )
            await self._tell_interviewer(
                interviewer,
                candidate,
                job,
                application,
                f"đổi lịch từ {_display(old_start)} sang {_display(start_at)}",
            )
            await self._set_actor(actor_id)
            application.status = ApplicationStatus.INTERVIEW_INVITED
            application.updated_at = now
            application.version += 1
            await self.session.flush()
            await self._audit(
                AuditAction.INTERVIEW_RESCHEDULED,
                actor_id,
                application,
                interview_id,
                {
                    "from": old_start.isoformat(),
                    "to": start_at.isoformat(),
                    "message": bool(payload.message),
                },
            )
            body = self._body(interview, application)
            committing = True
            await self.session.commit()
        except Exception as exc:
            try:
                await self.session.rollback()
            except Exception:
                logger.error("Reschedule rollback failed")
            if event is not None:
                committed = await self._committed(event.event_id) if committing else False
                if committed:
                    # Đã lưu dù commit báo lỗi: hoàn tất như thành công.
                    await self._cancel_queued_old_event(old_event, application_id, interview_id)
                    return body
                if committed is False:
                    await self._compensate(event.event_id, application_id, interview_id)
            if isinstance(exc, DBAPIError):
                name = getattr(getattr(exc.orig, "__cause__", None), "constraint_name", None)
                if name in {"interviews_no_overlap", "interviews_one_active"}:
                    raise AppError("Khung giờ vừa có người đặt", 409, "slot_conflict") from None
            if isinstance(exc, GoogleWorkspaceError):
                raise AppError(
                    "Không cập nhật được lịch phỏng vấn", 503, "calendar_unavailable"
                ) from None
            raise
        await self._cancel_queued_old_event(old_event, application_id, interview_id)
        return body
