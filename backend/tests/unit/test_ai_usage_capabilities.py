import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.integrations.llm.capabilities import resolve_capability


def test_unverified_profile_is_not_ready():
    assert not resolve_capability(Settings(_env_file=None)).ready


def test_explicit_deepseek_profile_has_enforced_bounds():
    cap = resolve_capability(Settings(_env_file=None, llm_budget_profile="deepseek_flash_text"))
    assert cap.ready
    assert cap.input_ceiling == 1048576
    assert cap.output_cap == 16384
    assert cap.output_parameter == "max_tokens"


@pytest.mark.parametrize(
    "options",
    [
        {"llm_budget_input_ceiling": 0},
        {"llm_budget_output_cap": -1},
        {"llm_budget_profile": "arbitrary"},
        {
            "llm_budget_profile": "deepseek_flash_text",
            "llm_budget_output_parameter": "max_completion_tokens",
        },
        {"llm_budget_profile": "deepseek_flash_text", "llm_budget_input_ceiling": 2**24},
    ],
)
def test_invalid_capability_settings_rejected(options):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **options)
