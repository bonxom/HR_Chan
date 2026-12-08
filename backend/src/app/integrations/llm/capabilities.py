"""Resolve operator-verified provider bounds without contacting the provider."""

from app.core.config import Settings
from app.modules.ai_usage.contracts import Capability


def resolve_capability(settings: Settings) -> Capability:
    return Capability(
        settings.llm_budget_profile,
        settings.llm_budget_input_ceiling,
        settings.llm_budget_output_cap,
        settings.llm_budget_output_parameter,
        settings.llm_budget_profile == "deepseek_flash_text",
    )
