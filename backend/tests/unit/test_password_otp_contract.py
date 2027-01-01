import pytest
from httpx import ASGITransport, AsyncClient

from app.core.config import Settings
from app.db.session import get_session
from app.main import create_app


def test_password_otp_endpoint_is_available():
    schema = create_app(Settings(_env_file=None)).openapi()
    assert "/api/v1/auth/password/complete-otp" in schema["paths"]


@pytest.mark.parametrize("path", ["/auth/password/complete-otp", "/applications"])
async def test_validation_never_echoes_otp_or_password(path):
    app = create_app(Settings(_env_file=None))
    app.state.settings = Settings(_env_file=None)
    app.state.cv_storage = object()
    app.dependency_overrides[get_session] = lambda: None
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1" + path,
            json={
                "email": "invalid",
                "code": "987654-too-long",
                "otp_code": "987654-too-long",
                "new_password": "secret",
            },
        )
    assert response.status_code == 422
    assert "987654" not in response.text and "secret" not in response.text
