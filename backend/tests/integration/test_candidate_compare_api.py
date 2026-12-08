# ruff: noqa: F811 - pytest fixtures imported from apply_support
"""POST /api/v1/applications/compare with an injected fake LLM."""

import json
from uuid import uuid4

import pytest
from apply_support import (  # noqa: F401 - fixtures
    apply_cleanup,
    build_world,
    insert_account,
    insert_application,
    insert_candidate,
    insert_criteria_set,
    insert_draft_job,
    insert_submission,
    now_utc,
)
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from test_interview_results import principal

from app.core.security import get_current_principal
from app.integrations.llm.screening import ScreeningProviderError
from app.main import create_app
from app.modules.accounts.rules import AccountType
from app.modules.applications.screening_contracts import ReasonCode

pytestmark = pytest.mark.database
URL = "/api/v1/applications/compare"


def ai_result(set_id, python, sql):
    def row(cid, name, score, mandatory):
        return {
            "criterion_id": cid,
            "name": name,
            "description": name,
            "weight": "50.00",
            "is_mandatory": mandatory,
            "min_score": "60.00" if mandatory else None,
            "score": f"{score:.2f}",
            "contribution": "0.00",
            "explanation": f"Nhận xét {name}",
            "evidence_quote": "có",
            "meets_mandatory": (score >= 60) if mandatory else None,
        }

    return {
        "schema_version": 1,
        "prompt_version": "cv-scorer-v1",
        "model": "m",
        "scored_at": "2026-11-30T03:00:00Z",
        "criteria_set_id": set_id,
        "criteria_version_no": 1,
        "job_threshold": "70.00",
        "recommendation": "CONSIDER",
        "reason_codes": [],
        "criteria": [row(1, "Python", python, True), row(2, "SQL", sql, False)],
    }


def parsed(description):
    return {
        "schema_version": 1,
        "prompt_version": "cv-parser-v1",
        "model": "m",
        "profile": {
            "education": [],
            "skills": ["Python"],
            "experience": [
                {"company": "FPT", "role": "Dev", "period": "2021", "description": description}
            ],
            "certificates": [],
        },
    }


async def add_candidate(
    session,
    job_id,
    set_id,
    *,
    name,
    phone,
    python,
    sql,
    status="PENDING_HR_REVIEW",
    scored=True,
    note="",
    decided_by=None,
):
    candidate = await insert_candidate(
        session, email=f"c-{uuid4().hex[:8]}@example.test", phone=phone, full_name=name
    )
    submission = await insert_submission(session, candidate)
    await session.execute(
        text("UPDATE cv_submissions SET parsed_data=CAST(:p AS jsonb) WHERE id=:i"),
        {"p": json.dumps(parsed(f"{name} xây API. {note}"), ensure_ascii=False), "i": submission},
    )
    application = await insert_application(
        session,
        candidate,
        job_id,
        submission,
        status=status,
        criteria_set_id=set_id,
        ai_status="SCORED" if scored else "PENDING",
        ai_total_score=(python + sql) / 2 if scored else None,
        **(
            dict(
                decided_by=decided_by,
                decided_at=now_utc(),
                reject_reason_code="OTHER",
                reject_reason_text="Không phù hợp",
            )
            if status == "REJECTED"
            else {}
        ),
    )
    if scored:
        await session.execute(
            text(
                "UPDATE applications SET ai_result=CAST(:r AS jsonb),"
                " review_due_at=now() + interval '3 days' WHERE id=:a"
            ),
            {"r": json.dumps(ai_result(set_id, python, sql)), "a": application},
        )
    return application


@pytest.fixture
async def world(apply_cleanup, session_factory):
    base = await build_world(session_factory)
    async with session_factory.begin() as session:
        an = await add_candidate(
            session,
            base.job_id,
            base.criteria_set_id,
            name="Nguyễn Văn An",
            phone="0911111111",
            python=90,
            sql=70,
            note="Từng làm cùng Trần Thị Bình.",
        )
        binh = await add_candidate(
            session,
            base.job_id,
            base.criteria_set_id,
            name="Trần Thị Bình",
            phone="0922222222",
            python=40,
            sql=80,
        )
        cuong = await add_candidate(
            session,
            base.job_id,
            base.criteria_set_id,
            name="Lê Cường",
            phone="0933333333",
            python=70,
            sql=60,
        )
        rejected = await add_candidate(
            session,
            base.job_id,
            base.criteria_set_id,
            name="Phạm Dũng",
            phone="0944444444",
            python=80,
            sql=80,
            status="REJECTED",
            decided_by=base.hr_id,
        )
        unscored = await add_candidate(
            session,
            base.job_id,
            base.criteria_set_id,
            name="Võ Em",
            phone="0944444444",
            python=0,
            sql=0,
            scored=False,
        )
        other_job = await insert_draft_job(session, created_by=base.hr_id, title="Tin khác")
        other_set = await insert_criteria_set(session, job_id=other_job, created_by=base.hr_id)
        elsewhere = await add_candidate(
            session, other_job, other_set, name="Đỗ Giang", phone="0944444444", python=90, sql=90
        )
        interviewer = await insert_account(session, roles=["INTERVIEWER"])
    return dict(
        hr=base.hr_id,
        interviewer=interviewer,
        an=an,
        binh=binh,
        cuong=cuong,
        rejected=rejected,
        unscored=unscored,
        elsewhere=elsewhere,
        job_id=base.job_id,
    )


def reply(*labels, ranks=None):
    ranks = ranks or list(range(1, len(labels) + 1))
    return {
        "summary": "Nhận xét chung.",
        "candidates": [
            {
                "label": label,
                "strengths": [f"Mạnh {label}"],
                "weaknesses": [f"Yếu {label}"],
                "mandatory_assessment": f"Bắt buộc {label}",
            }
            for label in labels
        ],
        "ranking": [
            {"label": label, "rank": rank, "reason": f"Lý do {label}"}
            for label, rank in zip(labels, ranks, strict=True)
        ],
    }


class FakeLlm:
    model = "fake-compare-model"

    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    async def compare_candidates(self, context, *, timeout=None):
        from app.integrations.llm.metering import current_ai_call_context

        assert current_ai_call_context().execution_source == "API"
        assert current_ai_call_context().actor_id is not None
        self.calls.append((context, timeout))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    async def aclose(self):
        pass


async def call(settings, llm, who, body):
    app = create_app(settings, screening_llm=llm)
    app.dependency_overrides[get_current_principal] = lambda: who
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app), base_url="http://t") as client:
            return await client.post(URL, json=body)


def hr(world):
    return principal(world["hr"], "HR")


async def test_hr_compares_three_candidates_sorted_by_suggested_rank(
    world, settings, session_factory
):
    # A = An, B = Bình, C = Cường (thứ tự HR chọn); AI xếp C, A, B.
    llm = FakeLlm(reply("A", "B", "C", ranks=[2, 3, 1]))
    ids = [world["an"], world["binh"], world["cuong"]]
    response = await call(settings, llm, hr(world), {"application_ids": ids})

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert body["job_id"] == world["job_id"] and body["model"] == "fake-compare-model"
    assert [c["full_name"] for c in body["candidates"]] == [
        "Lê Cường",
        "Nguyễn Văn An",
        "Trần Thị Bình",
    ]
    assert [c["rank"] for c in body["candidates"]] == [1, 2, 3]
    an = body["candidates"][1]
    assert an["application_id"] == world["an"] and an["label"] == "A"
    assert an["strengths"] == ["Mạnh A"] and an["rank_reason"] == "Lý do A"
    assert an["mandatory"] == [
        {"name": "Python", "score": "90.00", "min_score": "60.00", "met": True}
    ]
    binh = body["candidates"][2]
    assert binh["mandatory"][0]["met"] is False

    context, timeout = llm.calls[0]
    assert timeout == 10
    assert [c["label"] for c in context["candidates"]] == ["A", "B", "C"]
    dumped = json.dumps(context, ensure_ascii=False)
    for secret in ("Nguyễn Văn An", "Trần Thị Bình", "Lê Cường", "0911111111", "0922222222"):
        assert secret not in dumped

    async with session_factory() as session:
        viewed = await session.scalar(
            text(
                "SELECT count(*) FROM audit_events WHERE action='application.viewed'"
                " AND target_id = ANY(:ids)"
            ),
            {"ids": [str(i) for i in ids]},
        )
    assert viewed == 3


@pytest.mark.parametrize(
    "ids",
    [lambda w: [w["an"]], lambda w: [w["an"]] * 2, lambda w: list(range(1, 7))],
)
async def test_invalid_selection_is_422(world, settings, ids):
    response = await call(
        settings, FakeLlm(reply("A", "B")), hr(world), {"application_ids": ids(world)}
    )
    assert response.status_code == 422


@pytest.mark.parametrize(
    ("other", "status", "code"),
    [
        ("elsewhere", 422, "mixed_jobs"),
        ("rejected", 409, "not_pending_review"),
        ("unscored", 409, "not_scored"),
    ],
)
async def test_group_rules(world, settings, other, status, code):
    llm = FakeLlm(reply("A", "B"))
    response = await call(
        settings, llm, hr(world), {"application_ids": [world["an"], world[other]]}
    )
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert llm.calls == []


async def test_unknown_application_is_404(world, settings):
    response = await call(
        settings, FakeLlm(reply("A", "B")), hr(world), {"application_ids": [world["an"], 999999]}
    )
    assert response.status_code == 404


async def test_only_hr_may_compare(world, settings):
    body = {"application_ids": [world["an"], world["binh"]]}
    interviewer = principal(world["interviewer"], "INTERVIEWER")
    admin = principal(world["interviewer"], account_type=AccountType.ADMIN)
    for who in (interviewer, admin):
        assert (await call(settings, FakeLlm(reply("A", "B")), who, body)).status_code == 403


@pytest.mark.parametrize(
    ("answer", "status", "code"),
    [
        (None, 503, "ai_not_configured"),
        (
            ScreeningProviderError(ReasonCode.PROVIDER_UNAVAILABLE, retryable=True),
            503,
            "ai_unavailable",
        ),
        (ScreeningProviderError(ReasonCode.INVALID_AI_OUTPUT), 502, "ai_invalid_output"),
        (reply("A", "C"), 502, "ai_invalid_output"),
    ],
)
async def test_provider_failures(world, settings, answer, status, code):
    llm = None if answer is None else FakeLlm(answer)
    response = await call(
        settings, llm, hr(world), {"application_ids": [world["an"], world["binh"]]}
    )
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


async def test_comparisons_are_rate_limited(world, settings, monkeypatch):
    from app.modules.auth.rate_limits import LimitRule

    monkeypatch.setattr(
        "app.modules.applications.compare_service.COMPARE_LIMIT",
        LimitRule(max_attempts=1, window_seconds=3600),
    )
    body = {"application_ids": [world["an"], world["binh"]]}
    llm = FakeLlm(reply("A", "B"))
    assert (await call(settings, llm, hr(world), body)).status_code == 200
    response = await call(settings, llm, hr(world), body)
    assert response.status_code == 429
    assert len(llm.calls) == 1
