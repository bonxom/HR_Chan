"""Agent tìm kiếm ngữ nghĩa trong Talent Pool: index consented CVs, search, explain."""

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import pytest
from application_flow_support import insert_open_job
from apply_support import apply_cleanup, build_world, insert_application, insert_candidate
from apply_support import insert_submission as _insert_submission
from httpx import ASGITransport, AsyncClient
from job_match_support import FakeEmbedder
from sqlalchemy import text
from test_talent_pool_api import insert_consent, login

from app.integrations.llm.metering import current_ai_call_context
from app.integrations.llm.screening import ScreeningProviderError
from app.main import create_app
from app.modules.applications.screening_contracts import ReasonCode
from app.modules.talent_pool import search_service
from app.modules.talent_pool.indexing import index_talent_cvs

__all__ = ["apply_cleanup"]
pytestmark = pytest.mark.database

URL = "/api/v1/talent-pool/search"
QUERY = "Cần lập trình viên backend Python, ai biết liên hệ hr.lead@example.test"


@dataclass
class FakeTalentLlm:
    rewrite_error: Exception | None = None
    explain_error: Exception | None = None
    contexts: list[dict] = field(default_factory=list)
    explained: list[dict] = field(default_factory=list)
    call_contexts: list = field(default_factory=list)

    async def rewrite_talent_query(self, context, *, timeout=None):
        self.contexts.append(context)
        self.call_contexts.append(current_ai_call_context())
        if self.rewrite_error is not None:
            raise self.rewrite_error
        return {
            "skills": ["Python", "PostgreSQL"],
            "roles": ["Backend Developer"],
            "experience_years": 2,
            "search_text": "Ứng viên backend Python, PostgreSQL",
        }

    async def explain_talent_matches(self, context, *, timeout=None):
        self.explained.append(context)
        if self.explain_error is not None:
            raise self.explain_error
        return {
            "matches": [
                {
                    "ref": item["ref"],
                    "matched_skills": item["profile"]["skills"][:2],
                    "reasons": ["Có kinh nghiệm backend phù hợp"],
                    "gaps": ["Chưa thấy Docker"],
                }
                for item in context["candidates"]
            ]
        }

    async def aclose(self) -> None:
        pass


def profile(skills, role, description="Phát triển hệ thống"):
    return json.dumps(
        {
            "schema_version": 1,
            "prompt_version": "cv-parser-v1",
            "model": "fake",
            "profile": {
                "education": [],
                "skills": skills,
                "experience": [
                    {
                        "company": "Công ty ABC",
                        "role": role,
                        "period": "2021-2024",
                        "description": description,
                    }
                ],
                "certificates": [],
            },
        },
        ensure_ascii=False,
    )


@dataclass
class Pool:
    backend: int
    medium: int
    accountant: int
    expired: int
    revoked: int
    anonymized: int
    unparsed: int
    open_job_id: int
    draft_job_id: int


async def add_candidate(
    session,
    world,
    *,
    name,
    parsed,
    expires_in=timedelta(days=300),
    revoked=False,
    anonymized=False,
    applied=False,
):
    now = datetime.now(UTC)
    candidate_id = await insert_candidate(session, full_name=name)
    submission_id = await _insert_submission(
        session,
        candidate_id,
        parse_status="PARSED" if parsed else "PENDING",
        parsed_data=parsed,
    )
    application_id = None
    if applied:
        application_id = await insert_application(
            session, candidate_id, world.job_id, submission_id
        )
    await insert_consent(
        session,
        candidate_id=candidate_id,
        application_id=application_id,
        source="SUBMISSION_FORM" if applied else "NO_MATCH_SCREEN",
        consented_at=now - timedelta(days=400),
        expires_at=now + expires_in,
        revoked_at=now - timedelta(days=1) if revoked else None,
    )
    if anonymized:
        await session.execute(
            text("UPDATE candidates SET anonymized_at = now() WHERE id = :id"),
            {"id": candidate_id},
        )
    return candidate_id


@pytest.fixture
async def pool(employee_account, apply_cleanup, session_factory) -> Pool:
    world = await build_world(session_factory)
    backend_profile = profile(
        ["Python", "PostgreSQL"],
        "Backend Developer",
        "Liên hệ Trần Thị Backend qua backend.tran@example.test",
    )
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE job_postings SET title = 'Kỹ sư Python cũ' WHERE id = :id"),
            {"id": world.job_id},
        )
        ids = dict(
            backend=await add_candidate(
                session, world, name="Trần Thị Backend", parsed=backend_profile, applied=True
            ),
            medium=await add_candidate(
                session,
                world,
                name="Lê Văn Trung",
                parsed=profile(["Python", "Excel", "SEO"], "Backend intern"),
            ),
            accountant=await add_candidate(
                session, world, name="Phạm Kế Toán", parsed=profile(["Kế toán", "Thuế"], "Kế toán")
            ),
            expired=await add_candidate(
                session,
                world,
                name="Hết Hạn",
                parsed=backend_profile,
                expires_in=timedelta(days=-1),
            ),
            revoked=await add_candidate(
                session, world, name="Rút Lại", parsed=backend_profile, revoked=True
            ),
            anonymized=await add_candidate(
                session, world, name="Ẩn Danh", parsed=backend_profile, anonymized=True
            ),
            unparsed=await add_candidate(session, world, name="Chưa Đọc", parsed=None),
        )
    job = await insert_open_job(session_factory, title="Backend Developer", department="Phòng IT")
    return Pool(**ids, open_job_id=job.id, draft_job_id=world.job_id)


@pytest.fixture
async def make_api(settings):
    clients = []

    async def build(llm=None, embedder=None):
        app = create_app(settings, screening_llm=llm, embedding_client=embedder)
        lifespan = app.router.lifespan_context(app)
        await lifespan.__aenter__()
        client = AsyncClient(transport=ASGITransport(app), base_url="http://test")
        clients.append((client, lifespan))
        return client

    yield build
    for client, lifespan in clients:
        await client.aclose()
        await lifespan.__aexit__(None, None, None)


async def search(client, headers, body):
    return await client.post(URL, json=body, headers=headers)


async def test_indexes_only_parsed_cvs_with_active_consent(pool, session_factory):
    embedder = FakeEmbedder()
    assert await index_talent_cvs(session_factory, embedder) == 3
    assert {operation for _, operation in embedder.calls} == {"cv_embedding"}
    sent = "\n".join(body for body, _ in embedder.calls)
    assert "Trần Thị Backend" not in sent and "backend.tran@example.test" not in sent
    assert "Kỹ năng: Python, PostgreSQL" in sent
    # Đã có vector thì không tạo lại.
    assert await index_talent_cvs(session_factory, embedder) == 0
    async with session_factory() as session:
        embedded = set(
            await session.scalars(
                text("SELECT candidate_id FROM cv_submissions WHERE embedding IS NOT NULL")
            )
        )
    assert embedded == {pool.backend, pool.medium, pool.accountant}


async def test_embedding_failure_is_skipped_and_retried(pool, session_factory):
    failing = FakeEmbedder(error=ScreeningProviderError(ReasonCode.PROVIDER_UNAVAILABLE))
    assert await index_talent_cvs(session_factory, failing) == 0
    assert await index_talent_cvs(session_factory, FakeEmbedder()) == 3


async def test_hr_finds_consented_candidates_by_meaning_with_reasons(
    pool, make_api, employee_account, session_factory
):
    embedder, llm = FakeEmbedder(), FakeTalentLlm()
    await index_talent_cvs(session_factory, embedder)
    client = await make_api(llm, embedder)
    headers = await login(client, employee_account)

    response = await search(client, headers, {"query": QUERY})

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert body["indexed"] is True
    assert body["criteria"] == {
        "roles": ["Backend Developer"],
        "skills": ["Python", "PostgreSQL"],
        "experience_years": "2",
    }
    items = body["items"]
    assert [item["candidate_id"] for item in items] == [pool.backend, pool.medium]
    assert [item["fit_level"] for item in items] == ["HIGH", "MEDIUM"]
    first = items[0]
    assert first["full_name"] == "Trần Thị Backend"
    assert first["last_job_title"] == "Kỹ sư Python cũ" and first["last_applied_at"]
    assert first["cv_mime_type"] == "application/pdf"
    assert first["matched_skills"] == ["Python", "PostgreSQL"]
    assert first["reasons"] == ["Có kinh nghiệm backend phù hợp"]
    assert first["gaps"] == ["Chưa thấy Docker"]
    assert items[1]["last_job_title"] is None
    assert "similarity" not in json.dumps(body) and "score" not in json.dumps(body)

    (context,) = llm.contexts
    assert context["job"] is None and "hr.lead@example.test" not in context["request"]
    assert embedder.calls[-1][1] == "query_embedding"
    (explained,) = llm.explained
    leaked = json.dumps(explained, ensure_ascii=False)
    for secret in ("Trần Thị Backend", "backend.tran@example.test", "Lê Văn Trung"):
        assert secret not in leaked
    assert [item["ref"] for item in explained["candidates"]] == ["A", "B"]
    (call_context,) = llm.call_contexts
    assert call_context.execution_source == "API"
    assert call_context.actor_id == employee_account.id

    async with session_factory() as session:
        metadata = await session.scalar(
            text(
                "SELECT metadata FROM audit_events WHERE action = 'talent_pool.searched'"
                " ORDER BY timestamp DESC LIMIT 1"
            )
        )
    assert metadata == {"result_count": 2}


async def test_open_posting_can_be_the_search_input(
    pool, make_api, employee_account, session_factory
):
    embedder, llm = FakeEmbedder(), FakeTalentLlm()
    await index_talent_cvs(session_factory, embedder)
    client = await make_api(llm, embedder)
    headers = await login(client, employee_account)

    response = await search(client, headers, {"job_id": pool.open_job_id})

    assert response.status_code == 200, response.text
    (context,) = llm.contexts
    assert context["request"] is None
    assert "Vị trí: Backend Developer" in context["job"]
    assert "Phòng ban: Phòng IT" in context["job"]
    assert [item["candidate_id"] for item in response.json()["items"]][0] == pool.backend

    draft = await search(client, headers, {"job_id": pool.draft_job_id})
    assert draft.status_code == 404
    assert draft.json()["error"]["code"] == "job_not_found"


async def test_nothing_indexed_yet_is_reported(pool, make_api, employee_account):
    client = await make_api(FakeTalentLlm(), FakeEmbedder())
    headers = await login(client, employee_account)
    response = await search(client, headers, {"query": "Python"})
    assert response.status_code == 200, response.text
    assert response.json()["indexed"] is False and response.json()["items"] == []


async def test_explanation_failure_still_returns_ranked_candidates(
    pool, make_api, employee_account, session_factory
):
    embedder = FakeEmbedder()
    await index_talent_cvs(session_factory, embedder)
    llm = FakeTalentLlm(explain_error=ScreeningProviderError(ReasonCode.PROVIDER_UNAVAILABLE))
    client = await make_api(llm, embedder)
    headers = await login(client, employee_account)
    response = await search(client, headers, {"query": "Python"})
    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["candidate_id"] for item in items] == [pool.backend, pool.medium]
    assert all(item["reasons"] == [] and item["matched_skills"] == [] for item in items)


@pytest.mark.parametrize(
    ("reason", "status", "code"),
    [
        (ReasonCode.PROVIDER_UNAVAILABLE, 503, "ai_unavailable"),
        (ReasonCode.INVALID_AI_OUTPUT, 502, "ai_invalid_output"),
    ],
)
async def test_rewrite_failures_are_reported(
    pool, make_api, employee_account, reason, status, code
):
    llm = FakeTalentLlm(rewrite_error=ScreeningProviderError(reason))
    client = await make_api(llm, FakeEmbedder())
    headers = await login(client, employee_account)
    response = await search(client, headers, {"query": "Python"})
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


async def test_embedding_failure_during_search_is_unavailable(pool, make_api, employee_account):
    embedder = FakeEmbedder(error=ScreeningProviderError(ReasonCode.PROVIDER_UNAVAILABLE))
    client = await make_api(FakeTalentLlm(), embedder)
    headers = await login(client, employee_account)
    response = await search(client, headers, {"query": "Python"})
    assert response.status_code == 503 and response.json()["error"]["code"] == "ai_unavailable"


async def test_requires_configuration_input_and_hr(pool, make_api, employee_account):
    client = await make_api(None, FakeEmbedder())
    headers = await login(client, employee_account)
    response = await search(client, headers, {"query": "Python"})
    assert response.status_code == 503 and response.json()["error"]["code"] == "ai_not_configured"

    client = await make_api(FakeTalentLlm(), FakeEmbedder())
    headers = await login(client, employee_account)
    for body in ({}, {"query": "Python", "job_id": pool.open_job_id}, {"query": " "}):
        assert (await search(client, headers, body)).status_code == 422
    assert (await client.post(URL, json={"query": "Python"})).status_code == 401


async def test_searches_are_rate_limited_per_account(pool, make_api, employee_account, monkeypatch):
    monkeypatch.setattr(
        search_service,
        "SEARCH_LIMIT",
        search_service.LimitRule(max_attempts=1, window_seconds=3600),
    )
    client = await make_api(FakeTalentLlm(), FakeEmbedder())
    headers = await login(client, employee_account)
    assert (await search(client, headers, {"query": "Python"})).status_code == 200
    blocked = await search(client, headers, {"query": "Python"})
    assert blocked.status_code == 429 and blocked.headers["retry-after"]
