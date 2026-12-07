from sqlalchemy import select

from app.modules.accounts.models import Account
from app.modules.accounts.rules import AccountStatus, AccountType
from app.modules.applications.models import Application
from app.modules.interviews.models import ProbationOffer


async def lock_application(session, application_id):
    return await session.scalar(
        select(Application)
        .where(Application.id == application_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def offer_for(session, application_id):
    return await session.scalar(
        select(ProbationOffer).where(ProbationOffer.application_id == application_id)
    )


async def department_managers(session, department_id):
    return list(
        await session.scalars(
            select(Account)
            .where(
                Account.department_id == department_id,
                Account.account_type == AccountType.EMPLOYEE,
                Account.status == AccountStatus.ACTIVE,
                Account.roles.any("DEPT_MANAGER"),
            )
            .order_by(Account.full_name, Account.id)
        )
    )


async def active_admins(session):
    return list(
        await session.scalars(
            select(Account).where(
                Account.account_type == AccountType.ADMIN,
                Account.status == AccountStatus.ACTIVE,
            )
        )
    )
