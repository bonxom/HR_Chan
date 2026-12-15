# ruff: noqa: F811 - pytest fixtures imported from test_interview_manage
"""Reschedule assistant: suggestions from the candidate note, the HR view and the email."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from test_interview_manage import (  # noqa: F401 - fixtures
    CURRENT,
    NOW,
    Store,
    apply_cleanup,
    google,
    hr,
    managed,
    outbox,
    principal,
    world,
)

from app.core.security import get_current_principal
from app.integrations.google_workspace.client import FakeGoogleWorkspace  # noqa: F401
from app.integrations.llm.screening import ScreeningProviderError
from app.main import create_app
from app.modules.accounts.rules import AccountType, EmployeeRole
from app.modules.applications.screening_contracts import ReasonCode

pytestmark = pytest.mark.database
NOTE = "Nguyễn Văn Ứng Viên bận sáng thứ 5, rảnh chiều thứ 5 và thứ 6"
PARSE = {
    "windows": [
        {"date": "2026-12-03", "start": "08:00", "end": "12:00", "kind": "unavailable"},
        {"date": "2026-12-03", "start": "13:00", "end": "17:30", "kind": "available"},
        {"date": "2026-12-04", "start": "13:00", "end": "17:30", "kind": "available"},
        {"date": "2026-10-01", "start": "13:00", "end": "17:30", "kind": "available"},
    ],
    "summary": "Ứng viên rảnh chiều thứ Năm và thứ Sáu.",
    "message": "Cảm ơn bạn đã báo lịch, chúng tôi đã sắp xếp lại buổi phỏng vấn.",
}


class FakeLlm:
    model = "fake-reschedule-model"

    def __init__(self, answer=PARSE):
        self.answer = answer
        self.calls = []

    async def extract_reschedule(self, context, *, timeout=None):
        from app.integrations.llm.metering import current_ai_call_context

        assert current_ai_call_context().execution_source == "API"
        assert current_ai_call_context().actor_id is not None
        self.calls.append((context, timeout))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    async def aclose(self):
        pass


class Api:
    def __init__(self, settings, google, llm):
        self.settings, self.google, self.llm = settings, google, llm

    async def __call__(self, who, method, path, **kwargs):
        app = create_app(
            self.settings, storage=Store(), google_workspace=self.google, screening_llm=self.llm
        )
        app.dependency_overrides[get_current_principal] = lambda: who
        async with app.router.lifespan_context(app):
            async with AsyncClient(transport=ASGITransport(app), base_url="http://t") as client:
                return await client.request(method, "/api/v1" + path, **kwargs)


@pytest.fixture
def llm():
    return FakeLlm()


@pytest.fixture
def api(settings, google, llm):
    return Api(settings, google, llm)


@pytest.fixture
async def requested(world, google, session_factory):
    item = await managed(
        session_factory,
        world,
        google,
        status="RESCHEDULE_REQUESTED",
        app_status="INTERVIEW_INVITED",
        start=CURRENT,
        link_used=True,
    )
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE interviews SET reschedule_note=:n WHERE id=:i"),
            {"n": NOTE, "i": item["interview"]},
        )
    return item


def at(day, hour, minute=0):
    """Company time (UTC+7) as an aware ISO string accepted by the API."""
    return datetime(2026, 12, day, hour - 7, minute, tzinfo=UTC).isoformat()


def iso(value):
    """Any ISO timestamp from the API, normalized to UTC for comparison."""
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC).isoformat()


async def test_hr_gets_top_three_slots_inside_the_candidate_windows(
    world, api, llm, google, session_factory, requested
):
    # Người phỏng vấn đã có buổi khác 13:00–14:00 thứ Năm: không được gợi ý chồng lên.
    await managed(session_factory, world, google, start=datetime(2026, 12, 3, 6, tzinfo=UTC))
    path = f"/interviews/{requested['interview']}/reschedule-suggestions"

    response = await api(hr(world), "POST", path)

    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    body = response.json()
    assert body["note"] == NOTE
    assert body["summary"] == PARSE["summary"] and body["message"] == PARSE["message"]
    assert body["model"] == "fake-reschedule-model"
    assert [w["date"] for w in body["windows"]] == ["2026-12-03", "2026-12-03", "2026-12-04"]
    # Không chồng lên nhau, trải sang cả thứ Sáu thay vì dồn hết vào chiều thứ Năm.
    assert [iso(s["start_at"]) for s in body["slots"]] == [at(3, 14), at(3, 16), at(4, 13)]
    assert {s["match"] for s in body["slots"]} == {"preferred"}
    assert "chiều T5 03/12" in body["slots"][0]["reason"]

    context, timeout = llm.calls[0]
    assert timeout == 10
    assert "Nguyễn Văn Ứng Viên" not in json.dumps(context, ensure_ascii=False)
    assert context["today"] == "2026-11-30" and context["today_weekday"] == "T2"
    assert context["earliest_date"] == "2026-12-03"
    assert context["working_hours"] == {"start": "08:00", "end": "17:30"}


async def test_only_hr_and_only_pending_reschedule_requests(world, api, google, session_factory):
    other = await managed(session_factory, world, google)  # CONFIRMED, không xin đổi lịch
    path = f"/interviews/{other['interview']}/reschedule-suggestions"
    response = await api(hr(world), "POST", path)
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "not_reschedule_requested"

    interviewer = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    admin = principal(world["interviewer"], account_type=AccountType.ADMIN)
    for who in (interviewer, admin):
        assert (await api(who, "POST", path)).status_code == 403
    assert (
        await api(hr(world), "POST", "/interviews/999999/reschedule-suggestions")
    ).status_code == 404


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
        ({"windows": [], "summary": ""}, 502, "ai_invalid_output"),
    ],
)
async def test_provider_failures(world, settings, google, requested, answer, status, code):
    api = Api(settings, google, None if answer is None else FakeLlm(answer))
    response = await api(
        hr(world), "POST", f"/interviews/{requested['interview']}/reschedule-suggestions"
    )
    assert response.status_code == status
    assert response.json()["error"]["code"] == code


async def test_calendar_failure_is_503(world, api, google, requested):
    google.fail_busy = True
    response = await api(
        hr(world), "POST", f"/interviews/{requested['interview']}/reschedule-suggestions"
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "calendar_unavailable"


async def test_suggestions_are_rate_limited(world, api, llm, requested, monkeypatch):
    from app.modules.auth.rate_limits import LimitRule

    monkeypatch.setattr(
        "app.modules.interviews.reschedule_assist.SUGGEST_LIMIT",
        LimitRule(max_attempts=1, window_seconds=3600),
    )
    path = f"/interviews/{requested['interview']}/reschedule-suggestions"
    assert (await api(hr(world), "POST", path)).status_code == 200
    assert (await api(hr(world), "POST", path)).status_code == 429
    assert len(llm.calls) == 1


async def test_reschedule_view_lists_only_pending_requests(
    world, api, google, session_factory, requested
):
    await managed(session_factory, world, google, start=CURRENT + timedelta(hours=2))
    response = await api(hr(world), "GET", "/interviews", params={"view": "reschedule"})
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["items"]] == [requested["interview"]]


@pytest.mark.parametrize("message", ["Cảm ơn bạn, hẹn gặp bạn ở lịch mới.", None])
async def test_confirm_sends_the_hr_message_in_the_email(
    world, api, session_factory, requested, message
):
    body = {"start_at": at(3, 14), "version": 1}
    if message:
        body["message"] = message
    response = await api(
        hr(world), "POST", f"/interviews/{requested['interview']}/reschedule", json=body
    )
    assert response.status_code == 200, response.text

    mails = {code: text_body for code, _, text_body in await outbox(session_factory)}
    email = mails["INTERVIEW_RESCHEDULED"]
    if message:
        assert message in email
    else:
        assert "Cảm ơn bạn, hẹn gặp" not in email
    assert "{hr_message}" not in email


async def test_message_is_limited_to_500_characters(world, api, requested):
    body = {"start_at": at(3, 14), "version": 1, "message": "x" * 501}
    response = await api(
        hr(world), "POST", f"/interviews/{requested['interview']}/reschedule", json=body
    )
    assert response.status_code == 422


def test_now_is_monday_before_the_earliest_day():
    assert NOW.astimezone(UTC) < datetime(2026, 12, 3, tzinfo=UTC) - timedelta(days=1)


async def test_windows_far_ahead_still_get_preferred_slots(world, settings, google, requested):
    # Thứ Ba 15/12 nằm sau hàng chục giờ trống sớm hơn: vẫn phải gợi ý đúng khung ứng viên nêu.
    far = {
        "windows": [{"date": "2026-12-15", "start": "13:00", "end": "17:30", "kind": "available"}],
        "summary": "Ứng viên rảnh chiều thứ Ba 15/12.",
        "message": "Cảm ơn bạn đã báo lịch.",
    }
    api = Api(settings, google, FakeLlm(far))
    response = await api(
        hr(world), "POST", f"/interviews/{requested['interview']}/reschedule-suggestions"
    )
    assert response.status_code == 200, response.text
    slots = response.json()["slots"]
    assert [iso(s["start_at"]) for s in slots] == [at(15, 13), at(15, 15), at(15, 16, 30)]
    assert {s["match"] for s in slots} == {"preferred"}
