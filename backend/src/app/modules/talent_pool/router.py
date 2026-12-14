from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Response

from app.core.adapters import get_cv_storage, get_embedding_client, get_llm
from app.core.security import HrPrincipal, SettingsDep
from app.db.session import SessionDep
from app.modules.applications.review_schemas import CvPreviewOut
from app.modules.talent_pool.schemas import (
    TalentPoolFilters,
    TalentPoolListOut,
    TalentSearchIn,
    TalentSearchOut,
)
from app.modules.talent_pool.search_service import TalentSearchService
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


@router.post("/search", response_model=TalentSearchOut)
async def search_talent_pool(
    payload: TalentSearchIn,
    principal: HrPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    response: Response,
    llm=Depends(get_llm),  # noqa: B008
    embedder=Depends(get_embedding_client),  # noqa: B008
) -> TalentSearchOut:
    """Agent tìm ứng viên phù hợp trong Talent Pool theo yêu cầu hoặc theo tin đang mở."""
    response.headers["Cache-Control"] = "private, no-store"
    return await TalentSearchService(session, settings).search(
        principal.account_id, payload, llm=llm, embedder=embedder
    )
