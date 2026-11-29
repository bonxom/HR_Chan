from typing import Annotated

from fastapi import APIRouter, Query, Response

from app.core.security import HrPrincipal
from app.db.session import SessionDep
from app.modules.interviews.schemas import InterviewFilters, InterviewPageOut
from app.modules.interviews.service import InterviewScheduleService

router = APIRouter(prefix="/interviews", tags=["interviews"])


@router.get("", response_model=InterviewPageOut)
async def list_interviews(
    principal: HrPrincipal,
    session: SessionDep,
    filters: Annotated[InterviewFilters, Query()],
    response: Response,
):
    response.headers["Cache-Control"] = "private, no-store"
    return await InterviewScheduleService(session).list(principal.account_id, filters)
