"""Public job recommendations for a candidate's uploaded CV (UC2.03)."""

from fastapi import APIRouter, Depends, Request, Response

from app.core.adapters import get_cv_storage
from app.core.security import SettingsDep, client_ip
from app.db.session import SessionDep
from app.modules.recommendations.schemas import RecommendationIn, RecommendationOut
from app.modules.recommendations.service import RecommendationService

router = APIRouter(prefix="/recommendations", tags=["recommendations"])


@router.post("", response_model=RecommendationOut)
async def recommend(
    payload: RecommendationIn,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    storage=Depends(get_cv_storage),  # noqa: B008
) -> RecommendationOut:
    response.headers["Cache-Control"] = "no-store"
    result = await RecommendationService(session, settings).recommend(
        submission_id=payload.submission_id,
        token=payload.submission_token,
        storage=storage,
        client_ip=client_ip(request, settings),
    )
    return RecommendationOut(**result)
