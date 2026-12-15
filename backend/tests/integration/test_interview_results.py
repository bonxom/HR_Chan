"""Interview schedule lists, assigned-candidate detail and result entry (round A)."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from apply_support import apply_cleanup, build_world, insert_account, insert_application
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.security import Principal, get_current_principal
from app.main import create_app
from app.modules.accounts.rules import AccountType, EmployeeRole
from app.modules.candidates.envelope import PendingContact, pack
from app.modules.notifications.seeds import seed_email_templates

__all__ = ["apply_cleanup"]
pytestmark = pytest.mark.database
NOW = datetime(2026, 11, 30, 4, tzinfo=UTC)  # 11:00 Monday, Asia/Ho_Chi_Minh


class Store:
    async def get(self, key):
        return pack(b"%PDF-interview", PendingContact("Test", "test@example.test", "0912345678"))


@pytest.fixture
async def world(apply_cleanup, session_factory, monkeypatch):
    monkeypatch.setattr("app.core.clock.utcnow", lambda: NOW)
    base = await build_world(session_factory)
    async with session_factory.begin() as session:
        interviewer = await insert_account(session, roles=["INTERVIEWER"])
        other = await insert_account(session, roles=["INTERVIEWER"])
        await session.execute(
            text("INSERT INTO job_interviewers(job_id,user_id) VALUES(:j,:u)"),
            {"j": base.job_id, "u": interviewer},
        )
        criteria = []
        for name, weight in (("Python", 60), ("SQL", 40)):
            criteria.append(
                await session.scalar(
                    text(
                        "INSERT INTO criteria(criteria_set_id,name,description,weight)"
                        " VALUES(:s,:n,:d,:w) RETURNING id"
                    ),
                    {"s": base.criteria_set_id, "n": name, "d": name, "w": weight},
                )
            )
        application = await insert_application(
            session,
            base.candidate_id,
            base.job_id,
            base.submission_id,
            status="INTERVIEW_CONFIRMED",
            criteria_set_id=base.criteria_set_id,
        )
        interview = await insert_interview(
            session, application, interviewer, base.hr_id, NOW - timedelta(hours=1)
        )
        await session.execute(
            text(
                "INSERT INTO system_settings(key,value,default_value,min_value,max_value)"
                " VALUES ('response_deadline_days',2,2,1,5) ON CONFLICT(key) DO NOTHING"
            )
        )
        await seed_email_templates(session)
    return dict(
        base=base,
        interviewer=interviewer,
        other=other,
        criteria=criteria,
        application=application,
        interview=interview,
    )


async def insert_interview(session, application, interviewer, creator, start, status="CONFIRMED"):
    return await session.scalar(
        text(
            "INSERT INTO interviews(application_id,interviewer_id,start_at,end_at,status,"
            "auto_scheduled,created_by,meet_link,reschedule_note) VALUES(:a,:i,:s,:e,"
            "CAST(:st AS interview_status),false,:c,'https://meet.example/x',"
            "CASE WHEN :st = 'RESCHEDULE_REQUESTED' THEN 'Xin đổi giờ' END) RETURNING id"
        ),
        {
            "a": application,
            "i": interviewer,
            "s": start,
            "e": start + timedelta(hours=1),
            "st": status,
            "c": creator,
        },
    )


def principal(account_id, *roles, account_type=AccountType.EMPLOYEE):
    return Principal(
        account_id=account_id,
        account_type=account_type,
        roles=tuple(roles),
        session_id=uuid4(),
        credential_version=1,
        session_absolute_expires_at=NOW + timedelta(hours=1),
    )


class Api:
    def __init__(self, settings):
        self.settings = settings

    async def __call__(self, who, method, path, **kwargs):
        app = create_app(self.settings, storage=Store())
        app.dependency_overrides[get_current_principal] = lambda: who
        async with app.router.lifespan_context(app):
            async with AsyncClient(transport=ASGITransport(app), base_url="http://t") as client:
                return await client.request(method, "/api/v1/interviews" + path, **kwargs)


@pytest.fixture
def api(settings):
    return Api(settings)


def scores(world, *values):
    return {str(cid): value for cid, value in zip(world["criteria"], values, strict=False)}


async def scalar(session_factory, sql, **params):
    async with session_factory() as session:
        return await session.scalar(text(sql), params)


async def wait_for_lock_waiter(session_factory, count=1):
    """Chờ tới khi có đủ `count` truy vấn khác đang đứng chờ khóa hàng."""
    for _ in range(200):
        waiting = await scalar(
            session_factory,
            "SELECT count(*) FROM pg_stat_activity"
            " WHERE wait_event_type='Lock' AND datname=current_database()",
        )
        if waiting >= count:
            return
        await asyncio.sleep(0.05)
    raise AssertionError("no transaction is waiting for a lock")


async def add_due_interview(session_factory, world):
    from apply_support import insert_candidate, insert_submission

    base = world["base"]
    async with session_factory.begin() as session:
        candidate = await insert_candidate(session, email=f"c-{uuid4().hex[:8]}@example.test")
        submission = await insert_submission(session, candidate)
        application = await insert_application(
            session, candidate, base.job_id, submission, status="INTERVIEW_CONFIRMED"
        )
        # Người phỏng vấn riêng để không trùng giờ với buổi trong world.
        interviewer = await insert_account(session, roles=["INTERVIEWER"])
        interview = await insert_interview(
            session, application, interviewer, base.hr_id, NOW - timedelta(minutes=5)
        )
    return application, interview


# ---- sweep -----------------------------------------------------------------------------


async def test_sweep_moves_only_due_confirmed_interviews(world, session_factory):
    from apply_support import insert_candidate, insert_submission

    from app.modules.interviews.service import advance_started_interviews

    base = world["base"]
    async with session_factory.begin() as session:
        candidate = await insert_candidate(session, email=f"c-{uuid4().hex[:8]}@example.test")
        submission = await insert_submission(session, candidate)
        future_app = await insert_application(
            session, candidate, base.job_id, submission, status="INTERVIEW_CONFIRMED"
        )
        await insert_interview(
            session, future_app, world["interviewer"], base.hr_id, NOW + timedelta(hours=2)
        )
    assert await advance_started_interviews(session_factory) == 1
    assert await advance_started_interviews(session_factory) == 0
    async with session_factory() as session:
        statuses = dict(
            (await session.execute(text("SELECT id, status::text FROM applications"))).all()
        )
    assert statuses[world["application"]] == "AWAITING_INTERVIEW_RESULT"
    assert statuses[future_app] == "INTERVIEW_CONFIRMED"


async def test_sweep_skips_locked_rows_and_reaches_later_ones(world, session_factory):
    from app.modules.interviews.service import advance_started_interviews

    _, locked_interview = await add_due_interview(session_factory, world)
    free_app, _ = await add_due_interview(session_factory, world)
    async with session_factory() as holder, holder.begin():
        # Hồ sơ đầu bị khóa ở hồ sơ, hồ sơ thứ hai bị khóa ở buổi phỏng vấn.
        await holder.execute(
            text("SELECT 1 FROM applications WHERE id=:a FOR UPDATE"),
            {"a": world["application"]},
        )
        await holder.execute(
            text("SELECT 1 FROM interviews WHERE id=:i FOR UPDATE"), {"i": locked_interview}
        )
        moved = await asyncio.wait_for(
            advance_started_interviews(session_factory, batch_size=1), timeout=5
        )
    assert moved == 1
    assert (
        await scalar(
            session_factory, "SELECT status::text FROM applications WHERE id=:a", a=free_app
        )
        == "AWAITING_INTERVIEW_RESULT"
    )
    assert await advance_started_interviews(session_factory, batch_size=1) == 2


async def test_sweep_rechecks_state_after_lock(world, session_factory, monkeypatch):
    from app.modules.interviews import repository
    from app.modules.interviews.service import advance_started_interviews

    real_ids = repository.due_interview_ids

    async def ids_then_result_entered(session, now, limit, after_id=0):
        ids = await real_ids(session, now, limit, after_id)
        if ids:
            # Kết quả được nhập giữa lúc sweep lấy danh sách và lúc khóa.
            async with session_factory.begin() as other:
                await other.execute(text("UPDATE applications SET status='INTERVIEW_FAILED'"))
        return ids

    monkeypatch.setattr(repository, "due_interview_ids", ids_then_result_entered)
    assert await advance_started_interviews(session_factory) == 0
    assert await scalar(session_factory, "SELECT status::text FROM applications") == (
        "INTERVIEW_FAILED"
    )


async def test_sweep_failure_on_one_row_rolls_it_back_and_continues(
    world, session_factory, monkeypatch
):
    from app.modules.interviews import repository
    from app.modules.interviews.service import advance_started_interviews

    later_app, _ = await add_due_interview(session_factory, world)
    real_lock = repository.lock_for_decision

    async def failing_lock(session, application_id, interview_id, **kwargs):
        application, interview = await real_lock(session, application_id, interview_id, **kwargs)
        if interview_id == world["interview"]:
            application.status = "AWAITING_INTERVIEW_RESULT"
            await session.flush()
            raise RuntimeError("boom")
        return application, interview

    monkeypatch.setattr(repository, "lock_for_decision", failing_lock)
    assert await advance_started_interviews(session_factory) == 1
    statuses = await scalar(
        session_factory,
        "SELECT json_object_agg(id, status::text || ':' || version) FROM applications",
    )
    assert statuses[str(world["application"])] == "INTERVIEW_CONFIRMED:1"
    assert statuses[str(later_app)].startswith("AWAITING_INTERVIEW_RESULT:")


# ---- lists, detail, CV -------------------------------------------------------------------


async def test_lists_scope_by_role_and_filter_dates(world, api):
    hr = principal(world["base"].hr_id, EmployeeRole.HR)
    mine = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    other = principal(world["other"], EmployeeRole.INTERVIEWER)

    response = await api(hr, "GET", "", params={"date_from": "2026-11-30", "date_to": "2026-11-30"})
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["items"]] == [world["interview"]]
    assert (await api(hr, "GET", "", params={"date_from": "2026-12-01"})).json()["total"] == 0
    assert (await api(hr, "GET", "", params={"status": "COMPLETED"})).json()["total"] == 0
    assert (await api(mine, "GET", "/mine")).json()["total"] == 1
    assert (await api(other, "GET", "/mine")).json()["total"] == 0
    assert (await api(mine, "GET", "")).status_code == 403
    admin = principal(uuid4(), account_type=AccountType.ADMIN)
    assert (await api(admin, "GET", "")).status_code == 403
    assert (await api(admin, "GET", "/mine")).status_code == 403


@pytest.mark.parametrize(
    ("start", "day"),
    [
        (datetime(2026, 11, 30, 16, 59, 59, tzinfo=UTC), "2026-11-30"),  # 23:59:59 giờ VN
        (datetime(2026, 11, 30, 17, tzinfo=UTC), "2026-12-01"),  # 00:00 giờ VN
    ],
)
async def test_date_filter_uses_company_midnight(world, api, session_factory, start, day):
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE interviews SET start_at=:s, end_at=:e"),
            {"s": start, "e": start + timedelta(hours=1)},
        )
    hr = principal(world["base"].hr_id, EmployeeRole.HR)
    for candidate_day in ("2026-11-30", "2026-12-01"):
        response = await api(
            hr, "GET", "", params={"date_from": candidate_day, "date_to": candidate_day}
        )
        assert response.json()["total"] == (1 if candidate_day == day else 0), candidate_day


async def add_interview(session_factory, world, start, status, app_status, no_show=False):
    from apply_support import insert_candidate, insert_submission

    base = world["base"]
    async with session_factory.begin() as session:
        candidate = await insert_candidate(session, email=f"c-{uuid4().hex[:8]}@example.test")
        submission = await insert_submission(session, candidate)
        application = await insert_application(
            session, candidate, base.job_id, submission, status=app_status
        )
        interviewer = await insert_account(session, roles=["INTERVIEWER"])
        interview = await insert_interview(
            session, application, interviewer, base.hr_id, start, status=status
        )
        if no_show:
            await session.execute(
                text(
                    "INSERT INTO interview_results(interview_id,no_show,entered_by)"
                    " VALUES(:i,true,:u)"
                ),
                {"i": interview, "u": interviewer},
            )
    return interview


async def test_views_split_upcoming_to_grade_and_graded(world, api, session_factory):
    ended_now = world["interview"]  # 10:00–11:00, kết thúc đúng lúc NOW
    ongoing = await add_interview(
        session_factory, world, NOW - timedelta(minutes=10), "CONFIRMED", "INTERVIEW_CONFIRMED"
    )
    starts_now = await add_interview(
        session_factory, world, NOW, "CONFIRMED", "AWAITING_INTERVIEW_RESULT"
    )
    invited = await add_interview(
        session_factory, world, NOW + timedelta(hours=1), "SCHEDULED", "INTERVIEW_INVITED"
    )
    reschedule = await add_interview(
        session_factory,
        world,
        NOW + timedelta(hours=2),
        "RESCHEDULE_REQUESTED",
        "INTERVIEW_INVITED",
    )
    late_unconfirmed = await add_interview(
        session_factory, world, NOW - timedelta(days=2), "SCHEDULED", "INTERVIEW_INVITED"
    )
    await add_interview(
        session_factory, world, NOW - timedelta(hours=3), "CANCELLED", "INTERVIEW_CONFIRMED"
    )
    confirmed_future = await add_interview(
        session_factory,
        world,
        NOW + timedelta(minutes=30),
        "CONFIRMED",
        "INTERVIEW_CONFIRMED",
    )
    stale_application = await add_interview(
        session_factory, world, NOW - timedelta(days=3), "CONFIRMED", "INTERVIEW_PASSED"
    )
    graded_late = await add_interview(
        session_factory, world, NOW - timedelta(days=5), "CONFIRMED", "AWAITING_INTERVIEW_RESULT"
    )
    no_show = await add_interview(
        session_factory,
        world,
        NOW - timedelta(days=1),
        "COMPLETED",
        "INTERVIEW_FAILED",
        no_show=True,
    )
    hr = principal(world["base"].hr_id, EmployeeRole.HR)

    async def ids(view, **params):
        response = await api(hr, "GET", "", params={"view": view, **params})
        assert response.status_code == 200, response.text
        return response.json()

    assert sorted(i["id"] for i in (await ids("upcoming"))["items"]) == sorted(
        [ongoing, starts_now, invited, reschedule, confirmed_future]
    )
    to_grade = await ids("to_grade")
    # Chấm muộn nhiều ngày vẫn được; chưa tới giờ hoặc hồ sơ không còn chờ kết quả thì không.
    assert sorted(i["id"] for i in to_grade["items"]) == sorted(
        [ended_now, ongoing, starts_now, graded_late]
    )
    assert stale_application not in [i["id"] for i in to_grade["items"]]
    assert not any(i["can_enter_result"] for i in to_grade["items"])  # HR thấy nhưng không chấm
    assert [i["id"] for i in (await ids("graded"))["items"]] == [no_show]
    assert (await ids("to_grade", page_size=1))["total"] == 4
    # Không có view: mọi buổi như trước (kể cả đã hủy và quá giờ chưa xác nhận).
    everything = (await api(hr, "GET", "")).json()
    assert everything["total"] == 11 and late_unconfirmed in [i["id"] for i in everything["items"]]
    assert (await api(hr, "GET", "", params={"view": "bogus"})).status_code == 422

    mine = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    assert (await api(mine, "GET", "/mine", params={"view": "to_grade"})).json()["total"] == 1
    assert (await api(mine, "GET", "/mine", params={"view": "upcoming"})).json()["total"] == 0


async def test_detail_and_cv_for_assigned_interviewer_and_hr(world, api, session_factory):
    path = f"/{world['interview']}"
    for who, can_enter in (
        (principal(world["interviewer"], EmployeeRole.INTERVIEWER), True),
        (principal(world["base"].hr_id, EmployeeRole.HR), False),  # HR chỉ xem
    ):
        response = await api(who, "GET", path)
        assert response.status_code == 200, response.text
        body = response.json()
        # Full criteria of the version even though AI produced no scores.
        assert [c["id"] for c in body["criteria"]] == world["criteria"]
        assert body["criteria"][0]["ai_score"] is None
        assert body["can_enter_result"] is can_enter and body["result"] is None
        cv = await api(who, "GET", path + "/cv")
        assert cv.status_code == 200 and cv.content == b"%PDF-interview"
    other = principal(world["other"], EmployeeRole.INTERVIEWER)
    assert (await api(other, "GET", path)).status_code == 403
    assert (await api(other, "GET", path + "/cv")).status_code == 403
    assert (await api(other, "GET", "/999999")).status_code == 404
    viewed = await scalar(
        session_factory, "SELECT count(*) FROM audit_events WHERE action='application.viewed'"
    )
    downloaded = await scalar(
        session_factory,
        "SELECT count(*) FROM audit_events WHERE action='application.cv_downloaded'",
    )
    assert viewed == 2 and downloaded == 2


# ---- result entry ------------------------------------------------------------------------


async def test_pass_completes_interview_without_email(world, api, session_factory):
    who = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    body = {"outcome": "PASS", "comment": "Tốt", "evaluation": scores(world, 4, 5)}

    response = await api(who, "POST", f"/{world['interview']}/result", json=body)

    assert response.status_code == 200, response.text
    assert response.json()["application_status"] == "INTERVIEW_PASSED"
    assert response.json()["result"]["outcome"] == "PASS"
    assert await scalar(session_factory, "SELECT status::text FROM interviews") == "COMPLETED"
    assert await scalar(session_factory, "SELECT count(*) FROM email_outbox") == 0
    actor = await scalar(
        session_factory,
        "SELECT actor_id::text FROM audit_events WHERE action='application.status_changed'"
        " ORDER BY id DESC LIMIT 1",
    )
    assert actor == str(world["interviewer"])
    metadata = await scalar(
        session_factory,
        "SELECT metadata FROM audit_events WHERE action='interview.result_entered'",
    )
    assert metadata == {"interview_id": world["interview"]}

    again = await api(who, "POST", f"/{world['interview']}/result", json=body)
    assert again.status_code == 409 and again.json()["error"]["code"] == "result_exists"


@pytest.mark.parametrize("outcome", ["FAIL", "NO_SHOW"])
@pytest.mark.parametrize("consent", [None, "active", "expired", "revoked"])
async def test_fail_and_no_show_send_the_right_thank_you(
    world, api, session_factory, consent, outcome
):
    if consent:
        expires = NOW - timedelta(days=1) if consent == "expired" else NOW + timedelta(days=300)
        revoked = NOW - timedelta(hours=1) if consent == "revoked" else None
        async with session_factory.begin() as session:
            await session.execute(
                text(
                    "INSERT INTO talent_pool_consents(candidate_id,source,policy_ver,"
                    "consented_at,expires_at,revoked_at) VALUES(:c,'NO_MATCH_SCREEN','v1',"
                    ":at,:exp,:rev)"
                ),
                {
                    "c": world["base"].candidate_id,
                    "at": NOW - timedelta(days=2),
                    "exp": expires,
                    "rev": revoked,
                },
            )
    who = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    body = {"outcome": outcome}
    if outcome == "FAIL":
        body["evaluation"] = scores(world, 2, 1)
    response = await api(who, "POST", f"/{world['interview']}/result", json=body)

    assert response.status_code == 200, response.text
    assert response.json()["application_status"] == "INTERVIEW_FAILED"
    assert response.json()["result"]["outcome"] == outcome
    stored = await scalar(session_factory, "SELECT evaluation FROM interview_results")
    assert stored == body.get("evaluation")
    assert (
        await scalar(session_factory, "SELECT template_code FROM email_outbox")
        == "REJECT_THANK_YOU"
    )
    links = await scalar(
        session_factory,
        "SELECT count(*) FROM response_links WHERE purpose='TALENT_POOL_CONSENT'",
    )
    assert links == 0


async def test_result_rules(world, api, session_factory):
    who = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    path = f"/{world['interview']}/result"
    for bad in (
        {"outcome": "FAIL", "evaluation": scores(world, 3)},  # missing criterion
        {"outcome": "FAIL", "evaluation": {**scores(world, 3, 3), "999999": 3}},
        {"outcome": "FAIL", "evaluation": scores(world, 3, 6)},
        {"outcome": "FAIL", "evaluation": scores(world, 3, 2.5)},
        {"outcome": "FAIL"},  # evaluation required for PASS/FAIL
        {"outcome": "NO_SHOW", "evaluation": scores(world, 3, 3)},
        {"outcome": "NO_SHOW", "evaluation": {}},
        {"outcome": "PASS", "evaluation": scores(world, 3, 3), "comment": "x" * 2001},
    ):
        response = await api(who, "POST", path, json=bad)
        assert response.status_code == 422, (bad, response.text)
    other = principal(world["other"], EmployeeRole.INTERVIEWER)
    assert (await api(other, "POST", path, json={"outcome": "NO_SHOW"})).status_code == 403
    admin = principal(uuid4(), account_type=AccountType.ADMIN)
    assert (await api(admin, "POST", path, json={"outcome": "NO_SHOW"})).status_code == 403
    assert await scalar(session_factory, "SELECT count(*) FROM interview_results") == 0


async def test_hr_cannot_enter_result_unless_assigned_interviewer(world, api, session_factory):
    path = f"/{world['interview']}/result"
    hr = principal(world["base"].hr_id, EmployeeRole.HR)
    hr_other = principal(world["other"], EmployeeRole.HR, EmployeeRole.INTERVIEWER)
    for who in (hr, hr_other):
        denied = await api(who, "POST", path, json={"outcome": "NO_SHOW"})
        assert denied.status_code == 403 and denied.json()["error"]["code"] == "forbidden"
        [item] = (await api(who, "GET", "", params={"view": "to_grade"})).json()["items"]
        assert item["can_enter_result"] is False
    assert await scalar(session_factory, "SELECT count(*) FROM interview_results") == 0

    # Người giữ cả hai vai trò vẫn chấm được buổi được giao cho chính mình.
    both = principal(world["interviewer"], EmployeeRole.HR, EmployeeRole.INTERVIEWER)
    [item] = (await api(both, "GET", "", params={"view": "to_grade"})).json()["items"]
    assert item["can_enter_result"] is True
    assert (await api(both, "POST", path, json={"outcome": "NO_SHOW"})).status_code == 200


async def test_result_before_start_and_after_status_change(world, api, session_factory):
    who = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    path = f"/{world['interview']}/result"
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE interviews SET start_at=:s, end_at=:e"),
            {"s": NOW + timedelta(hours=1), "e": NOW + timedelta(hours=2)},
        )
    early = await api(who, "POST", path, json={"outcome": "NO_SHOW"})
    assert early.status_code == 409 and early.json()["error"]["code"] == "interview_not_started"
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE interviews SET start_at=:s, end_at=:e, status='CANCELLED'"),
            {"s": NOW - timedelta(hours=1), "e": NOW},
        )
    cancelled = await api(who, "POST", path, json={"outcome": "NO_SHOW"})
    assert cancelled.status_code == 409 and cancelled.json()["error"]["code"] == "invalid_state"


async def test_result_rereads_after_waiting_for_lock(world, api, session_factory):
    who = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    async with session_factory() as holder, holder.begin():
        await holder.execute(
            text("SELECT 1 FROM applications WHERE id=:a FOR UPDATE"),
            {"a": world["application"]},
        )
        task = asyncio.create_task(
            api(who, "POST", f"/{world['interview']}/result", json={"outcome": "NO_SHOW"})
        )
        await wait_for_lock_waiter(session_factory)
        # Yêu cầu khác lưu kết quả trong lúc yêu cầu trên đang chờ khóa.
        await holder.execute(
            text(
                "INSERT INTO interview_results(interview_id,no_show,entered_by) VALUES(:i,true,:u)"
            ),
            {"i": world["interview"], "u": world["interviewer"]},
        )
        await holder.execute(text("UPDATE interviews SET status='COMPLETED'"))
    response = await task
    assert response.status_code == 409 and response.json()["error"]["code"] == "result_exists"
    assert await scalar(session_factory, "SELECT count(*) FROM interview_results") == 1
    assert await scalar(session_factory, "SELECT count(*) FROM email_outbox") == 0


async def test_two_concurrent_results_store_one_and_send_one_email(world, api, session_factory):
    mine = principal(world["interviewer"], EmployeeRole.INTERVIEWER)
    path = f"/{world['interview']}/result"
    async with session_factory() as holder, holder.begin():
        await holder.execute(
            text("SELECT 1 FROM applications WHERE id=:a FOR UPDATE"),
            {"a": world["application"]},
        )
        tasks = [
            asyncio.create_task(api(who, "POST", path, json={"outcome": "NO_SHOW"}))
            for who in (mine, mine)  # bấm gửi ở hai tab
        ]
        await wait_for_lock_waiter(session_factory, count=2)
    responses = await asyncio.gather(*tasks)
    assert sorted(r.status_code for r in responses) == [200, 409]
    [conflict] = [r for r in responses if r.status_code == 409]
    assert conflict.json()["error"]["code"] == "result_exists"
    assert await scalar(session_factory, "SELECT count(*) FROM interview_results") == 1
    assert await scalar(session_factory, "SELECT count(*) FROM email_outbox") == 1


async def test_sweep_skips_application_locked_by_result_entry(world, session_factory):
    from app.modules.interviews.service import advance_started_interviews

    async with session_factory() as holder, holder.begin():
        await holder.execute(
            text("SELECT 1 FROM applications WHERE id=:a FOR UPDATE"),
            {"a": world["application"]},
        )
        assert await asyncio.wait_for(advance_started_interviews(session_factory), 5) == 0
        await holder.execute(text("UPDATE applications SET status='INTERVIEW_FAILED'"))
    assert await advance_started_interviews(session_factory) == 0
    assert await scalar(session_factory, "SELECT status::text FROM applications") == (
        "INTERVIEW_FAILED"
    )


@pytest.mark.parametrize("failure", ["template", "outbox", "audit"])
async def test_failure_rolls_back_everything(world, api, session_factory, monkeypatch, failure):
    from app.modules.interviews import service as interview_service
    from app.modules.notifications.service import NotificationService, TemplateNotFoundError

    async def boom(*args, **kwargs):
        raise RuntimeError(failure)

    if failure == "template":
        async with session_factory.begin() as session:
            await session.execute(text("DELETE FROM email_templates WHERE code='REJECT_THANK_YOU'"))
        expected = TemplateNotFoundError
    elif failure == "outbox":
        monkeypatch.setattr(NotificationService, "enqueue", boom)
        expected = RuntimeError
    else:
        monkeypatch.setattr(interview_service, "record_event", boom)
        expected = RuntimeError
    audit_before = await scalar(session_factory, "SELECT count(*) FROM audit_events")
    version_before = await scalar(session_factory, "SELECT version FROM applications")
    who = principal(world["interviewer"], EmployeeRole.INTERVIEWER)

    with pytest.raises(expected):
        await api(who, "POST", f"/{world['interview']}/result", json={"outcome": "NO_SHOW"})

    assert await scalar(session_factory, "SELECT count(*) FROM interview_results") == 0
    assert await scalar(session_factory, "SELECT status::text FROM interviews") == "CONFIRMED"
    assert await scalar(session_factory, "SELECT status::text FROM applications") == (
        "INTERVIEW_CONFIRMED"
    )
    assert await scalar(session_factory, "SELECT version FROM applications") == version_before
    assert await scalar(session_factory, "SELECT count(*) FROM audit_events") == audit_before
    assert await scalar(session_factory, "SELECT count(*) FROM response_links") == 0
    assert await scalar(session_factory, "SELECT count(*) FROM email_outbox") == 0
