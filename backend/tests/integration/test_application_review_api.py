"""Protected HR reads, saved screening contracts, and snapshot consistency (AC8)."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from application_flow_support import insert_open_job
from apply_support import (
    apply_cleanup,
    insert_application,
    insert_candidate,
    insert_criteria_set,
    insert_submission,
)
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.main import create_app

__all__ = ["apply_cleanup"]

URL = "/api/v1/applications"
MAX_ID = 9_223_372_036_854_775_807
PAGE_MAX = MAX_ID // 100
AT = datetime(2026, 11, 25, 8, tzinfo=UTC)
LIST_FIELDS = {
    "id",
    "candidate_id",
    "candidate_name",
    "candidate_email",
    "candidate_phone",
    "job_id",
    "job_title",
    "department_name",
    "status",
    "submitted_at",
    "version",
    "ai_status",
    "ai_total_score",
    "job_threshold",
    "recommendation",
    "ai_failure_reason",
}
DETAIL_FIELDS = LIST_FIELDS | {
    "criteria_set_id",
    "criteria_version_no",
    "review_due_at",
    "ai_result",
}


def test_review_openapi_adds_gets_and_preserves_public_posts() -> None:
    app = create_app(Settings(_env_file=None))
    paths = app.openapi()["paths"]
    assert "get" in paths[URL]
    assert "get" in paths[f"{URL}/{{application_id}}"]
    assert paths[URL]["post"]["responses"]["201"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ApplicationCreatedOut"
    }
    assert "post" in paths[f"{URL}/otp"]


async def login(client, email, password="employee-password-value"):
    response = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers={"Origin": "http://localhost:5173"},
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
async def review_client(settings, email_outbox, apply_cleanup):
    app = create_app(settings, email_client=email_outbox)
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://testserver",
        ) as client:
            yield client


@pytest.fixture
async def hr(review_client, employee_account):
    return await login(review_client, employee_account.email)


def saved_result(job, *, score="85.50", recommendation="INVITE_RECOMMENDED"):
    return {
        "schema_version": 1,
        "prompt_version": "cv-scorer-v1",
        "model": "test-model",
        "scored_at": AT.isoformat(),
        "criteria_set_id": job.criteria_set_id,
        "criteria_version_no": 1,
        "job_threshold": "80.00",
        "recommendation": recommendation,
        "reason_codes": ["low_score" if recommendation == "LOW_SCORE" else "threshold_met"],
        "criteria": [
            {
                "criterion_id": 1,
                "name": "Python",
                "description": "Saved criterion",
                "weight": "100.00",
                "is_mandatory": True,
                "threshold": "80.00",
                "score": score,
                "contribution": score,
                "explanation": "Verified experience",
                "evidence_quote": "Python experience" if Decimal(score) else None,
                "meets_mandatory": Decimal(score) >= 80,
            }
        ],
    }


@pytest.fixture
async def seed_application(session_factory, apply_cleanup):
    async def make(
        *,
        job=None,
        name="Verified Candidate",
        email=None,
        phone="0912345678",
        status="PENDING_HR_REVIEW",
        ai_status="SCORED",
        score="85.50",
        result=True,
        submitted_at=AT,
        failure_reason=None,
        criteria_missing=False,
    ):
        job = job or await insert_open_job(session_factory)
        payload = (
            saved_result(job, score=score or "0")
            if result is True
            else result(job)
            if callable(result)
            else result or None
        )
        async with session_factory() as session:
            candidate_id = await insert_candidate(session, full_name=name, email=email, phone=phone)
            submission_id = await insert_submission(
                session,
                candidate_id,
                parsed_data=json.dumps({"private-profile": "never expose this"}),
            )
            application_id = await insert_application(
                session,
                candidate_id,
                job.id,
                submission_id,
                status=status,
                ai_status=ai_status,
                ai_total_score=Decimal(score) if score is not None else None,
                criteria_set_id=None if criteria_missing else job.criteria_set_id,
                submitted_at=submitted_at,
            )
            await session.execute(
                text(
                    "UPDATE applications SET ai_result = CAST(:result AS jsonb),"
                    " ai_failure_reason = :reason, review_due_at = :due WHERE id = :id"
                ),
                {
                    "result": json.dumps(payload) if payload else None,
                    "reason": failure_reason,
                    "due": AT + timedelta(days=2),
                    "id": application_id,
                },
            )
            await session.commit()
        return application_id, job, candidate_id, payload

    return make


@pytest.mark.database
@pytest.mark.parametrize("path", [URL, f"{URL}/1"])
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer invalid"}])
async def test_missing_or_invalid_session_is_401(review_client, path, headers):
    response = await review_client.get(path, headers=headers)
    assert response.status_code == 401, response.text
    assert response.json()["error"]["code"] == "invalid_session"


@pytest.mark.database
@pytest.mark.parametrize("state", ["revoked", "expired", "idle"])
async def test_inactive_session_is_401(review_client, hr, session_factory, state):
    changes = {
        "revoked": "revoked_at = now()",
        "expired": "absolute_expires_at = now() - interval '1 second'",
        "idle": "last_activity_at = now() - interval '1 day'",
    }
    async with session_factory() as session:
        await session.execute(text(f"UPDATE auth_sessions SET {changes[state]}"))
        await session.commit()
    for path in (URL, f"{URL}/1"):
        response = await review_client.get(path, headers=hr)
        assert response.status_code == 401, response.text


@pytest.mark.database
@pytest.mark.parametrize(
    "roles", [["INTERVIEWER"], ["DEPT_MANAGER"], ["PROBATION"], ["INTERVIEWER", "DEPT_MANAGER"]]
)
async def test_other_employee_roles_are_forbidden(review_client, active_account_factory, roles):
    account = await active_account_factory("other@sis.hust.edu.vn", roles)
    headers = await login(review_client, account.email)
    for path in (URL, f"{URL}/1"):
        response = await review_client.get(path, headers=headers)
        assert response.status_code == 403, response.text
        assert response.json()["error"]["code"] == "forbidden"


@pytest.mark.database
async def test_admin_is_forbidden(review_client, admin_account):
    headers = await login(review_client, admin_account.email, "administrator-password-value")
    for path in (URL, f"{URL}/1"):
        response = await review_client.get(path, headers=headers)
        assert response.status_code == 403, response.text


@pytest.mark.database
@pytest.mark.parametrize(
    "params",
    [
        {"page": 0},
        {"page": -1},
        {"page": PAGE_MAX + 1},
        {"page": 1.5},
        {"page_size": 0},
        {"page_size": 101},
        {"page_size": "x"},
        {"status_group": "SCORING"},
        {"q": "x" * 201},
    ],
)
async def test_invalid_query_uses_fastapi_422(review_client, hr, params):
    response = await review_client.get(URL, headers=hr, params=params)
    assert response.status_code == 422, response.text
    assert isinstance(response.json()["detail"], list)


@pytest.mark.database
@pytest.mark.parametrize("application_id", [0, -1, MAX_ID + 1, "abc", "1.2"])
async def test_invalid_id_uses_fastapi_422(review_client, hr, application_id):
    response = await review_client.get(f"{URL}/{application_id}", headers=hr)
    assert response.status_code == 422, response.text
    assert isinstance(response.json()["detail"], list)


@pytest.mark.database
async def test_missing_record_404_and_empty_maximum_page(review_client, hr):
    missing = await review_client.get(f"{URL}/{MAX_ID}", headers=hr)
    assert missing.status_code == 404, missing.text
    assert missing.json()["error"]["code"] == "application_not_found"
    response = await review_client.get(URL, headers=hr, params={"page": PAGE_MAX, "page_size": 100})
    assert response.status_code == 200, response.text
    assert response.json() == {
        "items": [],
        "total": 0,
        "page": PAGE_MAX,
        "page_size": 100,
        "counts": {"all": 0, "pending_hr_review": 0, "interviews": 0, "probation": 0},
    }


@pytest.mark.database
async def test_exact_dtos_fixed_point_saved_snapshot_and_private_fields(
    review_client,
    hr,
    seed_application,
    session_factory,
):
    application_id, job, candidate_id, payload = await seed_application()
    # A new current criteria version must not redirect the application's saved version.
    async with session_factory() as session:
        next_id = await insert_criteria_set(session, job_id=job.id, created_by=job.hr_id, version=2)
        await session.execute(
            text("UPDATE job_postings SET current_criteria_set_id = :s WHERE id = :j"),
            {"s": next_id, "j": job.id},
        )
        await session.commit()
    response = await review_client.get(URL, headers=hr)
    assert response.status_code == 200, response.text
    [item] = response.json()["items"]
    assert set(item) == LIST_FIELDS
    assert item["candidate_id"] == candidate_id
    assert item["candidate_name"] == "Verified Candidate"
    assert item["ai_total_score"] == "85.50"
    assert item["job_threshold"] == "80.00"
    assert item["recommendation"] == "INVITE_RECOMMENDED"
    assert datetime.fromisoformat(item["submitted_at"]).utcoffset() is not None
    response = await review_client.get(f"{URL}/{application_id}", headers=hr)
    assert response.status_code == 200, response.text
    detail = response.json()
    assert set(detail) == DETAIL_FIELDS
    assert {key: detail[key] for key in LIST_FIELDS} == item
    assert detail["criteria_set_id"] == job.criteria_set_id
    assert detail["criteria_version_no"] == 1
    assert datetime.fromisoformat(detail["review_due_at"]).utcoffset() is not None
    actual = detail["ai_result"]
    assert datetime.fromisoformat(actual.pop("scored_at")) == AT
    expected = {key: value for key, value in payload.items() if key != "scored_at"}
    assert actual == expected
    for private in (
        "parsed_data",
        "private-profile",
        "cv_storage_key",
        "ai_claim_token",
        "submission_id",
    ):
        assert private not in response.text


@pytest.mark.database
@pytest.mark.parametrize(
    "kind, expected_score, threshold, recommendation",
    [
        ("pending", None, "70.00", None),
        ("old", "85.50", "70.00", None),
        ("zero", "0.00", "80.00", "LOW_SCORE"),
        ("failed", None, "80.00", "REVIEW_REQUIRED"),
        ("no-criteria", None, None, "REVIEW_REQUIRED"),
    ],
)
async def test_processing_old_zero_and_failed_results(
    review_client,
    hr,
    seed_application,
    session_factory,
    kind,
    expected_score,
    threshold,
    recommendation,
):
    kwargs = {}
    if kind == "pending":
        kwargs = dict(status="SCORING", ai_status="PENDING", score=None, result=False)
    elif kind == "old":
        kwargs = dict(result=False)
    elif kind == "zero":
        kwargs = dict(
            score="0",
            result=lambda job: saved_result(job, score="0.00", recommendation="LOW_SCORE"),
        )
    else:

        def failure(job):
            payload = saved_result(job, recommendation="REVIEW_REQUIRED")
            payload["reason_codes"] = ["llm_not_configured"]
            payload["criteria"] = []
            if kind == "no-criteria":
                payload.update(criteria_set_id=None, criteria_version_no=None, job_threshold=None)
            return payload

        kwargs = dict(
            ai_status="FAILED",
            score=None,
            failure_reason="llm_not_configured",
            result=failure,
            criteria_missing=kind == "no-criteria",
        )
    application_id, job, _, _ = await seed_application(**kwargs)
    async with session_factory() as session:
        current_id = await session.scalar(
            text(
                "INSERT INTO criteria_sets (job_id, version_no, auto_invite_threshold, created_by)"
                " VALUES (:job, 2, 10, :creator) RETURNING id"
            ),
            {"job": job.id, "creator": job.hr_id},
        )
        await session.execute(
            text("UPDATE job_postings SET current_criteria_set_id = :criteria WHERE id = :job"),
            {"criteria": current_id, "job": job.id},
        )
        await session.commit()
    response = await review_client.get(f"{URL}/{application_id}", headers=hr)
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["ai_total_score"] == expected_score
    assert detail["job_threshold"] == threshold
    assert detail["recommendation"] == recommendation
    assert detail["criteria_version_no"] == (None if kind == "no-criteria" else 1)
    if kind in ("old", "pending"):
        assert detail["ai_result"] is None
    else:
        assert detail["ai_result"]["recommendation"] == recommendation
        if kind in ("failed", "no-criteria"):
            assert detail["ai_failure_reason"] == "llm_not_configured"
            assert detail["ai_result"]["criteria"] == []
    listed = await review_client.get(URL, headers=hr)
    assert listed.status_code == 200, listed.text
    [item] = listed.json()["items"]
    assert {key: detail[key] for key in LIST_FIELDS} == item


@pytest.mark.database
async def test_submission_timestamp_precedes_id_order(review_client, hr, seed_application):
    newest, job, _, _ = await seed_application(submitted_at=AT + timedelta(seconds=1))
    first, _, _, _ = await seed_application(job=job)
    last, _, _, _ = await seed_application(job=job)
    response = await review_client.get(URL, headers=hr)
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["items"]] == [newest, last, first]


@pytest.mark.database
async def test_literal_search_and_all_identity_fields(review_client, hr, seed_application):
    literal, job, _, _ = await seed_application(name=r"Literal 50%_\ marker")
    await seed_application(name="Literal 50XX marker", job=job)
    for query in ("  50%_\\  ", "literal 50%_\\"):
        response = await review_client.get(URL, headers=hr, params={"q": query})
        assert response.status_code == 200, response.text
        assert [item["id"] for item in response.json()["items"]] == [literal]
        assert response.json()["counts"]["all"] == 1
    for field, query in (("email", "unique@example.test"), ("phone", "0987654321")):
        found, _, _, _ = await seed_application(**{field: query})
        response = await review_client.get(URL, headers=hr, params={"q": query.upper()})
        assert response.status_code == 200, response.text
        assert [item["id"] for item in response.json()["items"]] == [found]
    response = await review_client.get(URL, headers=hr, params={"q": "lập TRÌNH"})
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 4


@pytest.mark.database
async def test_counts_span_groups_and_stable_order_and_page_reset(
    review_client, hr, seed_application
):
    statuses = [
        "PENDING_HR_REVIEW",
        "INTERVIEW_INVITED",
        "INTERVIEW_CONFIRMED",
        "INTERVIEW_DECLINED",
        "AWAITING_INTERVIEW_RESULT",
        "INTERVIEW_PASSED",
        "INTERVIEW_FAILED",
        "ON_PROBATION",
        "PROBATION_DECLINED",
        "PROBATION_PASSED",
        "PROBATION_FAILED",
        "AWAITING_ACCOUNT",
        "SCORING",
    ]
    ids = []
    job = None
    for status in statuses:
        application_id, job, _, _ = await seed_application(
            job=job, name="Search Match", status=status
        )
        ids.append(application_id)
    await seed_application(job=job, name="Excluded")
    expected_counts = {"all": 13, "pending_hr_review": 1, "interviews": 6, "probation": 4}
    for group, count in (
        ("ALL", 13),
        ("PENDING_HR_REVIEW", 1),
        ("INTERVIEWS", 6),
        ("PROBATION", 4),
    ):
        response = await review_client.get(
            URL,
            headers=hr,
            params={
                "q": "Search Match",
                "status_group": group,
                "page_size": 2,
            },
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["counts"] == expected_counts
        assert body["total"] == count
        assert len(body["items"]) == min(count, 2)
    response = await review_client.get(
        URL, headers=hr, params={"q": "Search Match", "page_size": 2}
    )
    assert [item["id"] for item in response.json()["items"]] == ids[-2:][::-1]
    response = await review_client.get(
        URL, headers=hr, params={"q": "Search Match", "page_size": 2, "page": 2}
    )
    assert [item["id"] for item in response.json()["items"]] == ids[-4:-2][::-1]
    response = await review_client.get(URL, headers=hr, params={"q": "Search Match", "page": 100})
    assert response.json()["items"] == []
    assert response.json()["counts"] == expected_counts
    assert response.json()["total"] == 13
    reset = await review_client.get(URL, headers=hr, params={"q": "  ", "page": 1})
    assert reset.json()["total"] == 14


@pytest.mark.database
@pytest.mark.parametrize("detail", [False, True], ids=["page-counts", "detail"])
async def test_one_snapshot_during_a_concurrent_transition(
    review_client,
    hr,
    seed_application,
    session_factory,
    monkeypatch,
    detail,
):
    application_id, job, candidate_id, _ = await seed_application()
    original_execute = AsyncSession.execute
    transitioned = False

    async def execute_and_transition(session, statement, *args, **kwargs):
        nonlocal transitioned
        result = await original_execute(session, statement, *args, **kwargs)
        if (
            not transitioned
            and getattr(statement, "is_select", False)
            and "applications" in str(statement)
        ):
            transitioned = True
            payload = saved_result(job, score="12.00", recommendation="LOW_SCORE")
            async with session_factory() as writer:
                await writer.execute(
                    text("UPDATE candidates SET full_name = 'Changed Identity' WHERE id = :id"),
                    {"id": candidate_id},
                )
                await writer.execute(
                    text(
                        "UPDATE applications SET status = 'INTERVIEW_INVITED', ai_total_score = 12,"
                        " ai_result = CAST(:result AS jsonb), version = version + 1 WHERE id = :id"
                    ),
                    {"id": application_id, "result": json.dumps(payload)},
                )
                await writer.commit()
        return result

    monkeypatch.setattr(AsyncSession, "execute", execute_and_transition)
    response = await review_client.get(f"{URL}/{application_id}" if detail else URL, headers=hr)
    assert response.status_code == 200, response.text
    assert transitioned
    body = response.json()
    if detail:
        assert body["candidate_name"] == "Verified Candidate"
        assert body["ai_result"]["criteria"][0]["score"] == "85.50"
    else:
        assert body["total"] == 1
        assert body["counts"] == {"all": 1, "pending_hr_review": 1, "interviews": 0, "probation": 0}
        [body] = body["items"]
    assert body["status"] == "PENDING_HR_REVIEW"
    assert body["ai_total_score"] == "85.50"
    assert body["recommendation"] == "INVITE_RECOMMENDED"
