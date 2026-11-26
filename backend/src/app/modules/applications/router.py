"""Public OTP/submission POSTs and protected HR application review GETs."""

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Query, Request

from app.core.adapters import get_cv_storage, get_email_service
from app.core.security import HrPrincipal, SettingsDep, client_ip
from app.db.session import SessionDep
from app.modules.applications import review_service
from app.modules.applications.review_schemas import (
    INT64_MAX,
    PAGE_MAX,
    PAGE_SIZE_MAX,
    ApplicationDetailOut,
    ApplicationPageOut,
    StatusGroup,
)
from app.modules.applications.schemas import (
    ApplicationCreatedOut,
    ApplicationSubmitIn,
    OtpIssuedOut,
    OtpRequestIn,
)
from app.modules.applications.service import THANK_YOU, ApplicationService

router = APIRouter(prefix="/applications", tags=["applications"])


@router.get("", response_model=ApplicationPageOut)
async def list_applications(
    principal: HrPrincipal,
    session: SessionDep,
    q: Annotated[str | None, Query(max_length=200)] = None,
    status_group: StatusGroup = StatusGroup.ALL,
    page: Annotated[int, Query(ge=1, le=PAGE_MAX)] = 1,
    page_size: Annotated[int, Query(ge=1, le=PAGE_SIZE_MAX)] = 20,
) -> ApplicationPageOut:
    return await review_service.list_applications(
        session, q=q, status_group=status_group, page=page, page_size=page_size
    )


@router.get("/{application_id}", response_model=ApplicationDetailOut)
async def get_application_detail(
    application_id: Annotated[int, Path(ge=1, le=INT64_MAX)],
    principal: HrPrincipal,
    session: SessionDep,
) -> ApplicationDetailOut:
    return await review_service.get_application_detail(session, application_id)


@router.post("/otp", response_model=OtpIssuedOut)
async def request_otp(
    payload: OtpRequestIn,
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    storage=Depends(get_cv_storage),  # noqa: B008
    email_service=Depends(get_email_service),  # noqa: B008
) -> OtpIssuedOut:
    issued = await ApplicationService(session, settings).request_otp(
        submission_id=payload.submission_id,
        submission_token=payload.submission_token,
        job_id=payload.job_id,
        storage=storage,
        email_service=email_service,
        session_factory=request.app.state.session_factory,
        client_ip=client_ip(request, settings),
    )
    return OtpIssuedOut(
        expires_at=issued.expires_at, resend_available_at=issued.resend_available_at
    )


@router.post("", status_code=201, response_model=ApplicationCreatedOut)
async def submit_application(
    payload: ApplicationSubmitIn,
    session: SessionDep,
    settings: SettingsDep,
    storage=Depends(get_cv_storage),  # noqa: B008
) -> ApplicationCreatedOut:
    created = await ApplicationService(session, settings).submit(
        submission_id=payload.submission_id,
        submission_token=payload.submission_token,
        job_id=payload.job_id,
        otp_code=payload.otp_code,
        storage=storage,
    )
    return ApplicationCreatedOut(
        application_id=created.application_id,
        submitted_at=created.submitted_at,
        message=THANK_YOU,
    )
