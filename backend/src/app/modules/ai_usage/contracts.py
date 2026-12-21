"""Immutable values shared by the metering boundary and accounting services."""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from app.core.exceptions import AppError


class Operation(StrEnum):
    CV_PARSE = "cv_parse"
    CV_SCORE = "cv_score"
    JOB_DRAFT = "job_draft"
    CANDIDATE_COMPARE = "candidate_compare"
    INTERVIEW_QUESTIONS = "interview_questions"
    RESCHEDULE_EXTRACT = "reschedule_extract"
    JOB_QUERY_REWRITE = "job_query_rewrite"
    JOB_MATCH_EXPLAIN = "job_match_explain"
    JOB_EMBEDDING = "job_embedding"
    QUERY_EMBEDDING = "query_embedding"
    CV_EMBEDDING = "cv_embedding"
    TALENT_QUERY_REWRITE = "talent_query_rewrite"
    TALENT_MATCH_EXPLAIN = "talent_match_explain"
    PROBATION_PLAN = "probation_plan"


class TransportStatus(StrEnum):
    RESERVED = "RESERVED"
    DISPATCHED = "DISPATCHED"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    UNKNOWN = "UNKNOWN"
    BLOCKED = "BLOCKED"


class ChargeBasis(StrEnum):
    RESERVED = "RESERVED"
    USAGE = "USAGE"
    PROVISIONAL = "PROVISIONAL"
    ZERO = "ZERO"


@dataclass(frozen=True)
class PriceRates:
    input_rate: Decimal
    cache_read_rate: Decimal
    cache_write_rate: Decimal
    output_rate: Decimal


DEFAULT_RATES = PriceRates(Decimal(".30"), Decimal(".006"), Decimal(".30"), Decimal("1.20"))
DEFAULT_LIMIT = Decimal("100")


@dataclass(frozen=True)
class UsageCounts:
    input_tokens: int
    output_tokens: int
    ordinary_input_tokens: int | None
    cache_read_tokens: int | None
    cache_write_tokens: int | None
    cache_detail: str


EXECUTION_SOURCES = frozenset({"API", "WORKER", "PUBLIC"})


def valid_call_context(execution_source: str, actor_id: UUID | None) -> bool:
    """API calls carry the signed-in actor; WORKER and anonymous PUBLIC calls never do."""
    return execution_source in EXECUTION_SOURCES and (execution_source == "API") == (
        actor_id is not None
    )


@dataclass(frozen=True)
class CallContext:
    execution_source: str
    actor_id: UUID | None


@dataclass(frozen=True)
class Capability:
    profile: str
    input_ceiling: int
    output_cap: int
    output_parameter: str
    ready: bool
    context_window: int | None = None
    max_output_tokens: int | None = None
    source: str | None = None
    status_reason: str | None = None
    checked_at: datetime | None = None


@dataclass(frozen=True)
class Reservation:
    id: UUID
    period_start: date
    reserved_usd: Decimal
    rates: PriceRates
    capability: Capability


class AiUsageError(AppError):
    """Accounting errors must never be mapped to provider retries."""


class AiBudgetDenied(AiUsageError):
    def __init__(self):
        super().__init__(
            "Ngân sách AI hiện không đủ cho yêu cầu này. Vui lòng liên hệ quản trị viên "
            "hoặc thử lại sau.",
            409,
            "ai_budget_exceeded",
        )


class AiBudgetUnverifiable(AiUsageError):
    def __init__(self):
        super().__init__(
            "Chức năng AI chưa sẵn sàng. Vui lòng liên hệ quản trị viên.",
            503,
            "ai_budget_unverifiable",
        )


class AiAccountingUnavailable(AiUsageError):
    def __init__(self):
        super().__init__(
            "Chức năng AI tạm thời chưa sẵn sàng. Vui lòng thử lại sau.",
            503,
            "ai_accounting_unavailable",
        )
