import pytest

pytestmark = pytest.mark.database
BASE = "/api/v1/admin/ai-usage"
ORIGIN = {"Origin": "http://localhost:5173"}
ROUTES = [
    ("GET", "/settings"),
    ("GET", "/budget"),
    ("GET", "/summary"),
    ("GET", "/calls"),
    ("PUT", "/budget"),
    ("PUT", "/prices/default"),
    ("PUT", "/prices/override"),
    ("DELETE", "/prices/override"),
    ("POST", "/acknowledge-anomaly"),
]


async def test_unavailable_capability_has_no_falsely_active_output_parameter(
    app_client, admin_account
):
    from app.modules.ai_usage.contracts import Capability

    app_client._transport.app.state.ai_usage_meter.capability = Capability(
        "unverified",
        0,
        0,
        "max_tokens",
        False,
        status_reason="output_limit_unsupported",
    )
    headers = await login(app_client, admin_account.email, "administrator-password-value")
    response = await app_client.get(BASE + "/settings", headers=headers)
    assert response.status_code == 200
    assert response.json()["model_capabilities"]["output_parameter"] is None


async def login(client, email, password):
    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}, headers=ORIGIN
    )
    assert response.status_code == 200, response.text
    return ORIGIN | {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.mark.parametrize("method,path", ROUTES)
async def test_anonymous_usage_api_denied(app_client, method, path):
    response = await app_client.request(method, BASE + path, headers=ORIGIN)
    assert response.status_code == 401


@pytest.mark.parametrize("method,path", ROUTES)
async def test_employee_usage_api_denied(app_client, employee_account, method, path):
    headers = await login(app_client, employee_account.email, "employee-password-value")
    response = await app_client.request(method, BASE + path, headers=headers)
    assert response.status_code == 403


async def test_admin_budget_and_versioned_update(app_client, admin_account):
    headers = await login(app_client, admin_account.email, "administrator-password-value")
    response = await app_client.get(BASE + "/budget", headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["limit_usd"] == "100.000000000000"
    assert response.headers["cache-control"] == "private, no-store"
    assert "provider_url" not in response.text
    response = await app_client.put(
        BASE + "/budget", headers=headers, json={"monthly_limit_usd": "150", "expected_version": 1}
    )
    assert response.status_code == 200, response.text
    assert response.json()["settings"]["version"] == 2
    assert response.json()["budget"]["limit_usd"] == "150.000000000000"


async def test_invalid_filter_is_422(app_client, admin_account):
    headers = await login(app_client, admin_account.email, "administrator-password-value")
    for query in [
        "from=2026-01-01",
        "limit=101",
        "cursor=bad",
        "status=not-a-status",
        "from=2024-01-01T00:00:00Z&to=2026-01-01T00:00:00Z",
    ]:
        response = await app_client.get(BASE + "/calls?" + query, headers=headers)
        assert response.status_code == 422, response.text
