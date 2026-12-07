import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request, Response

from app.core.adapters import get_cv_storage, get_llm
from app.core.exceptions import AppError
from app.core.security import CurrentPrincipal, HrPrincipal, SettingsDep, require_role
from app.core.security import Principal as PrincipalType
from app.db.session import SessionDep
from app.modules.accounts.rules import AccountType, EmployeeRole
from app.modules.interviews.manage_service import InterviewManageService
from app.modules.interviews.prep_schemas import NotesIn, PrepOut
from app.modules.interviews.prep_service import InterviewPrepService
from app.modules.interviews.reschedule_assist import RescheduleAssistService
from app.modules.interviews.reschedule_schemas import SuggestionOut
from app.modules.interviews.schedule_service import (
    InterviewScheduleService,
    ScheduleDetailOut,
    ScheduleMonthOut,
)
from app.modules.interviews.schemas import CancelIn, InterviewFilters, RescheduleIn, ResultIn
from app.modules.interviews.service import InterviewService

router = APIRouter(prefix="/interviews", tags=["interviews"])
InterviewId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]
InterviewerPrincipal = Annotated[PrincipalType, Depends(require_role(EmployeeRole.INTERVIEWER))]


def _employee(principal):
    # Admin không xem dữ liệu nghiệp vụ; quyền theo buổi được kiểm tra trong service.
    if principal.account_type is not AccountType.EMPLOYEE or not (
        {EmployeeRole.HR, EmployeeRole.INTERVIEWER} & set(principal.roles)
    ):
        raise AppError("Bạn không có quyền thực hiện chức năng này", 403, "forbidden")
    return principal


def _no_store(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


@router.get("")
async def list_interviews(
    principal: HrPrincipal,
    session: SessionDep,
    filters: Annotated[InterviewFilters, Query()],
    response: Response,
):
    _no_store(response)
    return await InterviewService(session).list(principal, filters)


@router.get("/mine")
async def list_my_interviews(
    principal: InterviewerPrincipal,
    session: SessionDep,
    filters: Annotated[InterviewFilters, Query()],
    response: Response,
):
    _no_store(response)
    return await InterviewService(session).list(
        principal, filters, interviewer_id=principal.account_id
    )


Month = Annotated[str, Query(pattern=r"^\d{4}-(0[1-9]|1[0-2])$")]


def _schedule(session, settings, request):
    return InterviewScheduleService(session, settings, request.app.state.google_workspace)


@router.get("/schedule/month", response_model=ScheduleMonthOut)
async def schedule_month(
    principal: HrPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    request: Request,
    response: Response,
    interviewer_id: uuid.UUID,
    month: Month,
):
    """Ngày nào người phỏng vấn đã có lịch (chấm đỏ) và ngày nào còn đặt được."""
    _no_store(response)
    year, month_no = (int(part) for part in month.split("-"))
    try:
        return await _schedule(session, settings, request).month(interviewer_id, year, month_no)
    finally:
        await session.rollback()


@router.get("/schedule/day", response_model=ScheduleDetailOut)
async def schedule_day(
    principal: HrPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    request: Request,
    response: Response,
    interviewer_id: uuid.UUID,
    date: date,
):
    """Lịch cụ thể của một ngày và các khung giờ còn trống để HR chọn."""
    _no_store(response)
    try:
        return await _schedule(session, settings, request).day(interviewer_id, date)
    finally:
        await session.rollback()


@router.get("/{interview_id}")
async def interview_detail(
    interview_id: InterviewId, principal: CurrentPrincipal, session: SessionDep, response: Response
):
    _no_store(response)
    return await InterviewService(session).detail(_employee(principal), interview_id)


@router.get("/{interview_id}/cv")
async def interview_cv(
    interview_id: InterviewId,
    principal: CurrentPrincipal,
    session: SessionDep,
    storage=Depends(get_cv_storage),  # noqa: B008
):
    content, mime, headers = await InterviewService(session).download_cv(
        _employee(principal), interview_id, storage
    )
    return Response(content=content, media_type=mime, headers=headers)


@router.post("/{interview_id}/result")
async def enter_result(
    interview_id: InterviewId,
    payload: ResultIn,
    principal: CurrentPrincipal,
    session: SessionDep,
    settings: SettingsDep,
):
    return await InterviewService(session).enter_result(
        _employee(principal), interview_id, payload, settings
    )


def _manage(session, settings, request):
    return InterviewManageService(
        session, settings, request.app.state.google_workspace, request.app.state.session_factory
    )


@router.get("/{interview_id}/slots")
async def reschedule_slots(
    interview_id: InterviewId,
    principal: HrPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    request: Request,
    date_from: date,
    date_to: date,
):
    try:
        return await _manage(session, settings, request).slots(interview_id, date_from, date_to)
    finally:
        await session.rollback()


@router.post("/{interview_id}/reschedule")
async def reschedule(
    interview_id: InterviewId,
    payload: RescheduleIn,
    principal: HrPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    request: Request,
):
    return await _manage(session, settings, request).reschedule(
        principal.account_id, interview_id, payload
    )


@router.post("/{interview_id}/cancel")
async def cancel(
    interview_id: InterviewId,
    payload: CancelIn,
    principal: HrPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    request: Request,
):
    return await _manage(session, settings, request).cancel(
        principal.account_id, interview_id, payload
    )


@router.get("/{interview_id}/prep", response_model=PrepOut)
async def interview_prep(
    interview_id: InterviewId,
    principal: CurrentPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    response: Response,
):
    _no_store(response)
    return await InterviewPrepService(session, settings).get(_employee(principal), interview_id)


@router.post("/{interview_id}/prep/generate", response_model=PrepOut)
async def generate_interview_prep(
    interview_id: InterviewId,
    principal: CurrentPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    response: Response,
    llm=Depends(get_llm),  # noqa: B008
):
    # Chỉ người phỏng vấn được giao; bộ câu hỏi là gợi ý, không đổi trạng thái hồ sơ.
    _no_store(response)
    return await InterviewPrepService(session, settings, llm).generate(
        _employee(principal), interview_id
    )


@router.put("/{interview_id}/prep/notes", response_model=PrepOut)
async def save_interview_prep_notes(
    interview_id: InterviewId,
    payload: NotesIn,
    principal: CurrentPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    response: Response,
):
    _no_store(response)
    return await InterviewPrepService(session, settings).save_notes(
        _employee(principal), interview_id, payload
    )


@router.post("/{interview_id}/reschedule-suggestions", response_model=SuggestionOut)
async def reschedule_suggestions(
    interview_id: InterviewId,
    principal: HrPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    request: Request,
    response: Response,
    llm=Depends(get_llm),  # noqa: B008
):
    # Chỉ gợi ý; HR xác nhận đổi lịch qua POST /{interview_id}/reschedule như cũ.
    _no_store(response)
    return await RescheduleAssistService(
        session, settings, request.app.state.google_workspace, llm
    ).suggest(principal.account_id, interview_id)
