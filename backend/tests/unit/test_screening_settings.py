"""Screening configuration stays optional for existing API and LLM callers."""

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings

ENV_NAMES = (
    "BASE_URL",
    "API_KEY",
    "MODEL",
    "SCREENING_INTERVAL_SECONDS",
    "SCREENING_BATCH_SIZE",
    "LLM_TIMEOUT_SECONDS",
)


@pytest.fixture(autouse=True)
def clean_screening_env(monkeypatch):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


def test_existing_settings_have_optional_screening_defaults():
    settings = Settings(_env_file=None, smtp_host=None)
    assert settings.base_url is settings.api_key is settings.model is None
    assert settings.screening_interval_seconds == 15
    assert settings.screening_batch_size == 5
    assert settings.llm_timeout_seconds == 10
    from app.integrations.llm.client import LLMClient

    assert callable(LLMClient.rewrite_query)


def test_exact_environment_names_and_secret_masking(monkeypatch):
    values = dict(
        zip(
            ENV_NAMES,
            (
                "https://provider.example.test/v1/",
                "fake-api-key",
                "screen-model",
                "2",
                "3",
                "4.5",
            ),
            strict=True,
        )
    )
    for name, value in values.items():
        monkeypatch.setenv(name, value)
    settings = Settings(_env_file=None)
    assert settings.base_url == values["BASE_URL"]
    assert settings.model == "screen-model"
    assert isinstance(settings.api_key, SecretStr)
    assert settings.api_key.get_secret_value() == "fake-api-key"
    assert "fake-api-key" not in repr(settings)
    assert "fake-api-key" not in settings.model_dump_json()
    assert settings.screening_interval_seconds == 2
    assert settings.screening_batch_size == 3
    assert settings.llm_timeout_seconds == 4.5


@pytest.mark.parametrize("blank", ["", " \t "])
def test_blank_environment_is_unset(monkeypatch, blank):
    for name in ("BASE_URL", "API_KEY", "MODEL"):
        monkeypatch.setenv(name, blank)
    settings = Settings(_env_file=None)
    assert settings.base_url is settings.api_key is settings.model is None


def test_blank_secretstr_is_unset():
    assert Settings(_env_file=None, api_key=SecretStr("  ")).api_key is None


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("screening_interval_seconds", 0),
        ("screening_interval_seconds", -1),
        ("screening_batch_size", 0),
        ("screening_batch_size", -1),
        ("llm_timeout_seconds", 0),
        ("llm_timeout_seconds", -1),
        ("llm_timeout_seconds", 1800.01),
        ("llm_timeout_seconds", float("nan")),
        ("llm_timeout_seconds", float("inf")),
    ],
)
def test_invalid_worker_limits_are_rejected(field, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **{field: value})


def test_llm_timeout_accepts_up_to_30_minutes(monkeypatch):
    monkeypatch.setenv("LLM_TIMEOUT_SECONDS", "1800")
    settings = Settings(_env_file=None)
    assert settings.llm_timeout_seconds == 1800.0


@pytest.mark.parametrize("missing", ["base_url", "api_key", "model"])
def test_incomplete_configuration_returns_none(missing):
    from app.integrations.factories import build_screening_llm

    values = {"base_url": "https://provider.example.test/v1", "api_key": "fake", "model": "m"}
    values[missing] = None
    assert build_screening_llm(Settings(_env_file=None, **values)) is None


@pytest.mark.parametrize(
    "url",
    [
        "relative/v1",
        "//provider.example.test/v1",
        "ftp://provider.example.test",
        "https://user:secret@provider.example.test/v1",
        "https://@provider.example.test/v1",
        "https://provider.example.test/v1?token=secret",
        "https://provider.example.test/v1#secret",
        "https://provider.example.test/v1?",
        "https://provider.example.test/v1#",
        "https://",
        "https://provider.example.test:bad",
        "https://provider.example.test/\npath",
    ],
)
def test_invalid_url_disables_adapter_without_breaking_settings(url):
    from app.integrations.factories import build_screening_llm

    settings = Settings(_env_file=None, base_url=url, api_key="fake", model="m")
    assert build_screening_llm(settings) is None


async def test_factory_builds_closeable_adapter_without_network(monkeypatch):
    from app.integrations.factories import build_screening_llm
    from app.integrations.llm.openai_compatible import OpenAICompatibleScreeningLLM

    async def forbidden(*args, **kwargs):
        pytest.fail("Construction must not contact the provider")

    monkeypatch.setattr(httpx.AsyncClient, "send", forbidden)
    adapter = build_screening_llm(
        Settings(
            _env_file=None,
            base_url="http://localhost:1234/api/v1/",
            api_key="fake",
            model="m",
        )
    )
    assert isinstance(adapter, OpenAICompatibleScreeningLLM)
    assert adapter.model == "m"
    await adapter.aclose()


async def test_embedding_client_shares_chat_provider_by_default():
    from app.integrations.factories import build_embedding_client

    settings = Settings(
        _env_file=None,
        base_url="https://chat.example.test/v1",
        api_key="chat-key",
        model="m",
        embedding_model="e",
    )
    embedder = build_embedding_client(settings)
    try:
        assert embedder._url == "https://chat.example.test/v1/embeddings"
        assert embedder._client.headers["Authorization"] == "Bearer chat-key"
    finally:
        await embedder.aclose()


async def test_embedding_client_can_use_its_own_provider(monkeypatch):
    from app.integrations.factories import build_embedding_client

    monkeypatch.setenv("EMBEDDING_BASE_URL", "https://embed.example.test/v1")
    monkeypatch.setenv("EMBEDDING_API_KEY", "embed-key")
    settings = Settings(
        _env_file=None,
        base_url="https://chat.example.test/v1",
        api_key="chat-key",
        model="m",
        embedding_model="e",
    )
    assert "embed-key" not in repr(settings)
    embedder = build_embedding_client(settings)
    try:
        assert embedder._url == "https://embed.example.test/v1/embeddings"
        assert embedder._client.headers["Authorization"] == "Bearer embed-key"
    finally:
        await embedder.aclose()


def test_embedding_only_provider_needs_no_chat_configuration():
    from app.integrations.factories import build_embedding_client

    settings = Settings(
        _env_file=None,
        embedding_base_url="https://embed.example.test/v1",
        embedding_api_key="embed-key",
        embedding_model="e",
    )
    assert build_embedding_client(settings) is not None
    blank = Settings(_env_file=None, embedding_base_url=" ", embedding_model="e")
    assert blank.embedding_base_url is None
    assert build_embedding_client(blank) is None
