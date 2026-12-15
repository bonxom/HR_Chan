"""Job suggestions for a just-uploaded CV inside the apply form (UC2.03); no account."""

from fastapi import APIRouter, Depends, Request, Response

from app.core.adapters import get_cv_storage, get_embedding_client, get_llm
from app.core.security import SettingsDep, client_ip
from app.db.session import SessionDep
from app.modules.job_matching.schemas import MatchIn, MatchOut
from app.modules.job_matching.service import JobMatchService

router = APIRouter(prefix="/public", tags=["job matching"])


@router.post("/job-matches", response_model=MatchOut)
async def match_jobs(
    payload: MatchIn,
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    storage=Depends(get_cv_storage),  # noqa: B008
    llm=Depends(get_llm),  # noqa: B008
    embedder=Depends(get_embedding_client),  # noqa: B008
) -> MatchOut:
    response.headers["Cache-Control"] = "no-store"
    return await JobMatchService(session, settings).match(
        payload,
        storage=storage,
        llm=llm,
        embedder=embedder,
        client_ip=client_ip(request, settings),
    )
