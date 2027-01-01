# ruff: noqa: F811 - pytest fixtures imported from test_interview_results
"""HR reschedules or cancels an interview (round B: UC3.04, UC3.05)."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from apply_support import insert_application, insert_candidate, insert_submission
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from test_interview_results import (  # noqa: F401 - fixtures
    NOW,
    Store,
    apply_cleanup,
    insert_interview,
    principal,
    scalar,
    wait_for_lock_waiter,
    world,
)

from app.core.response_links import ResponseLinkService
from app.core.security import get_current_principal
from app.integrations.google_workspace.client import FakeGoogleWorkspace
from app.main import create_app
from app.modules.accounts.rules import AccountType, EmployeeRole
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event

pytestmark = pytest.mark.database
# NOW is Monday 30/11 11:00 (UTC+7); the new response deadline is Wednesday 17:30, so the
# earliest slot is Thursday. The managed interview is on Friday.
CURRENT = datetime(2026, 12, 4, 2, tzinfo=UTC)  # Friday 09:00
NEW_START = datetime(2026, 12, 3, 2, tzinfo=UTC)  # Thursday 09:00


class Api:
    def __init__(self, settings, google):
        self.settings = settings
        self.google = google

    async def __call__(self, who, method, path, **kwargs):
        app = create_app(self.settings, storage=Store(), google_workspace=self.google)
        app.dependency_overrides[get_current_principal] = lambda: who
        async with app.router.lifespan_context(app):
            async with AsyncClient(transport=ASGITransport(app), base_url="http://t") as client:
                return await client.request(method, "/api/v1" + path, **kwargs)


@pytest.fixture(autouse=True)
def response_clock(monkeypatch):
    """Candidate responses read the database clock; follow the frozen test clock instead,
    otherwise links issued at NOW expire once the real date passes NOW + 2 days."""
    from app.core import clock

    async def decision_time(session):
        return clock.utcnow()

    monkeypatch.setattr("app.modules.responses.repository.decision_time", decision_time)


@pytest.fixture
def google():
    return FakeGoogleWorkspace()


@pytest.fixture
def api(settings, google):
    return Api(settings, google)


@pytest.fixture
def tokens(monkeypatch):
    """Plain response-link URLs issued during the test (the outbox only keeps them encrypted)."""
    issued = []
    real = ResponseLinkService.issue

    async def capture(self, **kwargs):
        link = await real(self, **kwargs)
        issued.append(link.url.rsplit("/r/", 1)[1])
        return link

    monkeypatch.setattr(ResponseLinkService, "issue", capture)
    return issued


async def managed(
    session_factory,
    world,
    google,
    *,
    status="CONFIRMED",
    app_status="INTERVIEW_CONFIRMED",
    start=CURRENT,
    link_expires=NOW + timedelta(days=2),
    link_used=False,
):
    """An interview of the world interviewer with its Google event and confirm link."""
    base = world["base"]
    async with session_factory.begin() as session:
        candidate = await insert_candidate(session, email=f"c-{uuid4().hex[:8]}@example.test")
        submission = await insert_submission(session, candidate)
        application = await insert_application(
            session,
            candidate,
            base.job_id,
            submission,
            status=app_status,
            criteria_set_id=base.criteria_set_id,
        )
        interview = await insert_interview(
            session, application, world["interviewer"], base.hr_id, start, status=status
        )
        event = await google.create_event("x@example.test", start, start + timedelta(hours=1), "t")
        await session.execute(
            text("UPDATE interviews SET google_event_id=:e WHERE id=:i"),
            {"e": event.event_id, "i": interview},
        )
        link = await ResponseLinkService(session, "http://test").issue(
            purpose="CONFIRM_INTERVIEW",
            application_id=application,
            interview_id=interview,
            expires_at=link_expires,
            now=NOW - timedelta(days=1),
        )
        if link_used:
            await session.execute(
                text(
                    "UPDATE response_links SET used_at=:at, outcome='RESCHEDULE_REQUESTED'"
                    " WHERE id=:l"
                ),
                {"at": NOW - timedelta(hours=2), "l": link.id},
            )
    return dict(
        application=application,
        interview=interview,
        candidate=candidate,
        event=event.event_id,
        token=link.url.rsplit("/r/", 1)[1],
    )


def hr(world):
    return principal(world["base"].hr_id, EmployeeRole.HR)


async def outbox(session_factory):
    async with session_factory() as session:
        rows = await session.execute(
            text("SELECT template_code, to_email, body FROM email_outbox ORDER BY id")
        )
        return [tuple(row) for row in rows]


async def submit(api, token, action, note=None):
    body = {"token": token, "action": action}
    if note:
        body["note"] = note
    return await api(None, "POST", "/responses/submit", json=body)


# ---- flags -----------------------------------------------------------------------------


async def test_can_manage_only_for_hr_on_manageable_interviews(world, api, google, session_factory):
    item = await managed(session_factory, world, google)
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "UPDATE interviews SET status='RESCHEDULE_REQUESTED', reschedule_note='Chiều'"
                " WHERE id=:i"
            ),
            {"i": item["interview"]},
        )
        await session.execute(
            text("UPDATE applications SET status='INTERVIEW_INVITED' WHERE id=:a"),
            {"a": item["application"]},
        )
    rows = {i["id"]: i for i in (await api(hr(world), "GET", "/interviews")).json()["items"]}
    assert rows[item["interview"]]["can_manage"] is True
    assert rows[item["interview"]]["reschedule_note"] == "Chiều"
    assert rows[item["interview"]]["application_version"] == 1
    # Buổi đã bắt đầu (đã xác nhận) thì không còn xếp lại/hủy.
    assert rows[world["interview"]]["can_manage"] is False
    mine = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    assert all(
        not i["can_manage"] for i in (await api(mine, "GET", "/interviews/mine")).json()["items"]
    )
    detail = await api(mine, "GET", f"/interviews/{item['interview']}")
    assert detail.json()["can_manage"] is False
    assert (await api(hr(world), "GET", f"/interviews/{item['interview']}")).json()["can_manage"]


# ---- cancel ----------------------------------------------------------------------------


async def test_cancel_returns_application_to_review(world, api, google, session_factory):
    from app.modules.responses.calendar_sync import CalendarCancellationSweep

    item = await managed(session_factory, world, google)
    path = f"/interviews/{item['interview']}/cancel"
    for bad in (
        {"reason": "   ", "version": 1},
        {"reason": "x" * 501, "version": 1},
        {"version": 1},
    ):
        assert (await api(hr(world), "POST", path, json=bad)).status_code == 422, bad

    response = await api(
        hr(world), "POST", path, json={"reason": "  Người phỏng vấn bận ", "version": 1}
    )

    assert response.status_code == 200, response.text
    assert response.json()["application_status"] == "PENDING_HR_REVIEW"
    assert response.json()["application_version"] == 2
    async with session_factory() as session:
        interview = (
            await session.execute(
                text(
                    "SELECT status::text, needs_manual_calendar_fix, decline_reason"
                    " FROM interviews WHERE id=:i"
                ),
                {"i": item["interview"]},
            )
        ).one()
        application = (
            await session.execute(
                text(
                    "SELECT status::text, version, hr_note, review_due_at,"
                    " working_deadline(:now, 5) FROM applications WHERE id=:a"
                ),
                {"a": item["application"], "now": NOW},
            )
        ).one()
    assert tuple(interview) == ("CANCELLED", True, None)
    assert application[:3] == ("PENDING_HR_REVIEW", 2, "Đã hủy lịch phỏng vấn: Người phỏng vấn bận")
    assert application[3] == application[4]
    assert await scalar(
        session_factory,
        "SELECT invalidated_at IS NOT NULL FROM response_links WHERE application_id=:a",
        a=item["application"],
    )
    mails = await outbox(session_factory)
    assert [m[0] for m in mails] == ["INTERVIEW_CANCELLED", "INTERVIEW_UPDATE_INTERVIEWER"]
    assert "bận" not in mails[0][2]  # lý do chỉ lưu nội bộ
    audit = await scalar(
        session_factory,
        "SELECT metadata FROM audit_events WHERE action='interview.cancelled'",
    )
    assert audit == {
        "interview_id": item["interview"],
        "changes": {"reason": "Người phỏng vấn bận"},
    }
    actor = await scalar(
        session_factory,
        "SELECT actor_id::text FROM audit_events WHERE action='application.status_changed'"
        " ORDER BY id DESC LIMIT 1",
    )
    assert actor == str(world["base"].hr_id)
    # Link cũ không dùng được nữa; sweep hủy sự kiện lịch.
    assert (await submit(api, item["token"], "ACCEPTED")).status_code == 422
    await CalendarCancellationSweep(session_factory, google).run()
    assert item["event"] in google.cancelled


async def test_cancelled_application_can_be_invited_again(world, api, google, session_factory):
    item = await managed(session_factory, world, google)
    await api(
        hr(world),
        "POST",
        f"/interviews/{item['interview']}/cancel",
        json={"reason": "Đổi người", "version": 1},
    )
    response = await api(
        hr(world),
        "POST",
        f"/applications/{item['application']}/invite",
        json={"start_at": NEW_START.isoformat(), "version": 2},
    )
    assert response.status_code == 200, response.text


@pytest.mark.parametrize("action", ["cancel", "reschedule"])
async def test_state_rules(world, api, google, session_factory, action):
    def body(version=1):
        if action == "cancel":
            return {"reason": "Lý do", "version": version}
        return {"start_at": NEW_START.isoformat(), "version": version}

    async def call(item, who=None, version=1):
        return await api(
            who or hr(world), "POST", f"/interviews/{item}/{action}", json=body(version)
        )

    # Đã bắt đầu (buổi của world), sai cặp trạng thái, đã hủy.
    started = await call(world["interview"])
    assert started.status_code == 409 and started.json()["error"]["code"] == "invalid_state"
    mismatch = await managed(session_factory, world, google, status="SCHEDULED")
    assert (await call(mismatch["interview"])).json()["error"]["code"] == "invalid_state"
    cancelled = await managed(
        session_factory,
        world,
        google,
        status="CANCELLED",
        app_status="INTERVIEW_DECLINED",
        start=CURRENT + timedelta(hours=2),
    )
    assert (await call(cancelled["interview"])).json()["error"]["code"] == "invalid_state"
    expired = await managed(
        session_factory,
        world,
        google,
        status="SCHEDULED",
        app_status="INTERVIEW_INVITED",
        start=CURRENT + timedelta(hours=4),
        link_expires=NOW - timedelta(minutes=1),
    )
    response = await call(expired["interview"])
    assert response.status_code == 409 and response.json()["error"]["code"] == "invitation_expired"

    item = await managed(session_factory, world, google, start=CURRENT + timedelta(days=3))
    stale = await call(item["interview"], version=7)
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "version_conflict"
    mine = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    assert (await call(item["interview"], who=mine)).status_code == 403
    admin = principal(uuid4(), account_type=AccountType.ADMIN)
    assert (await call(item["interview"], who=admin)).status_code == 403
    assert (await call(999999)).status_code == 404
    assert await outbox(session_factory) == []


async def test_unhandled_request_past_its_old_time_can_still_be_cancelled(
    world, api, google, session_factory
):
    item = await managed(
        session_factory,
        world,
        google,
        status="RESCHEDULE_REQUESTED",
        app_status="INTERVIEW_INVITED",
        start=NOW - timedelta(days=1),
        link_used=True,
    )
    response = await api(
        hr(world),
        "POST",
        f"/interviews/{item['interview']}/cancel",
        json={"reason": "Không xếp được", "version": 1},
    )
    assert response.status_code == 200, response.text


# ---- reschedule ------------------------------------------------------------------------


async def test_slots_for_the_same_interviewer(world, api, google, session_factory):
    item = await managed(session_factory, world, google)
    path = f"/interviews/{item['interview']}/slots"
    params = {"date_from": "2026-12-03", "date_to": "2026-12-03"}
    response = await api(hr(world), "GET", path, params=params)
    assert response.status_code == 200, response.text
    assert response.json()[0]["start_at"].startswith("2026-12-03T08:00:00")
    mine = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    assert (await api(mine, "GET", path, params=params)).status_code == 403


async def test_reschedule_confirmed_interview(world, api, google, session_factory, tokens):
    item = await managed(session_factory, world, google)

    response = await api(
        hr(world),
        "POST",
        f"/interviews/{item['interview']}/reschedule",
        json={"start_at": NEW_START.isoformat(), "version": 1},
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "interview_id": item["interview"],
        "interview_status": "SCHEDULED",
        "application_status": "INTERVIEW_INVITED",
        "application_version": 2,
    }
    async with session_factory() as session:
        row = (
            await session.execute(
                text(
                    "SELECT status::text, start_at, google_event_id, meet_link, reschedule_note"
                    " FROM interviews WHERE id=:i"
                ),
                {"i": item["interview"]},
            )
        ).one()
    assert row[0] == "SCHEDULED" and row[1] == NEW_START and row[4] is None
    assert row[2] != item["event"] and row[2] in google.events
    assert item["event"] in google.cancelled
    mails = await outbox(session_factory)
    assert [m[0] for m in mails] == ["INTERVIEW_RESCHEDULED", "INTERVIEW_UPDATE_INTERVIEWER"]
    assert "/r/" not in mails[0][2]  # link xác nhận là biến bí mật
    audit = await scalar(
        session_factory, "SELECT metadata FROM audit_events WHERE action='interview.rescheduled'"
    )
    assert audit["interview_id"] == item["interview"]
    assert set(audit["changes"]) == {"from", "to", "message"}
    assert audit["changes"]["message"] is False
    # Link cũ bị vô hiệu; link mới xác nhận được.
    assert (await submit(api, item["token"], "ACCEPTED")).status_code == 422
    accepted = await submit(api, tokens[-1], "ACCEPTED")
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["interview_status"] == "CONFIRMED"


async def test_reschedule_request_keeps_the_limit(world, api, google, session_factory, tokens):
    item = await managed(
        session_factory,
        world,
        google,
        status="RESCHEDULE_REQUESTED",
        app_status="INTERVIEW_INVITED",
        start=NOW - timedelta(hours=3),
        link_used=True,
    )
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE interviews SET reschedule_note='Chiều' WHERE id=:i"),
            {"i": item["interview"]},
        )
        for _ in range(2):  # đã xin đổi lịch hai lần (giới hạn mặc định)
            await record_event(
                session,
                AuditEventInput(
                    action=AuditAction.INTERVIEW_RESCHEDULE_REQUESTED,
                    outcome=AuditOutcome.SUCCESS,
                    target_type="application",
                    target_id=str(item["application"]),
                ),
            )

    response = await api(
        hr(world),
        "POST",
        f"/interviews/{item['interview']}/reschedule",
        json={"start_at": NEW_START.isoformat(), "version": 1},
    )

    assert response.status_code == 200, response.text
    assert (await submit(api, item["token"], "ACCEPTED")).status_code == 422
    view = await api(None, "POST", "/responses/resolve", json={"token": tokens[-1]})
    assert view.json()["can_reschedule"] is False
    assert "RESCHEDULE_REQUESTED" not in view.json()["allowed_actions"]


async def test_reschedule_rejects_bad_or_taken_slots(world, api, google, session_factory):
    item = await managed(session_factory, world, google)
    path = f"/interviews/{item['interview']}/reschedule"
    saturday = datetime(2026, 12, 5, 2, tzinfo=UTC)
    bad = await api(hr(world), "POST", path, json={"start_at": saturday.isoformat(), "version": 1})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "invalid_slot"
    await managed(session_factory, world, google, start=NEW_START)  # cùng người phỏng vấn
    taken = await api(
        hr(world), "POST", path, json={"start_at": NEW_START.isoformat(), "version": 1}
    )
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "slot_conflict"


async def test_google_failures(world, api, google, session_factory, monkeypatch):
    from app.modules.interviews import manage_service as interview_service

    item = await managed(session_factory, world, google)
    path = f"/interviews/{item['interview']}/reschedule"
    body = {"start_at": NEW_START.isoformat(), "version": 1}
    events_before = set(google.events)

    google.fail_create = True
    response = await api(hr(world), "POST", path, json=body)
    assert (
        response.status_code == 503 and response.json()["error"]["code"] == "calendar_unavailable"
    )
    google.fail_create = False

    # Lỗi sau khi đã tạo sự kiện mới: không lưu gì và hủy sự kiện mới.
    async def boom(*args, **kwargs):
        raise RuntimeError("audit down")

    original_record_event = interview_service.record_event
    monkeypatch.setattr(interview_service, "record_event", boom)
    with pytest.raises(RuntimeError):
        await api(hr(world), "POST", path, json=body)
    # Chỉ khôi phục record_event: monkeypatch.undo() còn gỡ cả đồng hồ cố định của world.
    monkeypatch.setattr(interview_service, "record_event", original_record_event)
    assert set(google.events) == events_before
    assert (
        await scalar(
            session_factory, "SELECT start_at FROM interviews WHERE id=:i", i=item["interview"]
        )
        == CURRENT
    )
    assert await outbox(session_factory) == []

    # Không hủy được sự kiện cũ sau khi lưu: vẫn thành công và nhắc HR sửa lịch.
    google.fail_cancel = True
    response = await api(hr(world), "POST", path, json=body)
    assert response.status_code == 200, response.text
    templates = [m[0] for m in await outbox(session_factory)]
    assert "CALENDAR_SYNC_REQUIRED_HR" in templates


# ---- races -----------------------------------------------------------------------------


@pytest.mark.parametrize("action", ["cancel", "reschedule"])
@pytest.mark.parametrize("winner", ["candidate_declined", "result_entered"])
async def test_hr_action_rechecks_after_waiting_for_the_lock(
    world, api, google, session_factory, action, winner
):
    item = await managed(session_factory, world, google)
    body = (
        {"reason": "Lý do", "version": 1}
        if action == "cancel"
        else {"start_at": NEW_START.isoformat(), "version": 1}
    )
    async with session_factory() as holder, holder.begin():
        await holder.execute(
            text("SELECT 1 FROM applications WHERE id=:a FOR UPDATE"), {"a": item["application"]}
        )
        task = asyncio.create_task(
            api(hr(world), "POST", f"/interviews/{item['interview']}/{action}", json=body)
        )
        await wait_for_lock_waiter(session_factory)
        if winner == "candidate_declined":
            await holder.execute(
                text("UPDATE interviews SET status='CANCELLED', decline_reason='Bận' WHERE id=:i"),
                {"i": item["interview"]},
            )
            await holder.execute(
                text("UPDATE applications SET status='INTERVIEW_DECLINED' WHERE id=:a"),
                {"a": item["application"]},
            )
        else:
            await holder.execute(
                text("UPDATE interviews SET status='COMPLETED' WHERE id=:i"),
                {"i": item["interview"]},
            )
            await holder.execute(
                text(
                    "INSERT INTO interview_results(interview_id,no_show,entered_by)"
                    " VALUES(:i,true,:u)"
                ),
                {"i": item["interview"], "u": world["interviewer"]},
            )
    response = await task
    assert response.status_code == 409, response.text
    assert await outbox(session_factory) == []
    assert item["event"] not in google.cancelled


# ---- Google: commit uncertain, compensation failure ------------------------------------


@pytest.fixture
def flaky_commit(monkeypatch):
    """The first commit raises; `committed` decides whether it really committed before failing."""
    from sqlalchemy.ext.asyncio import AsyncSession

    real = AsyncSession.commit
    state = {"armed": False, "committed": True}

    async def commit(self):
        if state["armed"]:
            state["armed"] = False
            if state["committed"]:
                await real(self)
            raise OSError("connection lost during commit")
        return await real(self)

    monkeypatch.setattr(AsyncSession, "commit", commit)
    return state


async def test_commit_reported_failed_but_saved_keeps_new_event_and_cancels_old(
    world, api, google, session_factory, flaky_commit
):
    item = await managed(session_factory, world, google)
    flaky_commit.update(armed=True, committed=True)

    response = await api(
        hr(world),
        "POST",
        f"/interviews/{item['interview']}/reschedule",
        json={"start_at": NEW_START.isoformat(), "version": 1},
    )

    assert response.status_code == 200, response.text
    new_event = await scalar(
        session_factory, "SELECT google_event_id FROM interviews WHERE id=:i", i=item["interview"]
    )
    assert new_event in google.events
    assert item["event"] in google.cancelled


async def test_commit_failed_and_not_saved_cancels_new_event(
    world, api, google, session_factory, flaky_commit
):
    item = await managed(session_factory, world, google)
    before = set(google.events)
    flaky_commit.update(armed=True, committed=False)

    with pytest.raises(OSError):
        await api(
            hr(world),
            "POST",
            f"/interviews/{item['interview']}/reschedule",
            json={"start_at": NEW_START.isoformat(), "version": 1},
        )

    assert set(google.events) == before
    assert item["event"] not in google.cancelled


async def test_failed_compensation_leaves_a_durable_reminder(
    world, api, google, session_factory, monkeypatch
):
    from app.modules.interviews import manage_service

    item = await managed(session_factory, world, google)
    before = set(google.events)

    async def boom(*args, **kwargs):
        raise RuntimeError("audit down")

    monkeypatch.setattr(manage_service, "record_event", boom)
    google.fail_cancel = True
    with pytest.raises(RuntimeError):
        await api(
            hr(world),
            "POST",
            f"/interviews/{item['interview']}/reschedule",
            json={"start_at": NEW_START.isoformat(), "version": 1},
        )

    [orphan] = set(google.events) - before
    mails = await outbox(session_factory)
    assert [m[0] for m in mails] == ["CALENDAR_SYNC_REQUIRED_HR"]
    assert orphan in mails[0][2]


# ---- more races ------------------------------------------------------------------------


async def test_two_interviews_competing_for_one_slot(world, api, google, session_factory):
    first = await managed(session_factory, world, google)
    second = await managed(session_factory, world, google, start=CURRENT + timedelta(hours=3))
    before = set(google.events)

    responses = await asyncio.gather(
        *(
            api(
                hr(world),
                "POST",
                f"/interviews/{item['interview']}/reschedule",
                json={"start_at": NEW_START.isoformat(), "version": 1},
            )
            for item in (first, second)
        )
    )

    assert sorted(r.status_code for r in responses) == [200, 409]
    [conflict] = [r for r in responses if r.status_code == 409]
    assert conflict.json()["error"]["code"] == "slot_conflict"
    # Chỉ còn đúng một sự kiện mới; sự kiện của bên thua đã được dọn.
    assert len(set(google.events) - before) == 1


async def test_link_expiring_while_hr_waits_is_rechecked(world, api, google, session_factory):
    item = await managed(
        session_factory, world, google, status="SCHEDULED", app_status="INTERVIEW_INVITED"
    )
    async with session_factory() as holder, holder.begin():
        await holder.execute(
            text("SELECT 1 FROM applications WHERE id=:a FOR UPDATE"), {"a": item["application"]}
        )
        task = asyncio.create_task(
            api(
                hr(world),
                "POST",
                f"/interviews/{item['interview']}/cancel",
                json={"reason": "Lý do", "version": 1},
            )
        )
        await wait_for_lock_waiter(session_factory)
        await holder.execute(
            text("UPDATE response_links SET expires_at=:at WHERE application_id=:a"),
            {"at": NOW - timedelta(minutes=1), "a": item["application"]},
        )
    response = await task
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "invitation_expired"


async def test_expired_invitation_hides_manage_actions(world, api, google, session_factory):
    item = await managed(
        session_factory,
        world,
        google,
        status="SCHEDULED",
        app_status="INTERVIEW_INVITED",
        link_expires=NOW - timedelta(minutes=1),
    )
    rows = {i["id"]: i for i in (await api(hr(world), "GET", "/interviews")).json()["items"]}
    assert rows[item["interview"]]["can_manage"] is False
    detail = await api(hr(world), "GET", f"/interviews/{item['interview']}")
    assert detail.json()["can_manage"] is False


async def test_legacy_reschedule_creates_real_meet_without_deleting_fake_id(
    world,
    api,
    google,
    session_factory,
):
    from app.integrations.google_workspace.client import CalendarEvent
    from app.modules.responses.calendar_sync import CalendarCancellationSweep

    item = await managed(session_factory, world, google)
    detail = (await api(hr(world), "GET", f"/interviews/{item['interview']}")).json()
    assert detail["calendar_provider"] == "fake" and detail["meet_link"] is None

    class RealGoogleStub(FakeGoogleWorkspace):
        provider, calendar_id = "google", "organizer@example.test"

        async def create_event(self, email, start, end, title, *, event_id):
            self.events[event_id] = (email, start, end)
            return CalendarEvent(
                event_id, "https://meet.google.com/new-real-room", self.provider, self.calendar_id
            )

    real = RealGoogleStub()
    api.google = real
    response = await api(
        hr(world),
        "POST",
        f"/interviews/{item['interview']}/reschedule",
        json={"start_at": NEW_START.isoformat(), "version": 1},
    )
    assert response.status_code == 200, response.text
    assert item["event"] not in real.cancelled
    detail = (await api(hr(world), "GET", f"/interviews/{item['interview']}")).json()
    assert detail["calendar_provider"] == "google"
    assert detail["meet_link"] == "https://meet.google.com/new-real-room"
    response = await api(
        hr(world),
        "POST",
        f"/interviews/{item['interview']}/cancel",
        json={"reason": "Cancelled", "version": 2},
    )
    assert response.status_code == 200, response.text
    assert await CalendarCancellationSweep(session_factory, real).run() == 1
    assert not real.events
    assert len(real.cancelled) == 1 and item["event"] not in real.cancelled
