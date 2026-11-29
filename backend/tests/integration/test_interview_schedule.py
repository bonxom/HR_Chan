"""HR interview schedule: read-only listing at GET /api/v1/interviews."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from apply_support import (
    apply_cleanup,
    build_world,
    insert_application,
    insert_candidate,
    insert_submission,
)
from sqlalchemy import text
from test_application_review import api, login

__all__ = ["api", "apply_cleanup"]

ROUTE = "/api/v1/interviews"


async def audit_count(session_factory, action):
    async with session_factory() as session:
        return await session.scalar(
            text("SELECT count(*) FROM audit_events WHERE action = :a"), {"a": action}
        )


async def add_interview(session, world, start, *, status="SCHEDULED", **extra):
    """Each interview gets its own candidate and application (one active per application)."""
    candidate_id = await insert_candidate(
        session, email=f"cand-{uuid.uuid4().hex[:10]}@example.test", full_name=extra.pop("name")
    )
    submission_id = await insert_submission(session, candidate_id)
    application_id = await insert_application(
        session, candidate_id, world.job_id, submission_id, status="INTERVIEW_INVITED"
    )
    interview_id = await session.scalar(
        text(
            "INSERT INTO interviews(application_id,interviewer_id,start_at,end_at,status,"
            "auto_scheduled,created_by,meet_link,reschedule_note,decline_reason,"
            "needs_manual_calendar_fix) VALUES (:app,:hr,:start,:end,"
            "CAST(:status AS interview_status),false,:hr,:meet,:note,:reason,:fix) RETURNING id"
        ),
        {
            "app": application_id,
            "hr": world.hr_id,
            "start": start,
            "end": start + timedelta(hours=1),
            "status": status,
            "meet": "https://meet.google.com/abc-defg-hij",
            "note": extra.get("note"),
            "reason": extra.get("reason"),
            "fix": extra.get("fix", False),
        },
    )
    return interview_id, application_id


@pytest.fixture
async def schedule(apply_cleanup, session_factory):
    """Four interviews on distinct interviewers' slots, built from one HR world."""
    world = await build_world(session_factory)
    now = datetime.now(UTC).replace(microsecond=0)
    async with session_factory.begin() as session:
        later, later_app = await add_interview(
            session, world, now + timedelta(days=3), status="CONFIRMED", name="Trần Thị B"
        )
        soon, _ = await add_interview(session, world, now + timedelta(days=1), name="Lê Văn A")
        moved, _ = await add_interview(
            session,
            world,
            now + timedelta(days=5),
            status="RESCHEDULE_REQUESTED",
            note="Tôi bận buổi sáng",
            fix=True,
            name="Phạm C",
        )
        gone, _ = await add_interview(
            session,
            world,
            now - timedelta(days=2),
            status="CANCELLED",
            reason="Ứng viên đã nhận việc khác",
            name="Võ D",
        )
        hr_name = await session.scalar(
            text("SELECT full_name FROM accounts WHERE id = :id"), {"id": world.hr_id}
        )
    return dict(
        world=world,
        now=now,
        ids=dict(later=later, soon=soon, moved=moved, gone=gone),
        later_app=later_app,
        hr_name=hr_name,
    )


async def test_requires_login(api, apply_cleanup):
    response = await api.get(ROUTE)
    assert response.status_code == 401


@pytest.mark.parametrize("role", ["admin", "interviewer"])
async def test_requires_hr(api, role, admin_account, active_account_factory, apply_cleanup):
    if role == "admin":
        headers = await login(api, admin_account, "administrator-password-value")
    else:
        reader = await active_account_factory("reader@sis.hust.edu.vn", ["INTERVIEWER"])
        headers = await login(api, reader)
    response = await api.get(ROUTE, headers=headers)
    assert response.status_code == 403, response.text


async def test_lists_joined_fields_in_start_order(api, employee_account, schedule, session_factory):
    headers = await login(api, employee_account)
    before = await audit_count(session_factory, "interview.listed")

    response = await api.get(ROUTE, headers=headers)

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    ids = schedule["ids"]
    assert body["total"] == 4 and body["page"] == 1 and body["page_size"] == 20
    assert [item["id"] for item in body["items"]] == [
        ids["gone"],
        ids["soon"],
        ids["later"],
        ids["moved"],
    ]
    later = next(item for item in body["items"] if item["id"] == ids["later"])
    assert later["application_id"] == schedule["later_app"]
    assert later["job_id"] == schedule["world"].job_id
    assert later["job_title"] == "Tin thử"
    assert later["candidate_name"] == "Trần Thị B"
    assert later["candidate_email"].endswith("@example.test")
    assert later["interviewer_id"] == str(schedule["world"].hr_id)
    assert later["interviewer_name"] == schedule["hr_name"]
    assert later["status"] == "CONFIRMED"
    assert later["meet_link"] == "https://meet.google.com/abc-defg-hij"
    assert later["auto_scheduled"] is False
    moved = next(item for item in body["items"] if item["id"] == ids["moved"])
    assert moved["reschedule_note"] == "Tôi bận buổi sáng"
    assert moved["needs_manual_calendar_fix"] is True
    gone = next(item for item in body["items"] if item["id"] == ids["gone"])
    assert gone["decline_reason"] == "Ứng viên đã nhận việc khác"
    assert await audit_count(session_factory, "interview.listed") == before + 1


async def test_filters_status_time_and_order(api, employee_account, schedule):
    headers = await login(api, employee_account)
    ids = schedule["ids"]
    since = schedule["now"].isoformat()

    upcoming = await api.get(
        ROUTE,
        headers=headers,
        params=[("status", "SCHEDULED"), ("status", "CONFIRMED"), ("start_from", since)],
    )
    assert upcoming.status_code == 200, upcoming.text
    assert [item["id"] for item in upcoming.json()["items"]] == [ids["soon"], ids["later"]]

    newest_first = await api.get(ROUTE, headers=headers, params={"order": "desc"})
    assert [item["id"] for item in newest_first.json()["items"]][0] == ids["moved"]

    until = (schedule["now"] + timedelta(days=2)).isoformat()
    window = await api.get(ROUTE, headers=headers, params={"start_from": since, "start_to": until})
    assert [item["id"] for item in window.json()["items"]] == [ids["soon"]]


async def test_paginates_with_total(api, employee_account, schedule):
    headers = await login(api, employee_account)
    response = await api.get(ROUTE, headers=headers, params={"page": 2, "page_size": 3})
    body = response.json()
    assert body["total"] == 4 and body["page"] == 2 and body["page_size"] == 3
    assert [item["id"] for item in body["items"]] == [schedule["ids"]["moved"]]


@pytest.mark.parametrize(
    "params",
    [
        {"start_from": "2026-12-01T09:00:00"},
        {"start_from": "2026-12-02T00:00:00+07:00", "start_to": "2026-12-01T00:00:00+07:00"},
        {"status": "UNKNOWN"},
        {"page_size": 101},
        {"order": "sideways"},
    ],
)
async def test_rejects_invalid_filters(api, employee_account, apply_cleanup, params):
    headers = await login(api, employee_account)
    response = await api.get(ROUTE, headers=headers, params=params)
    assert response.status_code == 422, response.text
