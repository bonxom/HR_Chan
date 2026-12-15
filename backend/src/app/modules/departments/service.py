"""Quản lý phòng ban tối thiểu cho Admin (15/12): thêm và đổi tên, không xóa/tắt."""

import uuid

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import Failure, failure
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.departments import repository
from app.modules.departments.models import Department

NAME_MAX = 150


def _clean_name(name: str) -> str | Failure:
    cleaned = " ".join(name.split())
    if not 1 <= len(cleaned) <= NAME_MAX:
        return failure(400, "invalid_department", f"Tên phòng ban dài 1–{NAME_MAX} ký tự")
    return cleaned


def _duplicate() -> Failure:
    return failure(409, "duplicate_department", "Đã có phòng ban cùng tên")


async def _audit(session, actor_id, action, department, before):
    await record_event(
        session,
        AuditEventInput(
            action=action,
            outcome=AuditOutcome.SUCCESS,
            actor_id=actor_id,
            target_type="department",
            target_id=str(department.id),
            metadata={"changes": {"name": {"before": before, "after": department.name}}},
        ),
    )


async def create_department(
    session: AsyncSession, *, actor_id: uuid.UUID, name: str
) -> Department | Failure:
    cleaned = _clean_name(name)
    if isinstance(cleaned, Failure):
        return cleaned
    if await repository.find_by_name(session, cleaned) is not None:
        return _duplicate()
    department = Department(name=cleaned)
    session.add(department)
    try:
        await session.flush()
        await _audit(session, actor_id, AuditAction.DEPARTMENT_CREATED, department, None)
        await session.commit()
    except IntegrityError:
        await session.rollback()
        return _duplicate()
    return department


async def rename_department(
    session: AsyncSession, *, actor_id: uuid.UUID, department_id: int, name: str
) -> Department | Failure:
    cleaned = _clean_name(name)
    if isinstance(cleaned, Failure):
        return cleaned
    department = await repository.get_by_id(session, department_id, for_update=True)
    if department is None:
        return failure(404, "department_not_found", "Không tìm thấy phòng ban")
    if department.name == cleaned:
        return department
    clash = await repository.find_by_name(session, cleaned)
    if clash is not None and clash.id != department.id:
        await session.rollback()
        return _duplicate()
    before = department.name
    department.name = cleaned
    try:
        await session.flush()
        await _audit(session, actor_id, AuditAction.DEPARTMENT_RENAMED, department, before)
        await session.commit()
    except IntegrityError:
        await session.rollback()
        return _duplicate()
    return department
