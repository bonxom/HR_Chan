"""Admin policy edits with optimistic versions and atomic audit records."""

from uuid import uuid4

from sqlalchemy import select

from app.core import clock
from app.core.exceptions import AppError
from app.modules.ai_usage import repository as repo
from app.modules.ai_usage.contracts import DEFAULT_RATES, AiBudgetUnverifiable
from app.modules.ai_usage.models import AiPriceOverride, AiPriceRevision
from app.modules.ai_usage.rules import RATE_FIELDS
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event


class AiUsageAdminService:
    def __init__(self, sessions):
        self.sessions = sessions

    async def _settings(self, session, policy):
        default = await session.get(AiPriceRevision, policy.default_price_revision_id)
        rows = (
            await session.execute(
                select(AiPriceOverride, AiPriceRevision)
                .join(AiPriceRevision, AiPriceRevision.id == AiPriceOverride.revision_id)
                .order_by(AiPriceOverride.provider_key, AiPriceOverride.requested_model)
            )
        ).all()
        return dict(
            currency="USD",
            monthly_limit_usd=policy.monthly_limit_usd,
            version=policy.version,
            tracking_started_at=policy.tracking_started_at,
            default_price={"revision_id": default.id, **repo.price_values(default)},
            initial_prices={name: getattr(DEFAULT_RATES, name) for name in RATE_FIELDS},
            overrides=[
                dict(
                    provider_key=p.provider_key,
                    model=p.requested_model,
                    revision_id=r.id,
                    **repo.price_values(r),
                )
                for p, r in rows
            ],
        )

    async def get_settings(self):
        async with self.sessions() as session:
            policy = await repo.lock_policy(session)
            return await self._settings(session, policy)

    async def _mutate(self, actor_id, payload, action, change):
        async with self.sessions() as session, session.begin():
            policy = await repo.lock_policy(session)
            if policy.version != payload.expected_version:
                raise AppError(
                    "Cấu hình đã thay đổi. Vui lòng tải lại.", 409, "ai_settings_conflict"
                )
            before = await self._settings(session, policy)
            await change(session, policy)
            policy.version += 1
            policy.updated_at = clock.utcnow()
            policy.updated_by = actor_id
            await session.flush()
            after = await self._settings(session, policy)

            # Audit only canonical safe settings. Decimal/UUID/datetime become strings.
            def safe(value):
                if isinstance(value, dict):
                    return {key: safe(item) for key, item in value.items()}
                if isinstance(value, list):
                    return [safe(item) for item in value]
                return value if value is None or isinstance(value, (int, bool, str)) else str(value)

            await record_event(
                session,
                AuditEventInput(
                    action=action,
                    outcome=AuditOutcome.SUCCESS,
                    actor_id=actor_id,
                    target_type="ai_usage",
                    target_id="1",
                    metadata={"changes": {"before": safe(before), "after": safe(after)}},
                ),
            )
        return {"settings": after}

    async def update_budget(self, actor_id, payload):
        async def change(session, policy):
            period = await repo.get_or_create_period(
                session, clock.utcnow(), policy.monthly_limit_usd
            )
            committed = period.limit_usd - repo.available_usd(period)
            if payload.monthly_limit_usd < committed:
                raise AppError(
                    "Hạn mức thấp hơn ngân sách đã dùng hoặc đang giữ.",
                    409,
                    "ai_budget_below_committed",
                )
            period.limit_usd = policy.monthly_limit_usd = payload.monthly_limit_usd

        return await self._mutate(actor_id, payload, AuditAction.AI_BUDGET_UPDATED, change)

    async def _price_change(self, actor_id, payload, *, override):
        async def change(session, policy):
            revision = AiPriceRevision(
                id=uuid4(),
                scope="OVERRIDE" if override else "DEFAULT",
                provider_key=payload.provider_key if override else None,
                requested_model=payload.model if override else None,
                created_by=actor_id,
                **{name: getattr(payload, name) for name in RATE_FIELDS},
            )
            session.add(revision)
            await session.flush()
            if override:
                pointer = await session.get(AiPriceOverride, (payload.provider_key, payload.model))
                if pointer:
                    pointer.revision_id = revision.id
                else:
                    session.add(
                        AiPriceOverride(
                            provider_key=payload.provider_key,
                            requested_model=payload.model,
                            revision_id=revision.id,
                        )
                    )
            else:
                policy.default_price_revision_id = revision.id

        return await self._mutate(actor_id, payload, AuditAction.AI_PRICE_UPDATED, change)

    async def update_default_price(self, actor_id, payload):
        return await self._price_change(actor_id, payload, override=False)

    async def upsert_override(self, actor_id, payload):
        return await self._price_change(actor_id, payload, override=True)

    async def remove_override(self, actor_id, payload):
        async def change(session, policy):
            pointer = await session.get(AiPriceOverride, (payload.provider_key, payload.model))
            if pointer:
                await session.delete(pointer)

        return await self._mutate(actor_id, payload, AuditAction.AI_PRICE_OVERRIDE_REMOVED, change)

    async def acknowledge_anomaly(self, actor_id, payload, capability):
        if capability is None or not capability.ready:
            raise AiBudgetUnverifiable()

        async def change(session, policy):
            period = await repo.lock_period(session, payload.period_start)
            period.accounting_anomaly = False
            period.anomaly_acknowledged_at = clock.utcnow()
            period.anomaly_acknowledged_by = actor_id

        return await self._mutate(actor_id, payload, AuditAction.AI_ANOMALY_ACKNOWLEDGED, change)
