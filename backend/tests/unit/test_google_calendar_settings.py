import pytest
from pydantic import SecretStr, ValidationError

from app.core.config import Settings

MCP = dict(
    google_calendar_mcp_url="https://calendarmcp.googleapis.com/mcp/v1",
    google_oauth_client_id="client-id.apps.googleusercontent.com",
    google_oauth_client_secret="client-secret",
    google_oauth_refresh_token="refresh-token",
)


def test_google_calendar_is_off_by_default() -> None:
    settings = Settings(_env_file=None)
    assert settings.google_calendar_mcp_url is None
    assert settings.google_calendar_configured() is False
    assert settings.google_calendar_timeout_seconds == 10


def test_full_google_calendar_configuration_is_accepted() -> None:
    settings = Settings(_env_file=None, **MCP)
    assert settings.google_calendar_configured() is True
    assert isinstance(settings.google_oauth_client_secret, SecretStr)
    assert isinstance(settings.google_oauth_refresh_token, SecretStr)
    assert "refresh-token" not in repr(settings)


@pytest.mark.parametrize("missing", sorted(MCP))
def test_partial_google_calendar_configuration_is_rejected(missing: str) -> None:
    values = {key: value for key, value in MCP.items() if key != missing}
    with pytest.raises(ValidationError, match="GOOGLE_"):
        Settings(_env_file=None, **values)


def test_oauth_client_alone_is_allowed_for_the_authorize_command() -> None:
    settings = Settings(
        _env_file=None,
        google_oauth_client_id=MCP["google_oauth_client_id"],
        google_oauth_client_secret=MCP["google_oauth_client_secret"],
    )
    assert settings.google_calendar_configured() is False


def test_blank_google_values_mean_unset() -> None:
    settings = Settings(_env_file=None, **{key: "  " for key in MCP})
    assert settings.google_calendar_configured() is False


def test_google_calendar_url_must_be_https() -> None:
    with pytest.raises(ValidationError, match="GOOGLE_CALENDAR_MCP_URL"):
        Settings(_env_file=None, **{**MCP, "google_calendar_mcp_url": "http://example.com/mcp"})
