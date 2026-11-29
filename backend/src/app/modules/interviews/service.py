"""Read-only HR view of the interview schedule."""

from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.interviews import repository


class InterviewScheduleService:
    def __init__(self, session):
        self.session = session

    async def list(self, actor_id, filters):
        rows, total = await repository.list_interviews(self.session, filters)
        items = [
            dict(
                id=interview.id,
                application_id=application.id,
                job_id=job.id,
                job_title=job.title,
                candidate_name=candidate.full_name,
                candidate_email=candidate.email,
                interviewer_id=interviewer.id,
                interviewer_name=interviewer.full_name,
                start_at=interview.start_at,
                end_at=interview.end_at,
                status=interview.status,
                meet_link=interview.meet_link,
                reschedule_note=interview.reschedule_note,
                decline_reason=interview.decline_reason,
                needs_manual_calendar_fix=interview.needs_manual_calendar_fix,
                auto_scheduled=interview.auto_scheduled,
            )
            for interview, application, candidate, job, interviewer in rows
        ]
        await record_event(
            self.session,
            AuditEventInput(
                action=AuditAction.INTERVIEW_LISTED,
                outcome=AuditOutcome.SUCCESS,
                actor_id=actor_id,
                target_type="interview",
            ),
        )
        await self.session.commit()
        return dict(items=items, total=total, page=filters.page, page_size=filters.page_size)
