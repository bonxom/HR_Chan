import pytest
from pydantic import ValidationError

from app.modules.ai_usage.schemas import AiBudgetUpdate, AiPriceUpdate


@pytest.mark.parametrize("value", ["-1", "NaN", "Infinity", "1000001", "0.0000000000001", 100])
def test_invalid_budget_rejected(value):
    with pytest.raises(ValidationError):
        AiBudgetUpdate(monthly_limit_usd=value, expected_version=1)


def test_zero_budget_and_full_precision_allowed():
    assert AiBudgetUpdate(monthly_limit_usd="0", expected_version=1).monthly_limit_usd == 0
    assert (
        str(
            AiBudgetUpdate(monthly_limit_usd="0.000000000001", expected_version=1).monthly_limit_usd
        )
        == "1E-12"
    )


@pytest.mark.parametrize(
    "patch",
    [
        {"cache_read_rate": "-1"},
        {"input_rate": "NaN"},
        {"output_rate": "0.0000001"},
        {"unexpected": "x"},
        {"expected_version": 0},
    ],
)
def test_invalid_price_rejected(patch):
    payload = dict(
        input_rate=".30",
        cache_read_rate=".006",
        cache_write_rate=".30",
        output_rate="1.20",
        expected_version=1,
    )
    with pytest.raises(ValidationError):
        AiPriceUpdate(**(payload | patch))
