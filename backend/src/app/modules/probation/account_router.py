"""Admin page "Tài khoản thử việc chờ xử lý" (BR44)."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Path, Response

from app.core.security import AdminPrincipal
from app.db.session import SessionDep
from app.modules.probation.account_service import ProbationAccountService
from app.modules.probation.schemas import TraineeRolesIn

router = APIRouter(prefix="/admin/probation-accounts", tags=["probation"])
AccountId = Annotated[UUID, Path()]


@router.get("")
async def pending_accounts(principal: AdminPrincipal, session: SessionDep, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    return await ProbationAccountService(session).pending()


@router.post("/{account_id}/roles")
async def assign_roles(
    account_id: AccountId, payload: TraineeRolesIn, principal: AdminPrincipal, session: SessionDep
):
    return await ProbationAccountService(session).assign_roles(
        account_id, principal.account_id, payload.roles
    )


@router.post("/{account_id}/lock")
async def lock_account(account_id: AccountId, principal: AdminPrincipal, session: SessionDep):
    return await ProbationAccountService(session).lock(account_id, principal.account_id)
