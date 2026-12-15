from typing import Annotated

from fastapi import APIRouter, Path, Response

from app.core.security import AdminPrincipal, HrPrincipal, SettingsDep
from app.db.session import SessionDep
from app.modules.departments.repository import list_departments
from app.modules.probation.offer_service import ProbationOfferService
from app.modules.probation.provisioning_service import TraineeProvisioningService
from app.modules.probation.schemas import OfferIn, ProvisionIn

router = APIRouter(tags=["probation"])
ApplicationId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]


@router.get("/applications/{application_id}/probation-offer/options")
async def offer_options(
    application_id: ApplicationId,
    principal: HrPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    response: Response,
):
    response.headers["Cache-Control"] = "private, no-store"
    return await ProbationOfferService(session, settings).options(application_id)


@router.post("/applications/{application_id}/probation-offer", status_code=201)
async def send_offer(
    application_id: ApplicationId,
    payload: OfferIn,
    principal: HrPrincipal,
    session: SessionDep,
    settings: SettingsDep,
):
    return await ProbationOfferService(session, settings).send(
        application_id, principal.account_id, payload
    )


@router.get("/admin/trainee-provisioning")
async def provisioning_list(
    principal: AdminPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    response: Response,
):
    response.headers["Cache-Control"] = "private, no-store"
    return await TraineeProvisioningService(session, settings).pending()


@router.post("/admin/trainee-provisioning/{application_id}", status_code=201)
async def provision_trainee(
    application_id: ApplicationId,
    payload: ProvisionIn,
    principal: AdminPrincipal,
    session: SessionDep,
    settings: SettingsDep,
):
    return await TraineeProvisioningService(session, settings).provision(
        application_id, principal.account_id, payload
    )


@router.get("/admin/departments")
async def admin_departments(principal: AdminPrincipal, session: SessionDep):
    # Chỉ tên phòng ban đang hoạt động để chọn khi tạo tài khoản; không dữ liệu nghiệp vụ.
    departments = await list_departments(session)
    return {"items": [{"id": d.id, "name": d.name} for d in departments if d.is_active]}
