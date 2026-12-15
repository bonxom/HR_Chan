from fastapi import APIRouter

from app.core.exceptions import Failure
from app.core.security import AdminPrincipal
from app.db.session import SessionDep
from app.modules.departments import repository, service
from app.modules.departments.schemas import DepartmentNameIn, DepartmentOut

router = APIRouter(prefix="/admin/departments", tags=["departments"])


@router.get("")
async def list_departments(
    principal: AdminPrincipal, session: SessionDep, include_inactive: bool = False
):
    # Mặc định: chỉ phòng đang hoạt động để chọn khi tạo/sửa tài khoản (giữ như trước).
    departments = await repository.list_departments(session)
    if include_inactive:
        return {
            "items": [{"id": d.id, "name": d.name, "is_active": d.is_active} for d in departments]
        }
    return {"items": [{"id": d.id, "name": d.name} for d in departments if d.is_active]}


@router.post("", status_code=201, response_model=DepartmentOut)
async def create_department(
    payload: DepartmentNameIn, principal: AdminPrincipal, session: SessionDep
) -> DepartmentOut:
    result = await service.create_department(
        session, actor_id=principal.account_id, name=payload.name
    )
    if isinstance(result, Failure):
        result.raise_error()
    return DepartmentOut(id=result.id, name=result.name, is_active=result.is_active)


@router.patch("/{department_id}", response_model=DepartmentOut)
async def rename_department(
    department_id: int,
    payload: DepartmentNameIn,
    principal: AdminPrincipal,
    session: SessionDep,
) -> DepartmentOut:
    result = await service.rename_department(
        session, actor_id=principal.account_id, department_id=department_id, name=payload.name
    )
    if isinstance(result, Failure):
        result.raise_error()
    return DepartmentOut(id=result.id, name=result.name, is_active=result.is_active)
