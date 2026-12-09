"""Admin-only settings and usage HTTP contracts."""

import re
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from app.core.adapters import get_ai_usage_admin_service, get_ai_usage_reporting_service
from app.core.security import AdminPrincipal
from app.modules.ai_usage.reporting import AiUsageReportingService
from app.modules.ai_usage.schemas import (
    AiAnomalyAcknowledge,
    AiBudgetRead,
    AiBudgetUpdate,
    AiPriceOverrideDelete,
    AiPriceOverrideUpdate,
    AiPriceUpdate,
    AiSettingsMutationRead,
    AiUsageCallPageRead,
    AiUsageFilters,
    AiUsageSettingsRead,
    AiUsageSummaryRead,
)
from app.modules.ai_usage.service import AiUsageAdminService

AdminServiceDep = Annotated[AiUsageAdminService, Depends(get_ai_usage_admin_service)]
ReportingServiceDep = Annotated[AiUsageReportingService, Depends(get_ai_usage_reporting_service)]


def _no_store(response: Response):
    response.headers["Cache-Control"] = "private, no-store"


router = APIRouter(prefix="/admin/ai-usage", tags=["ai-usage"], dependencies=[Depends(_no_store)])


async def _settings_response(values, request):
    meter = request.app.state.ai_usage_meter
    capability = await meter.refresh_capability()
    model = (
        meter.model
        if isinstance(meter.model, str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,199}", meter.model)
        else None
    )
    return AiUsageSettingsRead(
        **values,
        configured_provider_key=meter.provider_key,
        configured_model=model,
        capability_ready=bool(meter.capability and meter.capability.ready),
        model_capabilities=(
            dict(
                context_window=capability.context_window,
                max_output_tokens=capability.max_output_tokens,
                input_ceiling=capability.input_ceiling if capability.ready else None,
                output_cap=capability.output_cap if capability.ready else None,
                output_parameter=capability.output_parameter if capability.ready else None,
                source=capability.source,
                status_reason=capability.status_reason,
                checked_at=capability.checked_at,
            )
            if capability is not None
            else None
        ),
    )


async def _mutation_response(result, request, reporting):
    return AiSettingsMutationRead(
        settings=await _settings_response(result["settings"], request),
        budget=await reporting.budget(),
    )


@router.get("/settings", response_model=AiUsageSettingsRead)
async def settings(principal: AdminPrincipal, request: Request, service: AdminServiceDep):
    return await _settings_response(await service.get_settings(), request)


@router.get("/budget", response_model=AiBudgetRead)
async def budget(principal: AdminPrincipal, service: ReportingServiceDep):
    return await service.budget()


@router.get("/summary", response_model=AiUsageSummaryRead)
async def summary(
    principal: AdminPrincipal,
    filters: Annotated[AiUsageFilters, Query()],
    service: ReportingServiceDep,
):
    return await service.summary(filters)


@router.get("/calls", response_model=AiUsageCallPageRead)
async def calls(
    principal: AdminPrincipal,
    request: Request,
    service: ReportingServiceDep,
    cursor: str | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
):
    # Pagination parameters are not report filters. Validate the remaining query
    # through the same filter model used by /summary, preserving unknown-field rejection.
    from fastapi.exceptions import RequestValidationError
    from pydantic import ValidationError

    try:
        filters = AiUsageFilters.model_validate(
            {
                key: value
                for key, value in request.query_params.items()
                if key not in {"cursor", "limit"}
            }
        )
    except ValidationError as exc:
        errors = [{**error, "loc": ("query", *error["loc"]), "ctx": None} for error in exc.errors()]
        raise RequestValidationError(errors) from None
    return await service.calls(filters, cursor, limit)


@router.put("/budget", response_model=AiSettingsMutationRead)
async def update_budget(
    payload: AiBudgetUpdate,
    principal: AdminPrincipal,
    request: Request,
    service: AdminServiceDep,
    reporting: ReportingServiceDep,
):
    return await _mutation_response(
        await service.update_budget(principal.account_id, payload), request, reporting
    )


@router.put("/prices/default", response_model=AiSettingsMutationRead)
async def update_default_price(
    payload: AiPriceUpdate,
    principal: AdminPrincipal,
    request: Request,
    service: AdminServiceDep,
    reporting: ReportingServiceDep,
):
    return await _mutation_response(
        await service.update_default_price(principal.account_id, payload), request, reporting
    )


@router.put("/prices/override", response_model=AiSettingsMutationRead)
async def update_override(
    payload: AiPriceOverrideUpdate,
    principal: AdminPrincipal,
    request: Request,
    service: AdminServiceDep,
    reporting: ReportingServiceDep,
):
    return await _mutation_response(
        await service.upsert_override(principal.account_id, payload), request, reporting
    )


@router.delete("/prices/override", response_model=AiSettingsMutationRead)
async def remove_override(
    payload: AiPriceOverrideDelete,
    principal: AdminPrincipal,
    request: Request,
    service: AdminServiceDep,
    reporting: ReportingServiceDep,
):
    return await _mutation_response(
        await service.remove_override(principal.account_id, payload), request, reporting
    )


@router.post("/acknowledge-anomaly", response_model=AiSettingsMutationRead)
async def acknowledge(
    payload: AiAnomalyAcknowledge,
    principal: AdminPrincipal,
    request: Request,
    service: AdminServiceDep,
    reporting: ReportingServiceDep,
):
    result = await service.acknowledge_anomaly(
        principal.account_id, payload, await request.app.state.ai_usage_meter.refresh_capability()
    )
    return await _mutation_response(result, request, reporting)
