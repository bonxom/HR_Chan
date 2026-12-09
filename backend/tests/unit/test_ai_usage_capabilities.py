from unittest.mock import AsyncMock

from app.core.config import Settings
from app.integrations.llm.capabilities import CapabilityDiscovery


def test_legacy_capability_environment_cannot_enable_or_override_discovery(monkeypatch):
    monkeypatch.setenv("LLM_BUDGET_PROFILE", "deepseek_flash_text")
    monkeypatch.setenv("LLM_BUDGET_INPUT_CEILING", "1")
    settings = Settings(_env_file=None)
    assert not any(name.startswith("llm_budget_") for name in type(settings).model_fields)


async def test_unlisted_proxy_model_has_no_guessed_bounds():
    cap = await CapabilityDiscovery(
        "https://proxy.example/v1", "deepseek-flash", AsyncMock(return_value={"data": []})
    ).get()
    assert not cap.ready and cap.context_window is None
