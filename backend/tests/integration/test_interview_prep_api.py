# ruff: noqa: F811 - pytest fixtures imported from test_interview_results
"""Interview question agent: generate, regenerate, notes and access rules."""

import json

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from test_interview_results import (  # noqa: F401 - fixtures
    Store,
    apply_cleanup,
    principal,
    scalar,
    world,
)

from app.core.security import get_current_principal
from app.integrations.llm.screening import ScreeningProviderError
from app.main import create_app
from app.modules.accounts.rules import AccountType
from app.modules.applications.screening_contracts import ReasonCode

pytestmark = pytest.mark.database

QUESTIONS = {
    "project_experience": [{"question": "Bạn làm gì ở FPT?", "look_for": "Vai trò cụ thể"}],
    "skill_gaps": [
        {
            "question": "Bạn dùng Docker ra sao?",
            "look_for": "Kinh nghiệm",
            "related_criterion": "SQL",
        }
    ],
    "scenarios": [{"question": "API chậm thì sao?", "look_for": "Cách điều tra"}],
}


class FakeLlm:
    model = "fake-prep-model"

    def __init__(self, reply=QUESTIONS):
        self.reply = reply
        self.calls: list[tuple[dict, float | None]] = []

    async def interview_questions(self, context, *, timeout=None):
        from app.integrations.llm.metering import current_ai_call_context

        assert current_ai_call_context().execution_source == "API"
        assert current_ai_call_context().actor_id is not None
        self.calls.append((context, timeout))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

    async def aclose(self):
        pass


class Api:
    def __init__(self, settings, llm):
        self.settings = settings
        self.llm = llm

    async def __call__(self, who, method, path, **kwargs):
        app = create_app(self.settings, storage=Store(), screening_llm=self.llm)
        app.dependency_overrides[get_current_principal] = lambda: who
        async with app.router.lifespan_context(app):
            async with AsyncClient(transport=ASGITransport(app), base_url="http://t") as client:
                return await client.request(method, "/api/v1/interviews" + path, **kwargs)


@pytest.fixture
def fake_llm():
    return FakeLlm()


@pytest.fixture
def api(settings, fake_llm):
    return Api(settings, fake_llm)


@pytest.fixture
async def prepared(world, session_factory):
    """The world's CV has a parsed profile and its application an AI result."""
    base = world["base"]
    profile = {
        "schema_version": 1,
        "prompt_version": "cv-parser-v1",
        "model": "m",
        "profile": {
            "education": [],
            "skills": ["Python"],
            "experience": [
                {
                    "company": "FPT Software",
                    "role": "Backend Developer",
                    "period": "2020 - 2023",
                    "description": "Nguyễn Văn Ứng Viên xây API; liên hệ 0912345678",
                }
            ],
            "certificates": [],
        },
    }
    python_id, sql_id = world["criteria"]

    def row(cid, name, score, quote):
        return {
            "criterion_id": cid,
            "name": name,
            "description": name,
            "weight": "50.00",
            "is_mandatory": False,
            "min_score": None,
            "score": f"{score:.2f}",
            "contribution": "0.00",
            "explanation": f"Nhận xét {name}",
            "evidence_quote": quote,
            "meets_mandatory": None,
        }

    result = {
        "schema_version": 1,
        "prompt_version": "cv-scorer-v1",
        "model": "m",
        "scored_at": "2026-11-30T03:00:00Z",
        "criteria_set_id": base.criteria_set_id,
        "criteria_version_no": 1,
        "job_threshold": "70.00",
        "recommendation": "CONSIDER",
        "reason_codes": [],
        "criteria": [row(python_id, "Python", 90, "Python"), row(sql_id, "SQL", 30, None)],
    }
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE cv_submissions SET parsed_data=CAST(:p AS jsonb) WHERE id=:i"),
            {"p": json.dumps(profile, ensure_ascii=False), "i": base.submission_id},
        )
        await session.execute(
            text("UPDATE applications SET ai_result=CAST(:r AS jsonb) WHERE id=:a"),
            {"r": json.dumps(result), "a": world["application"]},
        )
    return world


def interviewer(world):
    return principal(world["interviewer"], "INTERVIEWER")


def hr(world):
    return principal(world["base"].hr_id, "HR")


async def test_interviewer_generates_saves_notes_and_regenerate_keeps_notes(
    prepared, api, fake_llm, session_factory
):
    world = prepared
    path = f"/{world['interview']}/prep"

    empty = await api(interviewer(world), "GET", path)
    assert empty.status_code == 200, empty.text
    assert empty.headers["cache-control"] == "private, no-store"
    assert empty.json() | {"interview_id": 0} == {
        "interview_id": 0,
        "questions": None,
        "notes": None,
        "model": None,
        "generated_at": None,
        "version": 0,
        "can_edit": True,
    }

    first = await api(interviewer(world), "POST", path + "/generate")
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["model"] == "fake-prep-model" and body["version"] == 1
    assert body["questions"]["skill_gaps"][0]["related_criterion"] == "SQL"

    saved = await api(
        interviewer(world), "PUT", path + "/notes", json={"notes": "Hỏi SQL", "version": 1}
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["notes"] == "Hỏi SQL" and saved.json()["version"] == 2

    fake_llm.reply = {**QUESTIONS, "scenarios": [{"question": "Mới?", "look_for": "Mới"}]}
    again = await api(interviewer(world), "POST", path + "/generate")
    assert again.status_code == 200, again.text
    assert again.json()["notes"] == "Hỏi SQL"
    assert again.json()["questions"]["scenarios"][0]["question"] == "Mới?"
    assert again.json()["version"] == 3

    context, timeout = fake_llm.calls[0]
    assert timeout == 10
    dumped = json.dumps(context, ensure_ascii=False)
    candidate_email = world["base"].candidate_email
    for secret in ("Nguyễn Văn Ứng Viên", "0912345678", candidate_email):
        assert secret not in dumped
    assert "FPT Software" in dumped
    assert [row["name"] for row in context["focus_criteria"]] == ["SQL"]
    assert context["strong_criteria"] == ["Python"]
    assert context["cv_profile_available"] is True


async def test_hr_can_read_but_not_edit(prepared, api):
    world = prepared
    path = f"/{world['interview']}/prep"
    await api(interviewer(world), "POST", path + "/generate")

    read = await api(hr(world), "GET", path)
    assert read.status_code == 200 and read.json()["can_edit"] is False
    assert read.json()["questions"] is not None
    assert (await api(hr(world), "POST", path + "/generate")).status_code == 403
    notes = await api(hr(world), "PUT", path + "/notes", json={"notes": "x", "version": 1})
    assert notes.status_code == 403


async def test_other_interviewer_and_admin_are_forbidden(prepared, api):
    world = prepared
    path = f"/{world['interview']}/prep"
    other = principal(world["other"], "INTERVIEWER")
    admin = principal(world["other"], account_type=AccountType.ADMIN)
    for who in (other, admin):
        assert (await api(who, "GET", path)).status_code == 403
        assert (await api(who, "POST", path + "/generate")).status_code == 403


async def test_unknown_interview_is_404(prepared, api):
    response = await api(interviewer(prepared), "GET", "/999999/prep")
    assert response.status_code == 404


async def test_stale_notes_version_conflicts(prepared, api):
    world = prepared
    path = f"/{world['interview']}/prep/notes"
    first = await api(interviewer(world), "PUT", path, json={"notes": "A", "version": 0})
    assert first.status_code == 200 and first.json()["version"] == 1
    for stale in (0, 5):
        response = await api(interviewer(world), "PUT", path, json={"notes": "B", "version": stale})
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "version_conflict"


@pytest.mark.parametrize("closing", ["result", "cancelled"])
async def test_closed_interview_cannot_regenerate(prepared, api, session_factory, closing):
    world = prepared
    async with session_factory.begin() as session:
        if closing == "result":
            await session.execute(
                text(
                    "INSERT INTO interview_results(interview_id,no_show,entered_by)"
                    " VALUES(:i,true,:u)"
                ),
                {"i": world["interview"], "u": world["interviewer"]},
            )
        else:
            await session.execute(
                text("UPDATE interviews SET status='CANCELLED' WHERE id=:i"),
                {"i": world["interview"]},
            )
    response = await api(interviewer(world), "POST", f"/{world['interview']}/prep/generate")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "interview_closed"


async def test_missing_llm_answers_503(prepared, settings):
    response = await Api(settings, None)(
        interviewer(prepared), "POST", f"/{prepared['interview']}/prep/generate"
    )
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
        (ScreeningProviderError(ReasonCode.INVALID_AI_OUTPUT), 502, "ai_invalid_output"),
        ({"project_experience": []}, 502, "ai_invalid_output"),
    ],
)
async def test_provider_failures_are_mapped(
    prepared, settings, session_factory, reply, status, code
):
    response = await Api(settings, FakeLlm(reply))(
        interviewer(prepared), "POST", f"/{prepared['interview']}/prep/generate"
    )
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    stored = await scalar(
        session_factory,
        "SELECT count(*) FROM interview_preps WHERE interview_id=:i",
        i=prepared["interview"],
    )
    assert stored == 0


async def test_generation_is_rate_limited(prepared, api, fake_llm, monkeypatch):
    from app.modules.auth.rate_limits import LimitRule

    monkeypatch.setattr(
        "app.modules.interviews.prep_service.PREP_LIMIT",
        LimitRule(max_attempts=1, window_seconds=3600),
    )
    path = f"/{prepared['interview']}/prep/generate"
    assert (await api(interviewer(prepared), "POST", path)).status_code == 200
    response = await api(interviewer(prepared), "POST", path)
    assert response.status_code == 429
    assert len(fake_llm.calls) == 1
