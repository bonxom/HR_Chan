"""Send a probation offer (HR). One transaction: offer, response link, email, audit."""

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core import clock
from app.core.exceptions import AppError
from app.core.interview_scheduler import COMPANY_TZ, InterviewScheduler
from app.core.response_links import LinkOutcome, LinkPurpose, ResponseLink, ResponseLinkService
from app.modules.accounts.models import Account
from app.modules.accounts.rules import AccountStatus, AccountType
from app.modules.applications.models import Application, ApplicationStatus
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.candidates.models import Candidate
from app.modules.interviews.models import ProbationOffer
from app.modules.notifications.schemas import TemplateCode
from app.modules.notifications.service import NotificationService
from app.modules.probation import repository
from app.modules.recruitment.models import JobPosting
from app.modules.settings.models import Holiday


def display_date(value):
    return value.strftime("%d/%m/%Y")


def offer_summary(offer, manager, link):
    """Offer terms and link state for the HR application detail."""
    if offer is None:
        return None
    if link is not None and link.outcome is not None:
        state = LinkOutcome(link.outcome).value
    elif link is not None and link.invalidated_at is not None:
        state = "INVALIDATED"
    else:
        state = "PENDING"
    return {
        "id": offer.id,
        "start_date": offer.start_date,
        "duration_days": offer.duration_days,
        "location": offer.location,
        "manager_id": offer.manager_id,
        "manager_name": manager.full_name if manager is not None else None,
        "created_at": offer.created_at,
        "expires_at": link.expires_at if link is not None else None,
        "response_state": state,
        "decline_reason": offer.decline_reason,
    }


async def load_offer_summary(session, application_id):
    offer = await repository.offer_for(session, application_id)
    if offer is None:
        return None
    manager = await session.get(Account, offer.manager_id)
    link = await session.scalar(
        select(ResponseLink)
        .where(ResponseLink.offer_id == offer.id)
        .order_by(ResponseLink.id.desc())
        .limit(1)
    )
    return offer_summary(offer, manager, link)


class ProbationOfferService:
    def __init__(self, session, settings):
        self.session = session
        self.settings = settings
        self.scheduler = InterviewScheduler(session, None)

    async def _earliest(self, now):
        holidays = set(await self.session.scalars(select(Holiday.holiday_date)))
        # BR53: luôn 1 ngày làm việc sau hạn phản hồi; khoảng cách cấu hình chỉ cho phỏng vấn.
        return await self.scheduler.earliest(now, holidays, gap_days=1), holidays

    async def _job(self, application):
        return await self.session.get(JobPosting, application.job_id)

    async def options(self, application_id):
        try:
            application = await self.session.get(Application, application_id)
            if application is None:
                raise AppError("Không tìm thấy hồ sơ", 404, "application_not_found")
            job = await self._job(application)
            managers = await repository.department_managers(self.session, job.department_id)
            earliest, _ = await self._earliest(clock.utcnow())
            return {
                "managers": [{"id": m.id, "full_name": m.full_name} for m in managers],
                "earliest_start_date": earliest,
                "default_location": job.location or "",
            }
        finally:
            await self.session.rollback()

    async def _validate(self, payload, job, now):
        earliest, holidays = await self._earliest(now)
        start = payload.start_date
        if start.weekday() >= 5 or start in holidays or start < earliest:
            raise AppError(
                f"Ngày bắt đầu phải là ngày làm việc, từ {display_date(earliest)} trở đi",
                422,
                "invalid_start_date",
            )
        if not 1 <= payload.duration_days <= 180:
            raise AppError("Thời gian thử việc phải từ 1 đến 180 ngày", 422, "invalid_duration")
        location = payload.location.strip()
        if not 1 <= len(location) <= 200:
            raise AppError("Địa điểm làm việc cần từ 1 đến 200 ký tự", 422, "invalid_location")
        manager = await self.session.get(Account, payload.manager_id)
        if (
            manager is None
            or manager.account_type != AccountType.EMPLOYEE
            or manager.status != AccountStatus.ACTIVE
            or "DEPT_MANAGER" not in manager.roles
            or manager.department_id != job.department_id
        ):
            raise AppError(
                "Người quản lý phải là Trưởng bộ phận đang hoạt động của phòng ban tuyển dụng",
                422,
                "invalid_manager",
            )
        return location, manager

    async def send(self, application_id, actor_id, payload):
        now = clock.utcnow()
        try:
            application = await repository.lock_application(self.session, application_id)
            if application is None:
                raise AppError("Không tìm thấy hồ sơ", 404, "application_not_found")
            if application.status != ApplicationStatus.INTERVIEW_PASSED:
                raise AppError("Hồ sơ phải ở trạng thái Đạt phỏng vấn", 409, "invalid_state")
            if await repository.offer_for(self.session, application.id) is not None:
                raise AppError("Hồ sơ đã có lời mời thử việc", 409, "offer_exists")
            if application.version != payload.version:
                raise AppError("Hồ sơ đã thay đổi", 409, "version_conflict")
            job = await self._job(application)
            location, manager = await self._validate(payload, job, now)
            candidate = await self.session.get(Candidate, application.candidate_id)
            expires_at = await self.scheduler.deadline(now)
            if expires_at is None:
                raise AppError("Thiếu cấu hình hạn phản hồi", 503, "configuration_error")
            offer = ProbationOffer(
                application_id=application.id,
                start_date=payload.start_date,
                duration_days=payload.duration_days,
                location=location,
                manager_id=manager.id,
                created_by=actor_id,
            )
            self.session.add(offer)
            try:
                await self.session.flush()
            except IntegrityError:
                raise AppError("Hồ sơ đã có lời mời thử việc", 409, "offer_exists") from None
            link = await ResponseLinkService(self.session, self.settings.public_base_url).issue(
                purpose=LinkPurpose.PROBATION_OFFER,
                application_id=application.id,
                offer_id=offer.id,
                expires_at=expires_at,
                now=now,
            )
            await NotificationService(self.settings).enqueue(
                self.session,
                template_code=TemplateCode.PROBATION_OFFER,
                to=candidate.email,
                application_id=application.id,
                vars={
                    "full_name": candidate.full_name,
                    "job_title": job.title,
                    "start_date": display_date(offer.start_date),
                    "duration_days": str(offer.duration_days),
                    "location": location,
                    "manager_name": manager.full_name,
                    "response_url": link.url,
                    "response_deadline": expires_at.astimezone(COMPANY_TZ).strftime(
                        "%d/%m/%Y %H:%M"
                    ),
                },
                secret_vars={"response_url"},
            )
            await self.session.execute(
                text("SELECT set_config('app.actor_id',:actor,true)"), {"actor": str(actor_id)}
            )
            await record_event(
                self.session,
                AuditEventInput(
                    action=AuditAction.PROBATION_OFFER_SENT,
                    outcome=AuditOutcome.SUCCESS,
                    actor_id=actor_id,
                    target_type="application",
                    target_id=str(application.id),
                    metadata={
                        "changes": {
                            "offer_id": offer.id,
                            "start_date": offer.start_date.isoformat(),
                            "duration_days": offer.duration_days,
                            "manager_id": str(manager.id),
                        }
                    },
                ),
            )
            application.version += 1
            application.updated_at = now
            await self.session.flush()
            await self.session.refresh(offer)
            result = {
                "application_id": application.id,
                "application_status": application.status.value,
                "version": application.version,
                "offer": {
                    "id": offer.id,
                    "start_date": offer.start_date,
                    "duration_days": offer.duration_days,
                    "location": offer.location,
                    "manager_id": manager.id,
                    "manager_name": manager.full_name,
                    "expires_at": expires_at,
                },
            }
            await self.session.commit()
            return result
        except Exception:
            await self.session.rollback()
            raise
