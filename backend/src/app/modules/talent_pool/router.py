from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from app.core.adapters import get_cv_storage
from app.core.security import HrPrincipal
from app.db.session import SessionDep
from app.modules.applications.review_schemas import CvPreviewOut
from app.modules.talent_pool.schemas import TalentPoolFilters, TalentPoolListOut
from app.modules.talent_pool.service import TalentPoolService

router = APIRouter(prefix="/talent-pool", tags=["talent-pool"])
CandidateId = Annotated[int, Path(ge=1, le=9_223_372_036_854_775_807)]


@router.get("", response_model=TalentPoolListOut)
async def list_talent_pool(
    principal: HrPrincipal,
    session: SessionDep,
    filters: Annotated[TalentPoolFilters, Query()],
    response: Response,
) -> TalentPoolListOut:
    response.headers["Cache-Control"] = "private, no-store"
    return await TalentPoolService(session).list(principal.account_id, filters)


@router.get("/{candidate_id}/cv")
async def download_talent_pool_cv(
    candidate_id: CandidateId,
    principal: HrPrincipal,
    session: SessionDep,
    storage=Depends(get_cv_storage),  # noqa: B008
) -> Response:
    content, mime, headers = await TalentPoolService(session).download_cv(
        principal.account_id, candidate_id, storage
    )
    return Response(content=content, media_type=mime, headers=headers)


@router.get("/{candidate_id}/cv/preview", response_model=CvPreviewOut)
async def preview_talent_pool_cv(
    candidate_id: CandidateId,
    principal: HrPrincipal,
    session: SessionDep,
    response: Response,
    storage=Depends(get_cv_storage),  # noqa: B008
) -> CvPreviewOut:
    response.headers["Cache-Control"] = "private, no-store"
    return await TalentPoolService(session).preview_cv(principal.account_id, candidate_id, storage)
