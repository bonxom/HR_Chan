"""POST /api/v1/jobs/draft with an injected fake LLM; never contacts a provider."""

from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.integrations.llm.screening import ScreeningProviderError
from app.main import create_app
from app.modules.applications.screening_contracts import ReasonCode

pytestmark = pytest.mark.database

ORIGIN = {"Origin": "http://localhost:5173"}
URL = "/api/v1/jobs/draft"
PASSWORD = "employee-password-value"
ADMIN_PASSWORD = "administrator-password-value"

DRAFT = {
    "description": "Phát triển API",
    "requirements": "- Python",
    "benefits": "- Bảo hiểm",
    "criteria": [
        {"name": "Python", "description": "3 năm", "is_mandatory": True, "weight": 50},
        {"name": "SQL", "description": "PostgreSQL", "weight": 30, "min_score": 40},
        {"name": "Giao tiếp", "description": "Làm việc nhóm", "weight": 30},
    ],
}


class FakeLlm:
    model = "fake-draft-model"

    def __init__(self, reply=DRAFT):
        self.reply = reply
        self.calls: list[tuple[dict, float | None]] = []

    async def draft_job(self, brief, *, timeout=None):
        from app.integrations.llm.metering import current_ai_call_context

        assert current_ai_call_context().execution_source == "API"
        assert current_ai_call_context().actor_id is not None
        self.calls.append((brief, timeout))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    async def aclose(self):
        pass


@pytest.fixture
async def departments(clean_database, session_factory) -> dict[str, int]:
    async with session_factory() as session:
        await session.execute(
            text(
                "INSERT INTO departments (name, is_active) VALUES"
                " ('Phòng Kỹ thuật', true), ('Phòng Cũ', false) ON CONFLICT (name) DO NOTHING"
            )
        )
        rows = (await session.execute(text("SELECT name, id FROM departments"))).all()
        await session.commit()
    return {name: identifier for name, identifier in rows}


@pytest.fixture
def fake_llm() -> FakeLlm:
    return FakeLlm()


@pytest.fixture
async def make_client(settings, email_outbox, clean_database):
    clients = []

    async def make(llm) -> AsyncClient:
        app = create_app(settings, email_client=email_outbox, screening_llm=llm)
        context = app.router.lifespan_context(app)
        await context.__aenter__()
        http = AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver")
        clients.append((context, http))
        return http

    yield make
    for context, http in clients:
        await http.aclose()
        await context.__aexit__(None, None, None)


@pytest.fixture
async def client(make_client, fake_llm) -> AsyncIterator[AsyncClient]:
    return await make_client(fake_llm)


async def login(client: AsyncClient, email: str, password: str = PASSWORD) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/login", json={"email": email, "password": password}, headers=ORIGIN
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
async def hr_account(active_account_factory):
    return await active_account_factory("hr.draft@sis.hust.edu.vn", ["HR"])


def brief(department_id: int, **overrides) -> dict:
    payload = {
        "title": "Kỹ sư Backend",
        "level": "Senior",
        "key_skills": "Python, FastAPI",
        "department_id": department_id,
        "work_mode": "Hybrid",
        "notes": "Ưu tiên kinh nghiệm fintech",
    }
    payload.update(overrides)
    return payload


async def test_hr_receives_a_normalized_draft(client, fake_llm, hr_account, departments):
    headers = await login(client, hr_account.email)
    response = await client.post(URL, json=brief(departments["Phòng Kỹ thuật"]), headers=headers)

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["model"] == "fake-draft-model"
    assert body["description"] == "Phát triển API"
    rows = body["criteria"]
    assert sum(float(row["weight"]) for row in rows) == 100
    assert rows[0]["is_mandatory"] and float(rows[0]["min_score"]) == 50
    assert rows[1]["min_score"] is None
    ((sent, timeout),) = fake_llm.calls
    assert sent["department"] == "Phòng Kỹ thuật"
    assert "department_id" not in sent
    assert sent["title"] == "Kỹ sư Backend"
    assert timeout == 10  # min(LLM_TIMEOUT_SECONDS default 10, 60)


async def test_draft_is_hr_only(client, departments, admin_account):
    payload = brief(departments["Phòng Kỹ thuật"])
    assert (await client.post(URL, json=payload)).status_code == 401
    admin = await login(client, admin_account.email, ADMIN_PASSWORD)
    assert (await client.post(URL, json=payload, headers=admin)).status_code == 403


@pytest.mark.parametrize("department", ["Phòng Cũ", None])
async def test_unknown_or_inactive_department_is_a_field_error(
    client, fake_llm, hr_account, departments, department
):
    headers = await login(client, hr_account.email)
    department_id = departments[department] if department else 999_999
    response = await client.post(URL, json=brief(department_id), headers=headers)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"][-1] == "department_id"
    assert fake_llm.calls == []


async def test_invalid_brief_is_rejected(client, hr_account, departments):
    headers = await login(client, hr_account.email)
    payload = brief(departments["Phòng Kỹ thuật"], title="", extra="x")
    assert (await client.post(URL, json=payload, headers=headers)).status_code == 422


async def test_missing_llm_configuration_answers_503(make_client, hr_account, departments):
    client = await make_client(None)
    headers = await login(client, hr_account.email)
    response = await client.post(URL, json=brief(departments["Phòng Kỹ thuật"]), headers=headers)
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ai_not_configured"


@pytest.mark.parametrize(
    ("reply", "status", "code"),
    [
        (
            ScreeningProviderError(ReasonCode.PROVIDER_UNAVAILABLE, retryable=True),
            503,
            "ai_unavailable",
        ),
        (ScreeningProviderError(ReasonCode.PROVIDER_REJECTED), 503, "ai_unavailable"),
        (ScreeningProviderError(ReasonCode.INVALID_AI_OUTPUT), 502, "ai_invalid_output"),
        ({"criteria": []}, 502, "ai_invalid_output"),
    ],
)
async def test_provider_failures_are_mapped(
    make_client, hr_account, departments, reply, status, code
):
    client = await make_client(FakeLlm(reply))
    headers = await login(client, hr_account.email)
    response = await client.post(URL, json=brief(departments["Phòng Kỹ thuật"]), headers=headers)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


async def test_drafts_are_rate_limited_per_hr(
    client, fake_llm, hr_account, departments, monkeypatch
):
    from app.modules.auth.rate_limits import LimitRule

    monkeypatch.setattr(
        "app.modules.recruitment.draft_service.DRAFT_LIMIT",
        LimitRule(max_attempts=1, window_seconds=3600),
    )
    headers = await login(client, hr_account.email)
    payload = brief(departments["Phòng Kỹ thuật"])
    assert (await client.post(URL, json=payload, headers=headers)).status_code == 200
    response = await client.post(URL, json=payload, headers=headers)
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "rate_limited"
    assert len(fake_llm.calls) == 1
