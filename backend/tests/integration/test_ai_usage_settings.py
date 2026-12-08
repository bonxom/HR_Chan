import asyncio
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.core.exceptions import AppError
from app.modules.ai_usage import repository
from app.modules.ai_usage.models import AiPriceRevision, AiUsagePolicy
from app.modules.ai_usage.schemas import (
    AiBudgetUpdate,
    AiPriceOverrideDelete,
    AiPriceOverrideUpdate,
)
from app.modules.ai_usage.service import AiUsageAdminService
from app.modules.audit.models import AuditEvent


async def test_two_same_version_updates_only_one_succeeds(usage_env):
    service = AiUsageAdminService(usage_env.sessions)
    results = await asyncio.gather(
        *[
            service.update_budget(
                usage_env.admin_id, AiBudgetUpdate(monthly_limit_usd=str(limit), expected_version=1)
            )
            for limit in (150, 160)
        ],
        return_exceptions=True,
    )
    assert sum(isinstance(result, dict) for result in results) == 1
    assert sum(isinstance(result, AppError) for result in results) == 1


async def test_audit_failure_rolls_back_policy(usage_env, monkeypatch):
    async def fail(*args, **kwargs):
        raise RuntimeError("audit unavailable")

    monkeypatch.setattr("app.modules.ai_usage.service.record_event", fail)
    with pytest.raises(RuntimeError):
        await AiUsageAdminService(usage_env.sessions).update_budget(
            usage_env.admin_id, AiBudgetUpdate(monthly_limit_usd="150", expected_version=1)
        )
    async with usage_env.sessions() as session:
        assert (await session.get(AiUsagePolicy, 1)).monthly_limit_usd == 100


pytestmark = pytest.mark.database


async def test_budget_update_is_versioned_and_audited(usage_env):
    service = AiUsageAdminService(usage_env.sessions)
    result = await service.update_budget(
        usage_env.admin_id, AiBudgetUpdate(monthly_limit_usd="150", expected_version=1)
    )
    assert result["settings"]["monthly_limit_usd"] == Decimal("150")
    assert result["settings"]["version"] == 2
    with pytest.raises(AppError) as conflict:
        await service.update_budget(
            usage_env.admin_id, AiBudgetUpdate(monthly_limit_usd="160", expected_version=1)
        )
    assert conflict.value.code == "ai_settings_conflict"
    async with usage_env.sessions() as session:
        assert (
            len(
                (
                    await session.scalars(
                        select(AuditEvent).where(AuditEvent.action == "ai_usage.budget_updated")
                    )
                ).all()
            )
            == 1
        )


async def test_cannot_lower_below_commitments(usage_env):
    async with usage_env.sessions() as session:
        policy = await repository.lock_policy(session)
        period = await repository.get_or_create_period(
            session, usage_env.now, policy.monthly_limit_usd
        )
        period.reserved_usd = Decimal("10")
        await session.commit()
    with pytest.raises(AppError) as error:
        await AiUsageAdminService(usage_env.sessions).update_budget(
            usage_env.admin_id, AiBudgetUpdate(monthly_limit_usd="9", expected_version=1)
        )
    assert error.value.code == "ai_budget_below_committed"


async def test_override_is_complete_exact_and_removal_restores_fallback(usage_env):
    service = AiUsageAdminService(usage_env.sessions)
    payload = AiPriceOverrideUpdate(
        provider_key=usage_env.provider_key,
        model=usage_env.model,
        input_rate="2",
        cache_read_rate="1",
        cache_write_rate="2",
        output_rate="3",
        expected_version=1,
    )
    await service.upsert_override(usage_env.admin_id, payload)
    async with usage_env.sessions() as session:
        matched = await repository.resolve_price(session, usage_env.provider_key, usage_env.model)
        other = await repository.resolve_price(session, usage_env.provider_key, "another-model")
        assert matched.input_rate == 2
        assert other.input_rate == Decimal(".30")
        historical_id = matched.id
    await service.remove_override(
        usage_env.admin_id,
        AiPriceOverrideDelete(
            provider_key=usage_env.provider_key, model=usage_env.model, expected_version=2
        ),
    )
    async with usage_env.sessions() as session:
        assert (
            await repository.resolve_price(session, usage_env.provider_key, usage_env.model)
        ).input_rate == Decimal(".30")
        assert (await session.get(AiPriceRevision, historical_id)).input_rate == 2
