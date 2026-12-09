from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.modules.ai_usage.contracts import Capability, PriceRates
from app.modules.ai_usage.rules import (
    calculate_cost,
    month_bounds,
    normalize_usage,
    reservation_cost,
)

RATES = PriceRates(Decimal(".30"), Decimal(".006"), Decimal(".30"), Decimal("1.20"))


def test_cache_is_a_subset_of_input():
    usage = normalize_usage(
        {
            "prompt_tokens": 10000,
            "completion_tokens": 500,
            "prompt_tokens_details": {"cached_tokens": 8000, "cache_write_tokens": 0},
        },
        writes_are_separate=True,
    )
    assert usage.input_tokens == 10000
    assert usage.ordinary_input_tokens == 2000
    assert usage.cache_detail == "COMPLETE"
    assert calculate_cost(usage, RATES) == Decimal("0.001248000000")


def test_native_cache_aliases_are_counted_once():
    usage = normalize_usage(
        {
            "prompt_tokens": 10,
            "completion_tokens": 2,
            "total_tokens": 12,
            "prompt_cache_hit_tokens": 8,
            "prompt_cache_miss_tokens": 2,
            "prompt_tokens_details": {"cached_tokens": 8},
            "completion_tokens_details": {"reasoning_tokens": 1},
        },
        writes_are_separate=False,
    )
    assert usage.cache_read_tokens == 8
    assert usage.cache_write_tokens == 0
    assert usage.output_tokens == 2
    assert usage.cache_detail == "COMPLETE"


@pytest.mark.parametrize(
    "patch",
    [
        {"prompt_tokens": True},
        {"completion_tokens": -1},
        {"prompt_tokens": 1.5},
        {"prompt_tokens": Decimal("1.0")},
        {"total_tokens": 100},
        {"prompt_tokens_details": {"cached_tokens": 11}},
        {"prompt_cache_hit_tokens": 8, "prompt_cache_miss_tokens": 3},
        {"prompt_cache_hit_tokens": 8, "prompt_tokens_details": {"cached_tokens": 7}},
        {"prompt_tokens": float("inf")},
        {"prompt_tokens": 2**63},
    ],
)
def test_invalid_usage_remains_unknown(patch):
    raw = {"prompt_tokens": 10, "completion_tokens": 2, **patch}
    assert normalize_usage(raw, writes_are_separate=True) is None


def test_missing_cache_is_unknown_and_uses_highest_rate():
    usage = normalize_usage({"prompt_tokens": 10, "completion_tokens": 0}, writes_are_separate=True)
    assert usage.cache_read_tokens is None
    assert usage.ordinary_input_tokens is None
    assert usage.cache_detail == "UNKNOWN"
    rates = PriceRates(Decimal("1"), Decimal("2"), Decimal("3"), Decimal("4"))
    assert calculate_cost(usage, rates) == Decimal(".000030000000")


def test_partial_cache_prices_only_unknown_remainder_conservatively():
    usage = normalize_usage(
        {
            "prompt_tokens": 10,
            "completion_tokens": 0,
            "prompt_tokens_details": {"cached_tokens": 8},
        },
        writes_are_separate=True,
    )
    rates = PriceRates(Decimal("1"), Decimal(".1"), Decimal("3"), Decimal("4"))
    assert usage.cache_detail == "PARTIAL"
    assert usage.ordinary_input_tokens is None
    assert calculate_cost(usage, rates) == Decimal(".000006800000")


def test_charge_rounds_up_once():
    usage = normalize_usage({"prompt_tokens": 1, "completion_tokens": 0}, writes_are_separate=False)
    rates = PriceRates(Decimal(".000001"), Decimal("0"), Decimal("0"), Decimal("0"))
    assert calculate_cost(usage, rates) == Decimal(".000000000001")


def test_reservation_does_not_assume_cache_hits():
    cap = Capability("deepseek_flash_text", 1048576, 16384, "max_tokens", True)
    assert reservation_cost(cap, RATES) == Decimal(".334233600000")


def test_company_month_at_utc_boundary():
    key, start, end = month_bounds(datetime(2026, 12, 31, 17, tzinfo=UTC))
    assert key == date(2027, 1, 1)
    assert start == datetime(2026, 12, 31, 17, tzinfo=UTC)
    assert end == datetime(2027, 1, 31, 17, tzinfo=UTC)


def test_missing_usage_is_not_zero():
    assert normalize_usage(None, writes_are_separate=False) is None


@pytest.mark.parametrize("writes_are_separate", [False, True])
@pytest.mark.parametrize(
    "optional",
    [
        {"prompt_tokens_details": None},
        {"prompt_tokens_details": {"cached_tokens": None, "cache_write_tokens": None}},
        {"prompt_cache_hit_tokens": None, "prompt_cache_miss_tokens": None},
        {"total_tokens": None},
    ],
)
def test_null_optional_cache_fields_preserve_valid_totals(optional, writes_are_separate):
    usage = normalize_usage(
        {"prompt_tokens": 10, "completion_tokens": 2, **optional},
        writes_are_separate=writes_are_separate,
    )
    assert usage is not None
    assert usage.input_tokens == 10 and usage.output_tokens == 2
    assert usage.cache_read_tokens is None
    assert usage.cache_detail == "UNKNOWN"
    assert calculate_cost(usage, RATES) == Decimal(".0000054")


def test_null_compatible_cache_details_allow_known_native_aliases():
    usage = normalize_usage(
        {
            "prompt_tokens": 10,
            "completion_tokens": 2,
            "prompt_tokens_details": None,
            "prompt_cache_hit_tokens": 8,
            "prompt_cache_miss_tokens": 2,
        },
        writes_are_separate=False,
    )
    assert usage is not None
    assert usage.cache_detail == "COMPLETE"
    assert usage.cache_read_tokens == 8
