"""Pure usage normalization, conservative pricing and company month boundaries."""

from datetime import UTC, date, datetime
from decimal import ROUND_CEILING, Decimal, localcontext
from zoneinfo import ZoneInfo

from app.modules.ai_usage.contracts import Capability, PriceRates, UsageCounts

COMPANY_TZ = ZoneInfo("Asia/Ho_Chi_Minh")
QUANTUM = Decimal("0.000000000001")
RATE_FIELDS = ("input_rate", "cache_read_rate", "cache_write_rate", "output_rate")
COUNT_FIELDS = (
    "input_tokens",
    "output_tokens",
    "ordinary_input_tokens",
    "cache_read_tokens",
    "cache_write_tokens",
)


def _count(value):
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError("Invalid usage count")
    return value


def normalize_usage(raw: object, *, writes_are_separate: bool) -> UsageCounts | None:
    if not isinstance(raw, dict):
        return None
    try:
        total = _count(raw["prompt_tokens"])
        output = _count(raw["completion_tokens"])
        if raw.get("total_tokens") is not None and _count(raw["total_tokens"]) != total + output:
            raise ValueError("Conflicting total")
        details = raw.get("prompt_tokens_details", {})
        if details is None:
            details = {}
        if not isinstance(details, dict):
            raise ValueError("Invalid cache details")
        cached = (
            _count(details["cached_tokens"]) if details.get("cached_tokens") is not None else None
        )
        if raw.get("prompt_cache_hit_tokens") is not None:
            native = _count(raw["prompt_cache_hit_tokens"])
            if cached is not None and cached != native:
                raise ValueError("Conflicting cache aliases")
            cached = native
        if raw.get("prompt_cache_miss_tokens") is not None:
            miss = _count(raw["prompt_cache_miss_tokens"])
            if miss > total or cached is not None and miss + cached != total:
                raise ValueError("Conflicting cache total")
            cached = total - miss
        written = (
            _count(details["cache_write_tokens"])
            if details.get("cache_write_tokens") is not None
            else None
        )
        if not writes_are_separate:
            if written not in (None, 0):
                raise ValueError("Unexpected separate write category")
            written = 0
        if (cached or 0) + (written or 0) > total:
            raise ValueError("Cache counts exceed input")
        complete = cached is not None and written is not None
        ordinary = total - cached - written if complete else None
        state = "COMPLETE" if complete else "PARTIAL" if cached is not None else "UNKNOWN"
        if cached is None and written not in (None, 0):
            state = "PARTIAL"
        return UsageCounts(total, output, ordinary, cached, written, state)
    except (KeyError, TypeError, ValueError):
        return None


def rounded_usd(value: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 60
        return value.quantize(QUANTUM, rounding=ROUND_CEILING)


def calculate_cost(usage: UsageCounts, rates: PriceRates) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 60
        cached, written = usage.cache_read_tokens or 0, usage.cache_write_tokens or 0
        remainder = usage.input_tokens - cached - written
        rate = (
            rates.input_rate
            if usage.cache_detail == "COMPLETE"
            else max(rates.input_rate, rates.cache_read_rate, rates.cache_write_rate)
        )
        amount = (
            remainder * rate
            + cached * rates.cache_read_rate
            + written * rates.cache_write_rate
            + usage.output_tokens * rates.output_rate
        )
        return rounded_usd(amount / Decimal(1_000_000))


def reservation_cost(capability: Capability, rates: PriceRates) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 60
        return rounded_usd(
            (
                capability.input_ceiling
                * max(rates.input_rate, rates.cache_read_rate, rates.cache_write_rate)
                + capability.output_cap * rates.output_rate
            )
            / Decimal(1_000_000)
        )


def month_bounds(now: datetime) -> tuple[date, datetime, datetime]:
    if now.utcoffset() is None:
        raise ValueError("Timezone required")
    local = now.astimezone(COMPANY_TZ)
    start = datetime(local.year, local.month, 1, tzinfo=COMPANY_TZ)
    year, month = (local.year + 1, 1) if local.month == 12 else (local.year, local.month + 1)
    end = datetime(year, month, 1, tzinfo=COMPANY_TZ)
    return start.date(), start.astimezone(UTC), end.astimezone(UTC)
