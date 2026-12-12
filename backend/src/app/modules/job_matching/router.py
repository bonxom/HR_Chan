"""Public job suggestions for the candidate portal (UC2.03); no account, nothing stored."""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile

from app.core.adapters import get_captcha, get_embedding_client, get_llm, get_scanner
from app.core.security import SettingsDep, client_ip
from app.db.session import SessionDep
from app.modules.candidates.documents import MAX_CV_BYTES
from app.modules.job_matching.schemas import MatchOut
from app.modules.job_matching.service import JobMatchService, MatchForm

router = APIRouter(prefix="/public", tags=["job matching"])

OptionalForm = Annotated[str | None, Form()]


@router.post("/job-matches", response_model=MatchOut)
async def match_jobs(
    request: Request,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
    scanner=Depends(get_scanner),  # noqa: B008
    captcha=Depends(get_captcha),  # noqa: B008
    llm=Depends(get_llm),  # noqa: B008
    embedder=Depends(get_embedding_client),  # noqa: B008
    needs: OptionalForm = None,
    captcha_token: OptionalForm = None,
    file: Annotated[UploadFile | None, File()] = None,
) -> MatchOut:
    response.headers["Cache-Control"] = "no-store"
    data = filename = None
    if file is not None:
        filename = file.filename
        data = await file.read(MAX_CV_BYTES + 1)
    return await JobMatchService(session, settings).match(
        MatchForm(needs, captcha_token, filename, data),
        scanner=scanner,
        captcha=captcha,
        llm=llm,
        embedder=embedder,
        client_ip=client_ip(request, settings),
    )
