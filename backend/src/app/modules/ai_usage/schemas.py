"""Validated Admin inputs and allowlisted accounting DTOs."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_serializer,
    model_validator,
)

from app.core import clock
from app.modules.ai_usage.contracts import Operation, TransportStatus
from app.modules.ai_usage.rules import month_bounds


def _decimal_string(value):
    if not isinstance(value, str):
        raise ValueError("Use a decimal string")
    return value


Money = Annotated[
    Decimal,
    BeforeValidator(_decimal_string),
    Field(ge=0, le=1000000, max_digits=19, decimal_places=12, allow_inf_nan=False),
]
Rate = Annotated[
    Decimal,
    BeforeValidator(_decimal_string),
    Field(ge=0, le=1000000, max_digits=13, decimal_places=6, allow_inf_nan=False),
]


class _Update(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1, strict=True)


class AiBudgetUpdate(_Update):
    monthly_limit_usd: Money


class AiPriceUpdate(_Update):
    input_rate: Rate
    cache_read_rate: Rate
    cache_write_rate: Rate
    output_rate: Rate


class AiPriceOverrideDelete(_Update):
    provider_key: str = Field(pattern=r"^[0-9a-f]{64}$")
    model: str = Field(min_length=1, max_length=200, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$")


class AiPriceOverrideUpdate(AiPriceUpdate, AiPriceOverrideDelete):
    pass


class AiAnomalyAcknowledge(_Update):
    period_start: date


class _Read(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    @field_serializer("*", when_used="json")
    def canonical_decimals(self, value):
        return format(value, "f") if isinstance(value, Decimal) else value


class AiRatesRead(_Read):
    input_rate: Decimal
    cache_read_rate: Decimal
    cache_write_rate: Decimal
    output_rate: Decimal


class AiPriceRead(AiRatesRead):
    revision_id: UUID


class AiOverrideRead(AiPriceRead):
    provider_key: str
    model: str


class AiModelCapabilitiesRead(_Read):
    context_window: int | None
    max_output_tokens: int | None
    input_ceiling: int | None
    output_cap: int | None
    output_parameter: str | None
    source: str | None
    status_reason: str | None
    checked_at: datetime | None


class AiUsageSettingsRead(_Read):
    currency: Literal["USD"] = "USD"
    monthly_limit_usd: Decimal
    version: int
    tracking_started_at: datetime
    default_price: AiPriceRead
    initial_prices: AiRatesRead
    overrides: list[AiOverrideRead]
    configured_provider_key: str | None = None
    configured_model: str | None = None
    provider_alias: str = "Configured AI provider"
    capability_ready: bool = False
    model_capabilities: AiModelCapabilitiesRead | None = None


class AiUsageFilters(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)
    from_ts: datetime | None = Field(default=None, alias="from")
    to_ts: datetime | None = Field(default=None, alias="to")
    operation: Operation | None = None
    provider_key: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    model: str | None = Field(default=None, max_length=200)
    actor_id: UUID | None = None
    execution_source: Literal["API", "WORKER", "PUBLIC"] | None = None
    status: TransportStatus | None = None

    @model_validator(mode="after")
    def valid_window(self):
        import calendar

        _, start, end = month_bounds(clock.utcnow())
        self.from_ts = self.from_ts or start
        self.to_ts = self.to_ts or end
        if self.from_ts.utcoffset() is None or self.to_ts.utcoffset() is None:
            raise ValueError("Timezone required")
        if self.from_ts >= self.to_ts:
            raise ValueError("Invalid report interval")
        first = self.from_ts
        maximum = first.replace(
            year=first.year + 1,
            day=min(first.day, calendar.monthrange(first.year + 1, first.month)[1]),
        )
        if self.to_ts > maximum:
            raise ValueError("Report range exceeds twelve calendar months")
        return self


class UsageTotalsRead(_Read):
    dispatched_calls: int = 0
    blocked_attempts: int = 0
    provider_error_count: int = 0
    unknown_usage_count: int = 0
    usage_charged_usd: Decimal = Decimal(0)
    provisional_charged_usd: Decimal = Decimal(0)
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_write_tokens: int | None = None
    cache_known_calls: int = 0
    cache_coverage: Decimal | None = None
    confirmed_cache_hit_ratio: Decimal | None = None


class UsageGroupRead(UsageTotalsRead):
    key: str
    label: str


class AiUsageSummaryRead(_Read):
    from_ts: datetime
    to_ts: datetime
    timezone: str = "Asia/Ho_Chi_Minh"
    totals: UsageTotalsRead
    daily: list[UsageGroupRead]
    by_operation: list[UsageGroupRead]
    by_model: list[UsageGroupRead]
    by_actor: list[UsageGroupRead]


class AiBudgetRead(UsageTotalsRead):
    period_start: date
    starts_at: datetime
    ends_at: datetime
    timezone: str = "Asia/Ho_Chi_Minh"
    currency: Literal["USD"] = "USD"
    limit_usd: Decimal
    reserved_usd: Decimal
    available_usd: Decimal
    accounting_anomaly: bool
    anomaly_period_start: date | None = None
    blocked_reason: str | None


class AiUsageCallRead(AiRatesRead):
    id: UUID
    period_start: date
    started_at: datetime
    dispatched_at: datetime | None
    finished_at: datetime | None
    operation: Operation
    execution_source: Literal["API", "WORKER", "PUBLIC"]
    actor_id: UUID | None
    actor_name: str | None = None
    provider_key: str
    provider_alias: str
    requested_model: str
    reported_model: str | None
    price_revision_id: UUID
    reserved_usd: Decimal
    charged_usd: Decimal
    input_tokens: int | None
    output_tokens: int | None
    ordinary_input_tokens: int | None
    cache_read_tokens: int | None
    cache_write_tokens: int | None
    cache_detail: str
    transport_status: TransportStatus
    charge_basis: str
    duration_ms: int | None
    error_code: str | None


class AiUsageCallPageRead(_Read):
    items: list[AiUsageCallRead]
    next_cursor: str | None


class AiSettingsMutationRead(_Read):
    settings: AiUsageSettingsRead
    budget: AiBudgetRead
