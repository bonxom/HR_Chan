"""Accounts after the probation conclusion (BR44, BR30; part of ProbationConclusionControl).

PASSED → the account is "Chờ Admin xử lý" (derived, context 00 §4.11): Admin either assigns
business roles in place of PROBATION or locks it with the reason "Hoàn thành thử việc".
FAILED → the worker locks it after the probation end date. Account changes reuse the
accounts service helpers, so sessions, password links and audit behave as in UC5.05/UC5.08.
"""

import logging

from app.core import clock
from app.core.exceptions import AppError
from app.modules.accounts import repository as accounts_repository
from app.modules.accounts import service as accounts_service
from app.modules.accounts.rules import EmployeeRole
from app.modules.probation import repository
from app.modules.probation.task_service import company_today

logger = logging.getLogger(__name__)

COMPLETED_REASON = "Hoàn thành thử việc"
FAILED_REASON = "Không đạt thử việc"


def _account_out(account):
    return {
        "account_id": account.id,
        "roles": list(account.roles),
        "status": account.status.value,
    }


class ProbationAccountService:
    def __init__(self, session):
        self.session = session

    async def pending(self):
        rows = await repository.pending_admin_accounts(self.session)
        return {"items": [dict(row._mapping) for row in rows]}

    async def assign_roles(self, account_id, actor_id, roles):
        target = await self._pending_target(account_id, actor_id)
        try:
            await accounts_service.apply_roles(
                self.session,
                actor_id=actor_id,
                target=target,
                roles=[EmployeeRole(role) for role in roles],
            )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return _account_out(target)

    async def lock(self, account_id, actor_id):
        target = await self._pending_target(account_id, actor_id)
        try:
            await accounts_service.apply_lock(
                self.session,
                actor_id=actor_id,
                target=target,
                reason=COMPLETED_REASON,
                now=clock.utcnow(),
            )
            await self.session.commit()
        except Exception:
            await self.session.rollback()
            raise
        return _account_out(target)

    async def _pending_target(self, account_id, actor_id):
        """Same administration lock and live-Admin check as the accounts service."""
        await accounts_repository.acquire_administration_lock(self.session)
        if await accounts_service.live_admin(self.session, actor_id) is None:
            await self.session.rollback()
            raise AppError("Cần quyền Admin", 403, "forbidden")
        target = await accounts_repository.get_by_id(self.session, account_id, for_update=True)
        if target is None or not await repository.pending_admin_accounts(self.session, account_id):
            await self.session.rollback()
            raise AppError(
                "Không có tài khoản thử việc chờ xử lý này", 404, "probation_account_not_found"
            )
        return target


async def lock_failed_after_end(session_factory, now=None):
    """Worker sweep: lock FAILED trainees after the end date; one transaction per account."""
    now = now or clock.utcnow()
    today = company_today(now)
    async with session_factory() as session:
        candidates = await repository.failed_trainees_to_lock(session, today)
    locked = 0
    for account_id in candidates:
        async with session_factory.begin() as session:
            await accounts_repository.acquire_administration_lock(session)
            target = await accounts_repository.get_by_id(session, account_id, for_update=True)
            # Kiểm tra lại sau khi khóa: Admin có thể vừa khóa tay hoặc đổi vai trò.
            if target is None or account_id not in await repository.failed_trainees_to_lock(
                session, today
            ):
                continue
            await accounts_service.apply_lock(
                session, actor_id=None, target=target, reason=FAILED_REASON, now=now
            )
            locked += 1
    if locked:
        logger.info("Locked %d failed trainee account(s)", locked)
    return locked
