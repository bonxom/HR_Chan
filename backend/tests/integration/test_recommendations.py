"""UC2.03 job recommendations: ``POST /api/v1/recommendations``.

Contract: public; the submission capability is in the JSON body. Response
``{status, threshold, items}``; ``items`` holds at most five OPEN, not yet expired
postings whose score reaches the threshold (``system_settings.recommendation_threshold``,
default 40), best first. Invalid or expired capability -> 403 ``invalid_submission``;
unreadable CV -> 200 ``unavailable``; nothing above the threshold -> 200 ``no_match``.
"""

from datetime import timedelta

import pytest
from application_flow_support import (
    apply_cleanup,
    close_job,
    error_code,
    flow,
    flow_cleanup,
    flow_factory,
    frozen_clock,
    insert_open_job,
    set_deadline,
    upload_ok,
)
from apply_support import insert_account, insert_criteria_set, insert_draft_job
from sqlalchemy import text

from app.modules.recruitment.service import company_today

__all__ = ["apply_cleanup", "flow", "flow_cleanup", "flow_factory", "frozen_clock"]

URL = "/api/v1/recommendations"
PYTHON_REQUIREMENTS = "Thành thạo Python, FastAPI, PostgreSQL."
PYTHON_CRITERIA = (("Kinh nghiệm Python", 60), ("Cơ sở dữ liệu PostgreSQL", 40))
ACCOUNTING_CRITERIA = (("Nghiệp vụ kế toán", 60), ("Báo cáo thuế", 40))


async def open_job(session_factory, title, requirements, department, criteria=PYTHON_CRITERIA):
    """OPEN posting whose current criteria set has realistic names (the shared helper's
    placeholder criteria would otherwise dominate every score)."""
    job = await insert_open_job(session_factory, title=title, department=department)
    async with session_factory.begin() as session:
        set_id = await insert_criteria_set(session, job_id=job.id, created_by=job.hr_id, version=2)
        for name, weight in criteria:
            await session.execute(
                text(
                    "INSERT INTO criteria"
                    " (criteria_set_id, name, description, is_mandatory, weight)"
                    " VALUES (:s, :n, 'Mô tả', false, :w)"
                ),
                {"s": set_id, "n": name, "w": weight},
            )
        await session.execute(
            text(
                "UPDATE job_postings SET requirements = :r, description = :r,"
                " current_criteria_set_id = :s WHERE id = :j"
            ),
            {"r": requirements, "s": set_id, "j": job.id},
        )
    return job


def body(submission):
    return {
        "submission_id": submission["submission_id"],
        "submission_token": submission["submission_token"],
    }


async def test_recommends_matching_open_jobs_best_first(flow, session_factory):
    backend = await open_job(
        session_factory, "Backend Python Developer", PYTHON_REQUIREMENTS, "Phòng Kỹ thuật"
    )
    accountant = await open_job(
        session_factory,
        "Kế toán tổng hợp",
        "Thành thạo Excel, MISA, báo cáo thuế.",
        "Phòng Tài chính",
        ACCOUNTING_CRITERIA,
    )
    closed = await open_job(
        session_factory, "Python Developer", PYTHON_REQUIREMENTS, "Phòng Kỹ thuật"
    )
    await close_job(session_factory, closed.id)
    expired = await open_job(
        session_factory, "Python Engineer", PYTHON_REQUIREMENTS, "Phòng Kỹ thuật"
    )
    await set_deadline(session_factory, expired.id, company_today() - timedelta(days=1))
    async with session_factory.begin() as session:
        hr = await insert_account(session, roles=["HR"])
        await insert_draft_job(session, created_by=hr, title="Python Backend")
    submission = await upload_ok(flow.client)  # CV mẫu: Python, PostgreSQL, FastAPI

    response = await flow.client.post(URL, json=body(submission))

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    data = response.json()
    assert data["status"] == "ok" and data["threshold"] == 40
    assert [item["job_id"] for item in data["items"]] == [backend.id]
    item = data["items"][0]
    assert item["title"] == "Backend Python Developer"
    assert item["department"] == "Phòng Kỹ thuật"
    assert item["location"] == "Hà Nội" and item["deadline"]
    assert 40 <= item["score"] <= 100
    assert any(reason.startswith("Khớp kỹ năng:") for reason in item["reasons"])
    assert accountant.id not in {row["job_id"] for row in data["items"]}


async def test_returns_at_most_five_in_descending_score(flow, session_factory):
    for index in range(7):
        requirements = PYTHON_REQUIREMENTS if index % 2 else "Thành thạo Python."
        await open_job(session_factory, f"Python Developer {index}", requirements, "Phòng Kỹ thuật")
    submission = await upload_ok(flow.client)

    items = (await flow.client.post(URL, json=body(submission))).json()["items"]

    assert len(items) == 5
    scores = [item["score"] for item in items]
    assert scores == sorted(scores, reverse=True)


async def test_threshold_comes_from_system_settings(flow, session_factory):
    await open_job(
        session_factory, "Backend Python Developer", PYTHON_REQUIREMENTS, "Phòng Kỹ thuật"
    )
    submission = await upload_ok(flow.client)
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "INSERT INTO system_settings(key,value,default_value,min_value,max_value)"
                " VALUES ('recommendation_threshold',100,40,0,100)"
                " ON CONFLICT(key) DO UPDATE SET value = 100"
            )
        )
    try:
        data = (await flow.client.post(URL, json=body(submission))).json()
    finally:
        async with session_factory.begin() as session:
            await session.execute(
                text("DELETE FROM system_settings WHERE key = 'recommendation_threshold'")
            )

    assert data == {"status": "no_match", "threshold": 100, "items": []}


async def test_no_open_jobs_is_no_match(flow):
    submission = await upload_ok(flow.client)

    data = (await flow.client.post(URL, json=body(submission))).json()

    assert data["status"] == "no_match" and data["items"] == []


@pytest.mark.parametrize(
    "tamper",
    [
        lambda b: {**b, "submission_token": b["submission_token"][:-2] + "xx"},
        lambda b: {**b, "submission_id": b["submission_id"] + 1000},
    ],
)
async def test_invalid_capability_is_forbidden(flow, tamper):
    submission = await upload_ok(flow.client)

    response = await flow.client.post(URL, json=tamper(body(submission)))

    assert response.status_code == 403
    assert error_code(response) == "invalid_submission"


async def test_expired_submission_is_forbidden(flow, frozen_clock):
    submission = await upload_ok(flow.client)
    frozen_clock.advance(hours=24, seconds=1)

    response = await flow.client.post(URL, json=body(submission))

    assert response.status_code == 403


async def test_unreadable_cv_is_unavailable(flow, session_factory, monkeypatch):
    from app.modules.candidates.documents import CvRejected
    from app.modules.recommendations import service

    def broken(_data, _filename):
        raise CvRejected("unreadable")

    monkeypatch.setattr(service, "extract_cv_text", broken)
    await open_job(
        session_factory, "Backend Python Developer", PYTHON_REQUIREMENTS, "Phòng Kỹ thuật"
    )
    submission = await upload_ok(flow.client)

    response = await flow.client.post(URL, json=body(submission))

    assert response.status_code == 200
    assert response.json() == {"status": "unavailable", "threshold": 40, "items": []}


async def test_rejects_extra_fields_and_rate_limits(flow, monkeypatch):
    from app.modules.auth.rate_limits import LimitRule
    from app.modules.recommendations import service

    submission = await upload_ok(flow.client)
    extra = await flow.client.post(URL, json={**body(submission), "job_id": 1})
    assert extra.status_code == 422

    monkeypatch.setattr(service, "RECOMMEND_LIMIT", LimitRule(max_attempts=2, window_seconds=3600))
    statuses = [(await flow.client.post(URL, json=body(submission))).status_code for _ in range(3)]
    assert statuses == [200, 200, 429]
