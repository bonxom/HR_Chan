"""Admin email template endpoints (UC5.14)."""

from fastapi import APIRouter, Depends

from app.core.adapters import get_email_service
from app.core.security import AdminPrincipal, SettingsDep
from app.db.session import SessionDep
from app.modules.notifications import template_service
from app.modules.notifications.template_schemas import (
    TemplateContentIn,
    TemplateListOut,
    TemplateOut,
    TemplatePreviewOut,
    TemplateResetIn,
    TemplateTestOut,
    TemplateUpdateIn,
)

router = APIRouter(prefix="/admin/email-templates", tags=["email templates"])


@router.get("", response_model=TemplateListOut)
async def list_templates(principal: AdminPrincipal, session: SessionDep):
    return {"items": await template_service.list_templates(session)}


@router.patch("/{code}", response_model=TemplateOut)
async def update_template(
    code: str, payload: TemplateUpdateIn, principal: AdminPrincipal, session: SessionDep
):
    return await template_service.save_template(
        session,
        code,
        subject=payload.subject,
        body=payload.body,
        expected_updated_at=payload.expected_updated_at,
        actor_id=principal.account_id,
    )


@router.post("/{code}/preview", response_model=TemplatePreviewOut)
async def preview_template(code: str, payload: TemplateContentIn, principal: AdminPrincipal):
    rendered = template_service.preview(code, subject=payload.subject, body=payload.body)
    return TemplatePreviewOut(
        subject=rendered.subject, text_body=rendered.text_body, html_body=rendered.html_body
    )


@router.post("/{code}/test", response_model=TemplateTestOut)
async def send_test_mail(
    code: str,
    payload: TemplateContentIn,
    principal: AdminPrincipal,
    session: SessionDep,
    settings: SettingsDep,
    email_service=Depends(get_email_service),  # noqa: B008
):
    await template_service.send_test(
        session,
        settings,
        email_service,
        code,
        subject=payload.subject,
        body=payload.body,
        actor_id=principal.account_id,
    )
    return {"status": "sent"}


@router.post("/{code}/reset", response_model=TemplateOut)
async def reset_template(
    code: str, payload: TemplateResetIn, principal: AdminPrincipal, session: SessionDep
):
    return await template_service.reset_template(
        session,
        code,
        expected_updated_at=payload.expected_updated_at,
        actor_id=principal.account_id,
    )
