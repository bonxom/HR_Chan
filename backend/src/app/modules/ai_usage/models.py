"""Accounting persistence; no foreign keys to recruitment business resources."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class _Rates:
    input_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    cache_read_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    cache_write_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)
    output_rate: Mapped[Decimal] = mapped_column(Numeric(18, 6), nullable=False)


def _rate_constraints():
    return tuple(
        CheckConstraint(f"{name} >= 0 AND {name} <= 1000000", name=f"{name}_valid")
        for name in ("input_rate", "cache_read_rate", "cache_write_rate", "output_rate")
    )


class AiPriceRevision(_Rates, Base):
    __tablename__ = "ai_price_revisions"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    scope: Mapped[str] = mapped_column(String(16), nullable=False)
    provider_key: Mapped[str | None] = mapped_column(String(64))
    requested_model: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="SET NULL")
    )
    __table_args__ = (
        *_rate_constraints(),
        CheckConstraint(
            "(scope='DEFAULT' AND provider_key IS NULL AND requested_model IS NULL) OR "
            "(scope='OVERRIDE' AND provider_key IS NOT NULL AND requested_model IS NOT NULL)",
            name="ai_price_scope_valid",
        ),
    )


class AiUsagePolicy(Base):
    __tablename__ = "ai_usage_policy"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, server_default="USD")
    monthly_limit_usd: Mapped[Decimal] = mapped_column(Numeric(24, 12), nullable=False)
    default_price_revision_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ai_price_revisions.id")
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    tracking_started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="SET NULL")
    )
    __table_args__ = (
        CheckConstraint("id=1 AND currency='USD' AND version>0", name="ai_policy_singleton"),
        CheckConstraint(
            "monthly_limit_usd >= 0 AND monthly_limit_usd <= 1000000", name="ai_policy_limit_valid"
        ),
    )


class AiPriceOverride(Base):
    __tablename__ = "ai_price_overrides"
    provider_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    requested_model: Mapped[str] = mapped_column(String(200), primary_key=True)
    revision_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ai_price_revisions.id"), nullable=False
    )


class AiBudgetPeriod(Base):
    __tablename__ = "ai_budget_periods"
    period_start: Mapped[date] = mapped_column(Date, primary_key=True)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    limit_usd: Mapped[Decimal] = mapped_column(Numeric(24, 12), nullable=False)
    usage_charged_usd: Mapped[Decimal] = mapped_column(
        Numeric(24, 12), nullable=False, server_default="0"
    )
    provisional_charged_usd: Mapped[Decimal] = mapped_column(
        Numeric(24, 12), nullable=False, server_default="0"
    )
    reserved_usd: Mapped[Decimal] = mapped_column(
        Numeric(24, 12), nullable=False, server_default="0"
    )
    accounting_anomaly: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    anomaly_acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    anomaly_acknowledged_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="SET NULL")
    )
    __table_args__ = (
        CheckConstraint(
            "starts_at < ends_at AND extract(day from period_start)=1", name="ai_period_bounds"
        ),
        CheckConstraint("limit_usd >= 0 AND limit_usd <= 1000000", name="ai_period_limit_valid"),
        *(
            CheckConstraint(
                f"{name} >= 0 AND {name} < 'Infinity'::numeric", name=f"ai_period_{name}_valid"
            )
            for name in ("usage_charged_usd", "provisional_charged_usd", "reserved_usd")
        ),
    )


class AiUsageCall(_Rates, Base):
    __tablename__ = "ai_usage_calls"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    period_start: Mapped[date] = mapped_column(
        ForeignKey("ai_budget_periods.period_start"), nullable=False
    )
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    dispatched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lease_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    operation: Mapped[str] = mapped_column(String(32), nullable=False)
    execution_source: Mapped[str] = mapped_column(String(8), nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("accounts.id", ondelete="SET NULL")
    )
    provider_key: Mapped[str] = mapped_column(String(64), nullable=False)
    provider_alias: Mapped[str] = mapped_column(String(64), nullable=False)
    requested_model: Mapped[str] = mapped_column(String(200), nullable=False)
    reported_model: Mapped[str | None] = mapped_column(String(200))
    price_revision_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("ai_price_revisions.id"), nullable=False
    )
    input_ceiling: Mapped[int] = mapped_column(BigInteger, nullable=False)
    output_cap: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reserved_usd: Mapped[Decimal] = mapped_column(Numeric(24, 12), nullable=False)
    charged_usd: Mapped[Decimal] = mapped_column(
        Numeric(24, 12), nullable=False, server_default="0"
    )
    input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    output_tokens: Mapped[int | None] = mapped_column(BigInteger)
    ordinary_input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    cache_read_tokens: Mapped[int | None] = mapped_column(BigInteger)
    cache_write_tokens: Mapped[int | None] = mapped_column(BigInteger)
    cache_detail: Mapped[str] = mapped_column(String(16), nullable=False, server_default="UNKNOWN")
    transport_status: Mapped[str] = mapped_column(String(16), nullable=False)
    charge_basis: Mapped[str] = mapped_column(String(16), nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(BigInteger)
    error_code: Mapped[str | None] = mapped_column(String(64))
    __table_args__ = (
        *_rate_constraints(),
        CheckConstraint(
            "operation IN ('cv_parse','cv_score','job_draft','candidate_compare',"
            "'interview_questions','reschedule_extract','job_query_rewrite','job_match_explain',"
            "'job_embedding','query_embedding','cv_embedding','talent_query_rewrite',"
            "'talent_match_explain','probation_plan')",
            name="ai_call_operation",
        ),
        CheckConstraint("execution_source IN ('API','WORKER','PUBLIC')", name="ai_call_source"),
        CheckConstraint(
            "transport_status IN ('RESERVED','DISPATCHED','SUCCEEDED','FAILED',"
            "'UNKNOWN','BLOCKED')",
            name="ai_call_status",
        ),
        CheckConstraint(
            "charge_basis IN ('RESERVED','USAGE','PROVISIONAL','ZERO')", name="ai_call_basis"
        ),
        CheckConstraint(
            "cache_detail IN ('COMPLETE','PARTIAL','UNKNOWN')", name="ai_call_cache_detail"
        ),
        CheckConstraint(
            "reserved_usd >= 0 AND reserved_usd < 'Infinity'::numeric AND "
            "charged_usd >= 0 AND charged_usd < 'Infinity'::numeric",
            name="ai_call_money",
        ),
        CheckConstraint("input_ceiling > 0 AND output_cap > 0", name="ai_call_bounds"),
        *(
            CheckConstraint(f"{name} IS NULL OR {name} >= 0", name=f"ai_call_{name}_valid")
            for name in (
                "input_tokens",
                "output_tokens",
                "ordinary_input_tokens",
                "cache_read_tokens",
                "cache_write_tokens",
                "duration_ms",
            )
        ),
        Index("ix_ai_calls_time", "started_at", "id"),
        Index("ix_ai_calls_period_basis", "period_start", "charge_basis"),
        Index("ix_ai_calls_operation_time", "operation", "started_at"),
        Index("ix_ai_calls_actor_time", "actor_id", "started_at"),
        Index("ix_ai_calls_model_time", "provider_key", "requested_model", "started_at"),
        Index("ix_ai_calls_recovery", "transport_status", "lease_expires_at"),
    )
