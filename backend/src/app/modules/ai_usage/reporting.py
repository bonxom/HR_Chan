"""Safe accounting projections and SQL aggregates in consistent read snapshots."""

import base64
import hashlib
import json
from datetime import datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import String, and_, case, cast, func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError

from app.core import clock
from app.core.exceptions import AppError
from app.modules.accounts.models import Account
from app.modules.ai_usage import repository as repo
from app.modules.ai_usage.contracts import AiAccountingUnavailable
from app.modules.ai_usage.models import AiBudgetPeriod, AiUsageCall
from app.modules.ai_usage.rules import reservation_cost
from app.modules.ai_usage.schemas import (
    AiBudgetRead,
    AiUsageCallPageRead,
    AiUsageCallRead,
    AiUsageFilters,
    AiUsageSummaryRead,
    UsageGroupRead,
    UsageTotalsRead,
)


def _filter_digest(filters):
    body = json.dumps(filters.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode()).hexdigest()


def encode_call_cursor(timestamp, identifier, filters):
    payload = {
        "ts": timestamp.isoformat(),
        "id": str(identifier),
        "filters": _filter_digest(filters),
    }
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode()


def decode_call_cursor(value, filters):
    try:
        if not isinstance(value, str) or not 1 <= len(value) <= 2048:
            raise ValueError
        data = json.loads(base64.b64decode(value, altchars=b"-_", validate=True))
        if set(data) != {"ts", "id", "filters"} or data["filters"] != _filter_digest(filters):
            raise ValueError
        timestamp = datetime.fromisoformat(data["ts"])
        if timestamp.utcoffset() is None:
            raise ValueError
        return timestamp, UUID(data["id"])
    except (ValueError, TypeError, KeyError, UnicodeError, AttributeError):
        raise ValueError("Invalid usage cursor") from None


def _filtered(statement, filters):
    c = AiUsageCall
    statement = statement.where(c.started_at >= filters.from_ts, c.started_at < filters.to_ts)
    for field, column in [
        ("operation", c.operation),
        ("provider_key", c.provider_key),
        ("model", c.requested_model),
        ("actor_id", c.actor_id),
        ("execution_source", c.execution_source),
        ("status", c.transport_status),
    ]:
        value = getattr(filters, field)
        if value is not None:
            statement = statement.where(column == value)
    return statement


def _metrics():
    c = AiUsageCall
    known = c.charge_basis == "USAGE"
    return [
        func.count().filter(c.dispatched_at.is_not(None)).label("dispatched_calls"),
        func.count().filter(c.transport_status == "BLOCKED").label("blocked_attempts"),
        func.count()
        .filter(c.dispatched_at.is_not(None), c.transport_status.in_(["FAILED", "UNKNOWN"]))
        .label("provider_error_count"),
        func.count()
        .filter(c.dispatched_at.is_not(None), c.charge_basis != "USAGE")
        .label("unknown_usage_count"),
        func.coalesce(func.sum(c.charged_usd).filter(known), 0).label("usage_charged_usd"),
        func.coalesce(func.sum(c.charged_usd).filter(c.charge_basis == "PROVISIONAL"), 0).label(
            "provisional_charged_usd"
        ),
        *[
            func.sum(getattr(c, name)).filter(known).label(name)
            for name in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")
        ],
        func.count().filter(known, c.cache_detail == "COMPLETE").label("cache_known_calls"),
    ]


def _totals(row):
    values = dict(row)
    count = values["dispatched_calls"]
    values["cache_coverage"] = (
        Decimal(values["cache_known_calls"]) / Decimal(count) if count else None
    )
    cached, total = values.get("cache_read_tokens"), values.get("input_tokens")
    values["confirmed_cache_hit_ratio"] = (
        Decimal(cached) / Decimal(total) if cached is not None and total else None
    )
    return values


class AiUsageReportingService:
    def __init__(self, sessions, meter=None):
        self.sessions = sessions
        self.meter = meter

    async def _aggregate(self, session, filters, group=None, label=None):
        expressions = _metrics()
        if group is not None:
            expressions += [
                group.label("key"),
                (label if label is not None else group).label("label"),
            ]
        query = _filtered(
            select(*expressions)
            .select_from(AiUsageCall)
            .outerjoin(Account, Account.id == AiUsageCall.actor_id),
            filters,
        )
        if group is not None:
            query = query.group_by(group, label if label is not None else group).order_by(group)
        rows = (await session.execute(query)).mappings().all()
        if group is None:
            return UsageTotalsRead(**_totals(rows[0]))
        return [
            UsageGroupRead(**(_totals(row) | {"key": str(row["key"]), "label": str(row["label"])}))
            for row in rows
        ]

    async def summary(self, filters):
        try:
            async with self.sessions() as session, session.begin():
                await session.execute(
                    text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                )
                c = AiUsageCall
                day = cast(func.timezone("Asia/Ho_Chi_Minh", c.started_at), String)
                day = func.to_char(func.timezone("Asia/Ho_Chi_Minh", c.started_at), "YYYY-MM-DD")
                actor = case(
                    (c.execution_source == "WORKER", "SYSTEM"),
                    (c.execution_source == "PUBLIC", "PUBLIC"),
                    else_=func.coalesce(cast(c.actor_id, String), "DELETED"),
                )
                actor_label = case(
                    (c.execution_source == "WORKER", "Hệ thống"),
                    (c.execution_source == "PUBLIC", "Ứng viên (công khai)"),
                    else_=func.coalesce(Account.full_name, "Tài khoản đã xóa"),
                )
                return AiUsageSummaryRead(
                    from_ts=filters.from_ts,
                    to_ts=filters.to_ts,
                    totals=await self._aggregate(session, filters),
                    daily=await self._aggregate(session, filters, day),
                    by_operation=await self._aggregate(session, filters, c.operation),
                    by_model=await self._aggregate(
                        session,
                        filters,
                        func.concat(c.provider_key, ":", c.requested_model),
                        c.requested_model,
                    ),
                    by_actor=await self._aggregate(session, filters, actor, actor_label),
                )
        except SQLAlchemyError:
            raise AiAccountingUnavailable() from None

    async def calls(self, filters, cursor=None, limit=25):
        if not 1 <= limit <= 100:
            raise AppError("Invalid page size", 422, "invalid_cursor")
        c = AiUsageCall
        query = _filtered(
            select(c, Account.full_name).outerjoin(Account, Account.id == c.actor_id), filters
        )
        if cursor is not None:
            try:
                timestamp, identifier = decode_call_cursor(cursor, filters)
            except ValueError:
                raise AppError("Invalid usage cursor", 422, "invalid_cursor") from None
            query = query.where(
                or_(c.started_at < timestamp, and_(c.started_at == timestamp, c.id < identifier))
            )
        try:
            async with self.sessions() as session:
                rows = (
                    await session.execute(
                        query.order_by(c.started_at.desc(), c.id.desc()).limit(limit + 1)
                    )
                ).all()
                items = []
                for call, actor_name in rows[:limit]:
                    values = {
                        name: getattr(call, name)
                        for name in AiUsageCallRead.model_fields
                        if name != "actor_name"
                    }
                    items.append(AiUsageCallRead(**values, actor_name=actor_name))
                next_cursor = (
                    encode_call_cursor(items[-1].started_at, items[-1].id, filters)
                    if len(rows) > limit
                    else None
                )
                return AiUsageCallPageRead(items=items, next_cursor=next_cursor)
        except SQLAlchemyError:
            raise AiAccountingUnavailable() from None

    async def budget(self):
        if self.meter is not None:
            await self.meter.refresh_capability()
        try:
            async with self.sessions() as session, session.begin():
                policy = await repo.lock_policy(session)
                period = await repo.get_or_create_period(
                    session, clock.utcnow(), policy.monthly_limit_usd
                )
                key = period.period_start
            async with self.sessions() as session, session.begin():
                await session.execute(
                    text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                )
                period = await session.get(AiBudgetPeriod, key)
                filters = AiUsageFilters(from_ts=period.starts_at, to_ts=period.ends_at)
                totals = await self._aggregate(session, filters)
                # Period attribution follows admission, even when completion crosses midnight.
                available = repo.available_usd(period)
                anomaly_period_start = await repo.first_unacknowledged_anomaly(session)
                reason = None
                if anomaly_period_start is not None:
                    reason = "accounting_anomaly"
                elif self.meter is not None and (
                    self.meter.capability is None or not self.meter.capability.ready
                ):
                    reason = "capability_unverified"
                elif available <= 0:
                    reason = "budget_exhausted"
                elif self.meter is not None and self.meter.capability is not None:
                    price = await repo.resolve_price(
                        session, self.meter.provider_key, self.meter.model
                    )
                    if reservation_cost(self.meter.capability, repo.rates_from(price)) > available:
                        reason = "insufficient_reservation"
                values = totals.model_dump() | dict(
                    period_start=key,
                    starts_at=period.starts_at,
                    ends_at=period.ends_at,
                    limit_usd=period.limit_usd,
                    reserved_usd=period.reserved_usd,
                    usage_charged_usd=period.usage_charged_usd,
                    provisional_charged_usd=period.provisional_charged_usd,
                    available_usd=available,
                    accounting_anomaly=anomaly_period_start is not None,
                    anomaly_period_start=anomaly_period_start,
                    blocked_reason=reason,
                )
                return AiBudgetRead(**values)
        except SQLAlchemyError:
            raise AiAccountingUnavailable() from None
