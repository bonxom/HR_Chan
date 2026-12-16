"""Admin configuration endpoints, plus the one value candidates need before applying."""

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.core.security import AdminPrincipal
from app.db.session import SessionDep
from app.modules.settings import repository, service
from app.modules.settings.schemas import (
    ApplicationPolicyOut,
    HolidayCreatedOut,
    HolidayIn,
    HolidayListOut,
    SettingsOut,
    SettingsUpdateIn,
)

router = APIRouter(tags=["settings"])


@router.get("/admin/settings", response_model=SettingsOut)
async def read_settings(principal: AdminPrincipal, session: SessionDep):
    return {"items": await service.list_settings(session)}


@router.patch("/admin/settings", response_model=SettingsOut)
async def update_settings(
    payload: SettingsUpdateIn, principal: AdminPrincipal, session: SessionDep
):
    items = await service.save_settings(
        session, actor_id=principal.account_id, changes=payload.changes
    )
    return {"items": items}


@router.get("/admin/holidays", response_model=HolidayListOut)
async def read_holidays(
    principal: AdminPrincipal,
    session: SessionDep,
    year: Annotated[int | None, Query(ge=2000, le=9999)] = None,
):
    return {"items": await service.list_holidays(session, year or service.company_today().year)}


@router.post("/admin/holidays", status_code=201, response_model=HolidayCreatedOut)
async def add_holiday(payload: HolidayIn, principal: AdminPrincipal, session: SessionDep):
    return await service.create_holiday(session, actor_id=principal.account_id, payload=payload)


@router.delete("/admin/holidays/{day}", status_code=204)
async def remove_holiday(day: date, principal: AdminPrincipal, session: SessionDep) -> None:
    await service.delete_holiday(session, actor_id=principal.account_id, day=day)


@router.get("/public/application-policy", response_model=ApplicationPolicyOut)
async def application_policy(session: SessionDep, response: Response):
    """Public: how long a submitted profile is kept, shown in the consent statement."""
    response.headers["Cache-Control"] = "no-store"
    return {"retention_months": await repository.get_int(session, repository.TALENT_POOL_MONTHS)}
