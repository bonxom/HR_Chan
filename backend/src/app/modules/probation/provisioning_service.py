"""Admin provisions the trainee account. One transaction: account, invitation link,
probation, application ON_PROBATION, emails and audit. Admin sees no CV or score."""

from datetime import timedelta

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core import clock
from app.core.exceptions import AppError
from app.integrations.email.templates import password_link_url
from app.modules.accounts import repository as accounts
from app.modules.accounts.models import Account
from app.modules.accounts.rules import (
    AccountStatus,
    AccountType,
    EmployeeRole,
    RuleViolation,
    company_alias,
    ensure_company_email,
)
from app.modules.applications.models import Application, ApplicationStatus
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.auth import password_links
from app.modules.auth.models import PasswordLinkPurpose
from app.modules.candidates.models import Candidate
from app.modules.departments.models import Department
from app.modules.interviews.models import ProbationOffer
from app.modules.notifications.repository import active_hr_recipients
from app.modules.notifications.schemas import TemplateCode
from app.modules.notifications.service import NotificationService
from app.modules.probation import repository
from app.modules.probation.models import Probation, ProbationStatus
from app.modules.recruitment.models import JobPosting


def display_date(value):
    return value.strftime("%d/%m/%Y")


def duplicate_email():
    return AppError("Email công ty đã được dùng cho tài khoản khác", 409, "duplicate_email")


async def allocate_trainee_alias(session, settings):
    """The database allocates numbers across processes, including rolled-back requests."""
    while True:
        number = await session.scalar(text("SELECT nextval('trainee_alias_number')"))
        email = company_alias(settings, f"nv{number:03d}")
        if await accounts.get_by_email(session, email) is None:
            return email


class TraineeProvisioningService:
    def __init__(self, session, settings):
        self.session = session
        self.settings = settings

    async def pending(self):
        manager = Account.__table__.alias("manager")
        rows = await self.session.execute(
            select(
                Application.id,
                Application.version,
                Candidate.full_name,
                JobPosting.title,
                Department.name,
                ProbationOffer.start_date,
                ProbationOffer.duration_days,
                manager.c.full_name,
            )
            .join(Candidate, Candidate.id == Application.candidate_id)
            .join(JobPosting, JobPosting.id == Application.job_id)
            .join(Department, Department.id == JobPosting.department_id)
            .join(ProbationOffer, ProbationOffer.application_id == Application.id)
            .join(manager, manager.c.id == ProbationOffer.manager_id)
            .where(Application.status == ApplicationStatus.AWAITING_ACCOUNT)
            .order_by(ProbationOffer.start_date, Application.id)
        )
        await self.session.rollback()
        return {
            "items": [
                {
                    "application_id": row[0],
                    "version": row[1],
                    "candidate_name": row[2],
                    "job_title": row[3],
                    "department": row[4],
                    "start_date": row[5],
                    "duration_days": row[6],
                    "manager_name": row[7],
                }
                for row in rows
            ]
        }

    async def provision(self, application_id, actor_id, payload):
        now = clock.utcnow()
        try:
            try:
                email = ensure_company_email(str(payload.company_email), self.settings)
            except RuleViolation:
                raise AppError(
                    "Email phải thuộc tên miền công ty", 422, "invalid_company_email"
                ) from None
            application = await repository.lock_application(self.session, application_id)
            if application is None:
                raise AppError("Không tìm thấy hồ sơ", 404, "application_not_found")
            if application.status != ApplicationStatus.AWAITING_ACCOUNT:
                raise AppError("Hồ sơ không ở trạng thái chờ cấp tài khoản", 409, "invalid_state")
            if application.version != payload.version:
                raise AppError("Hồ sơ đã thay đổi", 409, "version_conflict")
            result = await self._create(application, email, actor_id, now)
            await self.session.commit()
            return result
        except Exception:
            await self.session.rollback()
            raise

    async def provision_accepted(self, application, now):
        """Caller owns the locked response and commits the entire decision."""
        await self.session.flush()
        return await self._create(application, None, None, now)

    async def _create(self, application, email, actor_id, now):
        offer = await repository.offer_for(self.session, application.id)
        job = await self.session.get(JobPosting, application.job_id)
        candidate = await self.session.get(Candidate, application.candidate_id)
        manager = await self.session.get(Account, offer.manager_id)
        department = await self.session.get(Department, job.department_id)

        await accounts.acquire_administration_lock(self.session)
        if email is None:
            email = await allocate_trainee_alias(self.session, self.settings)
        elif await accounts.get_by_email(self.session, email) is not None:
            raise duplicate_email()
        trainee = Account(
            full_name=candidate.full_name.strip()[:200],
            email=email,
            account_type=AccountType.EMPLOYEE,
            roles=[EmployeeRole.PROBATION.value],
            status=AccountStatus.PENDING_SETUP,
            password_hash=None,
            department_id=job.department_id,
        )
        try:
            await accounts.add_account(self.session, trainee)
        except IntegrityError:
            raise duplicate_email() from None
        token = None
        if self.settings.email_provisioning_mode != "gmail-alias":
            _, token = await password_links.create_link(
                self.session,
                trainee.id,
                PasswordLinkPurpose.INVITATION,
                settings=self.settings,
                now=now,
            )
        # end_date là ngày thử việc cuối cùng (tính cả hai đầu): N ngày từ start_date
        # kết thúc vào start_date + N - 1. Không dời theo ngày cấp tài khoản.
        probation = Probation(
            application_id=application.id,
            trainee_id=trainee.id,
            manager_id=offer.manager_id,
            department_id=job.department_id,
            start_date=offer.start_date,
            end_date=offer.start_date + timedelta(days=offer.duration_days - 1),
            status=ProbationStatus.ONGOING,
        )
        self.session.add(probation)
        await self.session.execute(
            text("SELECT set_config('app.actor_id',:actor,true)"),
            {"actor": str(actor_id) if actor_id else ""},
        )
        application.status = ApplicationStatus.ON_PROBATION
        application.version += 1
        application.updated_at = now
        await self.session.flush()

        await self._emails(
            trainee, token, job, department, manager, probation, application, candidate
        )
        await self._audit(actor_id, trainee, probation, application)
        return {
            "application_id": application.id,
            "application_status": application.status.value,
            "version": application.version,
            "account_id": trainee.id,
            "probation_id": probation.id,
            "start_date": probation.start_date,
            "end_date": probation.end_date,
            "email_delivery": "queued",
        }

    async def _emails(
        self, trainee, token, job, department, manager, probation, application, candidate
    ):
        notifications = NotificationService(self.settings)
        if token is None:
            base = self.settings.frontend_url.rstrip("/")
            await notifications.enqueue(
                self.session,
                template_code=TemplateCode.TRAINEE_ALIAS_CREATED,
                to=candidate.email,
                application_id=application.id,
                vars={
                    "full_name": trainee.full_name,
                    "company_email": trainee.email,
                    "department": department.name,
                    "job_title": job.title,
                    "start_date": display_date(probation.start_date),
                    "login_url": f"{base}/login",
                    "setup_url": f"{base}/forgot-password",
                },
            )
        else:
            await notifications.enqueue(
                self.session,
                template_code=TemplateCode.TRAINEE_WELCOME,
                to=trainee.email,
                user_id=trainee.id,
                application_id=application.id,
                vars={
                    "full_name": trainee.full_name,
                    "job_title": job.title,
                    "start_date": display_date(probation.start_date),
                    "manager_name": manager.full_name,
                    "set_password_url": password_link_url(self.settings.frontend_url, token),
                    "ttl_hours": str(max(1, self.settings.invitation_ttl_seconds // 3600)),
                },
                secret_vars=frozenset({"set_password_url"}),
            )
        variables = {
            "full_name": trainee.full_name,
            "job_title": job.title,
            "department": department.name,
            "start_date": display_date(probation.start_date),
            "end_date": display_date(probation.end_date),
        }
        recipients = {r.account_id: r.email for r in await active_hr_recipients(self.session)}
        if manager.status == AccountStatus.ACTIVE:
            recipients[manager.id] = manager.email
        for account_id, address in recipients.items():
            await notifications.enqueue(
                self.session,
                template_code=TemplateCode.TRAINEE_PROVISIONED,
                to=address,
                user_id=account_id,
                application_id=application.id,
                vars=variables,
            )

    async def _audit(self, actor_id, trainee, probation, application):
        await record_event(
            self.session,
            AuditEventInput(
                action=AuditAction.ACCOUNT_CREATED,
                outcome=AuditOutcome.SUCCESS,
                actor_id=actor_id,
                target_type="account",
                target_id=str(trainee.id),
                metadata={"roles": trainee.roles, "status": trainee.status.value},
            ),
        )
        await record_event(
            self.session,
            AuditEventInput(
                action=AuditAction.PROBATION_PROVISIONED,
                outcome=AuditOutcome.SUCCESS,
                actor_id=actor_id,
                target_type="application",
                target_id=str(application.id),
                metadata={
                    "changes": {
                        "probation_id": probation.id,
                        "account_id": str(trainee.id),
                        "start_date": probation.start_date.isoformat(),
                        "end_date": probation.end_date.isoformat(),
                    }
                },
            ),
        )
