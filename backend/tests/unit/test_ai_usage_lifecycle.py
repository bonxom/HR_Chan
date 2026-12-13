from ai_usage_unit_support import RecordingMeter

from app.core.config import Settings
from app.integrations.factories import build_screening_llm


async def test_factory_injects_meter_without_network_io():
    meter = RecordingMeter()
    settings = Settings(
        _env_file=None,
        base_url="https://ai.example.test/v1",
        api_key="synthetic-key",
        model="synthetic-model",
    )
    llm = build_screening_llm(settings, meter=meter)
    assert llm._meter is meter
    assert not llm._capability.ready
    assert meter.capability_loader == llm.refresh_capability
    await llm.aclose()


async def test_missing_ai_config_does_not_require_meter_or_database():
    assert build_screening_llm(Settings(_env_file=None), meter=RecordingMeter()) is None
