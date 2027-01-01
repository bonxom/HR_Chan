"""Probation round C: schema, send offer, candidate response and expiry."""

import json
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest
from apply_support import (
    apply_cleanup,
    insert_account,
    insert_application,
    insert_candidate,
    insert_department,
    insert_draft_job,
    insert_submission,
)
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_scoring_migration import upgrade

from app.modules.notifications.payloads import QUEUED_PREFIX

__all__ = ["apply_cleanup"]
pytestmark = pytest.mark.database


def downgrade(connection, first, last):
    from pathlib import Path

    from alembic.config import Config
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext
    from alembic.script import ScriptDirectory

    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[2] / "alembic"))
    scripts = ScriptDirectory.from_config(config)
    with Operations.context(MigrationContext.configure(connection)):
        for revision in scripts.iterate_revisions(first, last):
            if revision.revision != last:
                revision.module.downgrade()


async def test_schema_0016_probations_constraints_and_downgrade(db_engine):
    async with create_async_engine(db_engine.url, poolclass=NullPool).connect() as connection:
        schema = "probation_c_" + uuid4().hex
        await connection.execute(text(f"CREATE SCHEMA {schema}"))
        await connection.execute(text(f"SET LOCAL search_path = {schema}, public"))
        await connection.run_sync(upgrade, "base", "0016")
        department = await insert_department(connection)
        manager = await insert_account(connection, roles=["DEPT_MANAGER"])
        trainee = await insert_account(connection, roles=["PROBATION"], status="PENDING_SETUP")
        await connection.execute(
            text("UPDATE accounts SET department_id=:d WHERE id IN (:m,:t)"),
            {"d": department, "m": manager, "t": trainee},
        )
        job = await insert_draft_job(connection, created_by=manager)
        candidate = await insert_candidate(connection)
        submission = await insert_submission(connection, candidate)
        application = await insert_application(
            connection, candidate, job, submission, status="ON_PROBATION"
        )
        insert = text(
            "INSERT INTO probations (application_id, trainee_id, manager_id, department_id,"
            " start_date, end_date, status, concluded_by, concluded_at)"
            " VALUES (:a, :t, :m, :d, :s, :e, CAST(:st AS probation_status), :cb, :ca)"
        )
        good = {
            "a": application,
            "t": trainee,
            "m": manager,
            "d": department,
            "s": date(2026, 12, 14),
            "e": date(2027, 2, 12),
            "st": "ONGOING",
            "cb": None,
            "ca": None,
        }
        for bad in (
            {"e": date(2026, 12, 13)},  # end before start
            {"t": manager},  # trainee is the manager
            {"st": "PASSED", "cb": manager, "ca": None},  # concluded without time
            {"ca": datetime(2027, 2, 12, 3, tzinfo=UTC)},  # ONGOING with conclusion time
            {"st": "FAILED", "ca": datetime(2027, 2, 12, 3, tzinfo=UTC)},  # concluded without actor
        ):
            with pytest.raises(IntegrityError):
                async with connection.begin_nested():
                    await connection.execute(insert, {**good, **bad})
        await connection.execute(insert, good)
        with pytest.raises(IntegrityError):  # one probation per application
            async with connection.begin_nested():
                await connection.execute(insert, good)
        assert await connection.scalar(text("SELECT status::text FROM probations")) == "ONGOING"

        await connection.run_sync(downgrade, "0016", "0015")
        assert await connection.scalar(text(f"SELECT to_regclass('{schema}.probations')")) is None
        assert (
            await connection.scalar(text(f"SELECT to_regtype('{schema}.probation_status')")) is None
        )
        assert (
            await connection.scalar(
                text(
                    "SELECT count(*) FROM information_schema.columns WHERE table_schema=:s"
                    " AND table_name='accounts' AND column_name='department_id'"
                ),
                {"s": schema},
            )
            == 0
        )


# ---- send offer (HR) ---------------------------------------------------------------------

OFFERS = "/api/v1/applications"


def principal(account_id, *roles, account_type=None):
    from datetime import timedelta

    from app.core.security import Principal
    from app.modules.accounts.rules import AccountType

    return Principal(
        account_id=account_id,
        account_type=account_type or AccountType.EMPLOYEE,
        roles=tuple(roles),
        session_id=uuid4(),
        credential_version=1,
        session_absolute_expires_at=datetime.now(UTC) + timedelta(hours=1),
    )


class Store:
    async def get(self, key):
        from app.modules.candidates.envelope import PendingContact, pack

        return pack(b"%PDF-offer", PendingContact("Test", "test@example.test", "0912345678"))


class Api:
    def __init__(self, settings):
        self.settings = settings

    async def __call__(self, who, method, path, **kwargs):
        from httpx import ASGITransport, AsyncClient

        from app.core.security import get_current_principal
        from app.main import create_app

        app = create_app(self.settings, storage=Store())
        app.dependency_overrides[get_current_principal] = lambda: who
        async with app.router.lifespan_context(app):
            async with AsyncClient(transport=ASGITransport(app), base_url="http://t") as client:
                return await client.request(method, path, **kwargs)


@pytest.fixture
def api(settings):
    return Api(settings)


async def make_offer_world(session_factory, status="INTERVIEW_PASSED"):
    """HR, a DEPT_MANAGER of the job's department, one of another department, a candidate."""
    from apply_support import insert_criteria_set

    async with session_factory.begin() as session:
        hr = await insert_account(session, roles=["HR"])
        department = await insert_department(session, "Phòng Kỹ thuật")
        other_department = await insert_department(session, "Phòng Kinh doanh")
        manager = await insert_account(session, roles=["DEPT_MANAGER"])
        other_manager = await insert_account(session, roles=["DEPT_MANAGER"])
        await session.execute(
            text("UPDATE accounts SET full_name='Trần Quản Lý', department_id=:d WHERE id=:m"),
            {"d": department, "m": manager},
        )
        await session.execute(
            text("UPDATE accounts SET department_id=:d WHERE id=:m"),
            {"d": other_department, "m": other_manager},
        )
        interviewer = await insert_account(session, roles=["INTERVIEWER"])
        job = await insert_draft_job(session, created_by=hr, title="Lập trình viên Backend")
        await session.execute(
            text("UPDATE job_postings SET location='Tầng 5, Hà Nội' WHERE id=:j"), {"j": job}
        )
        criteria_set = await insert_criteria_set(session, job_id=job, created_by=hr)
        email = f"cand-{uuid4().hex[:8]}@example.test"
        candidate = await insert_candidate(session, email=email)
        submission = await insert_submission(session, candidate)
        application = await insert_application(
            session, candidate, job, submission, status=status, criteria_set_id=criteria_set
        )
    return dict(
        hr=hr,
        manager=manager,
        other_manager=other_manager,
        interviewer=interviewer,
        job=job,
        department=department,
        candidate_email=email,
        application=application,
    )


@pytest.fixture
async def offer_world(apply_cleanup, session_factory):
    return await make_offer_world(session_factory)


async def options(api, world, application=None):
    response = await api(
        principal(world["hr"], "HR"),
        "GET",
        f"{OFFERS}/{application or world['application']}/probation-offer/options",
    )
    assert response.status_code == 200, response.text
    return response.json()


def offer_body(world, opts, **overrides):
    body = {
        "start_date": opts["earliest_start_date"],
        "duration_days": 60,
        "location": "Tầng 5, Hà Nội",
        "manager_id": str(world["manager"]),
        "version": 1,
    }
    body.update(overrides)
    return body


async def send_offer(api, world, body, who=None, application=None):
    return await api(
        who or principal(world["hr"], "HR"),
        "POST",
        f"{OFFERS}/{application or world['application']}/probation-offer",
        json=body,
    )


async def one(session_factory, sql, **params):
    async with session_factory() as session:
        return (await session.execute(text(sql), params)).one_or_none()


async def count(session_factory, sql, **params):
    async with session_factory() as session:
        return await session.scalar(text(sql), params)


async def test_options_list_only_managers_of_the_job_department(api, offer_world):
    opts = await options(api, offer_world)
    assert [m["id"] for m in opts["managers"]] == [str(offer_world["manager"])]
    assert opts["managers"][0]["full_name"] == "Trần Quản Lý"
    assert opts["default_location"] == "Tầng 5, Hà Nội"
    earliest = date.fromisoformat(opts["earliest_start_date"])
    assert earliest > datetime.now(UTC).date()
    assert earliest.weekday() < 5


async def test_send_offer_creates_offer_link_email_and_audit(
    api, offer_world, session_factory, email_outbox
):
    from apply_support import outbox_rows

    opts = await options(api, offer_world)
    response = await send_offer(api, offer_world, offer_body(offer_world, opts))
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["application_status"] == "INTERVIEW_PASSED"
    assert data["version"] == 2
    assert data["offer"]["duration_days"] == 60
    offer = await one(
        session_factory,
        "SELECT id, start_date, duration_days, location, manager_id, created_by"
        " FROM probation_offers WHERE application_id=:a",
        a=offer_world["application"],
    )
    assert offer.start_date == date.fromisoformat(opts["earliest_start_date"])
    assert (offer.manager_id, offer.created_by) == (offer_world["manager"], offer_world["hr"])
    link = await one(
        session_factory,
        "SELECT purpose::text AS purpose, offer_id, expires_at FROM response_links"
        " WHERE application_id=:a",
        a=offer_world["application"],
    )
    assert (link.purpose, link.offer_id) == ("PROBATION_OFFER", offer.id)
    assert link.expires_at > datetime.now(UTC)
    rows = await outbox_rows(session_factory, "PROBATION_OFFER")
    assert [r.to_email for r in rows] == [offer_world["candidate_email"]]
    # The link stays encrypted while queued: only the redacted text is readable (the
    # ciphertext itself may contain "/r/" by chance, so it is not searched).
    assert rows[0].body.startswith(QUEUED_PREFIX)
    envelope = json.loads(rows[0].body.removeprefix(QUEUED_PREFIX))
    assert envelope["payload"]
    assert "/r/" not in json.dumps(envelope["redacted"], ensure_ascii=False)
    assert (
        await count(
            session_factory,
            "SELECT count(*) FROM audit_events WHERE action='probation.offer_sent'"
            " AND target_id=:a AND actor_id=:hr",
            a=str(offer_world["application"]),
            hr=offer_world["hr"],
        )
        == 1
    )
    [message] = await email_outbox.drain()
    start = offer.start_date.strftime("%d/%m/%Y")
    for expected in (start, "60 ngày", "Tầng 5, Hà Nội", "Trần Quản Lý", "/r/"):
        assert expected in message.text_body


async def test_send_offer_rejects_invalid_terms(api, offer_world, session_factory):
    from datetime import timedelta

    opts = await options(api, offer_world)
    earliest = date.fromisoformat(opts["earliest_start_date"])
    saturday = earliest + timedelta(days=(5 - earliest.weekday()) % 7)
    holiday = earliest + timedelta(days=7)  # same weekday, a week later
    async with session_factory.begin() as session:
        await session.execute(
            text("INSERT INTO holidays(holiday_date,name) VALUES(:d,'Nghỉ thử')"), {"d": holiday}
        )
    try:
        cases = [
            {"start_date": saturday.isoformat()},
            {"start_date": holiday.isoformat()},
            {"start_date": (earliest - timedelta(days=1)).isoformat()},
            {"duration_days": 0},
            {"duration_days": 181},
            {"location": "   "},
            {"location": "x" * 201},
            {"manager_id": str(offer_world["other_manager"])},
            {"manager_id": str(offer_world["hr"])},
            {"manager_id": str(uuid4())},
        ]
        for case in cases:
            response = await send_offer(api, offer_world, offer_body(offer_world, opts, **case))
            assert response.status_code == 422, (case, response.text)
    finally:
        async with session_factory.begin() as session:
            await session.execute(
                text("DELETE FROM holidays WHERE holiday_date=:d"), {"d": holiday}
            )
    assert await count(session_factory, "SELECT count(*) FROM probation_offers") == 0
    assert await count(session_factory, "SELECT count(*) FROM email_outbox") == 0


async def test_send_offer_conflicts(api, offer_world, session_factory):
    opts = await options(api, offer_world)
    stale = await send_offer(api, offer_world, offer_body(offer_world, opts, version=7))
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "version_conflict")
    assert (await send_offer(api, offer_world, offer_body(offer_world, opts))).status_code == 201
    again = await send_offer(api, offer_world, offer_body(offer_world, opts, version=2))
    assert (again.status_code, again.json()["error"]["code"]) == (409, "offer_exists")
    other = await make_offer_world(session_factory, status="PENDING_HR_REVIEW")
    wrong = await send_offer(api, other, offer_body(other, opts))
    assert (wrong.status_code, wrong.json()["error"]["code"]) == (409, "invalid_state")
    missing = await send_offer(api, offer_world, offer_body(offer_world, opts), application=10**12)
    assert missing.status_code == 404


async def test_send_offer_is_hr_only(api, offer_world):
    from app.modules.accounts.rules import AccountType

    opts = await options(api, offer_world)
    for who in (
        principal(offer_world["interviewer"], "INTERVIEWER"),
        principal(offer_world["manager"], "DEPT_MANAGER"),
        principal(uuid4(), account_type=AccountType.ADMIN),
    ):
        assert (
            await send_offer(api, offer_world, offer_body(offer_world, opts), who)
        ).status_code == 403
        path = f"{OFFERS}/{offer_world['application']}/probation-offer/options"
        assert (await api(who, "GET", path)).status_code == 403


async def test_application_detail_shows_offer(api, offer_world):
    path = f"{OFFERS}/{offer_world['application']}"
    hr = principal(offer_world["hr"], "HR")
    before = await api(hr, "GET", path)
    assert before.status_code == 200, before.text
    assert before.json()["probation_offer"] is None
    opts = await options(api, offer_world)
    await send_offer(api, offer_world, offer_body(offer_world, opts))
    shown = (await api(hr, "GET", path)).json()["probation_offer"]
    assert shown["start_date"] == opts["earliest_start_date"]
    assert shown["manager_name"] == "Trần Quản Lý"
    assert shown["response_state"] == "PENDING"


# ---- candidate response and expiry ------------------------------------------------------

RESPONSES = "/api/v1/responses"


async def offered(api, session_factory, email_outbox, *, with_admin=True):
    """World with a sent offer; returns (world, token, offer start date)."""
    import re

    world = await make_offer_world(session_factory)
    if with_admin:
        async with session_factory.begin() as session:
            world["admin"] = await insert_account(session, roles=[], account_type="ADMIN")
    opts = await options(api, world)
    sent = await send_offer(api, world, offer_body(world, opts))
    assert sent.status_code == 201, sent.text
    [message] = await email_outbox.drain()
    token = re.search(r"/r/([\w-]+)", message.text_body).group(1)
    return world, token, date.fromisoformat(opts["earliest_start_date"])


async def respond(api, path, body):
    return await api(None, "POST", f"{RESPONSES}/{path}", json=body)


async def app_state(session_factory, application):
    return await one(
        session_factory,
        "SELECT status::text AS status, version FROM applications WHERE id=:a",
        a=application,
    )


async def test_resolve_shows_offer_terms(api, apply_cleanup, session_factory, email_outbox):
    world, token, start = await offered(api, session_factory, email_outbox)
    view = (await respond(api, "resolve", {"token": token})).json()
    assert view["purpose"] == "PROBATION_OFFER"
    assert view["job_title"] == "Lập trình viên Backend"
    assert view["start_date"] == start.isoformat()
    assert view["duration_days"] == 60
    assert view["location"] == "Tầng 5, Hà Nội"
    assert view["manager_name"] == "Trần Quản Lý"
    assert view["allowed_actions"] == ["ACCEPTED", "DECLINED"]


async def test_accept_moves_to_awaiting_account_and_notifies_admin_and_hr(
    api, apply_cleanup, session_factory, email_outbox
):
    from apply_support import outbox_rows

    world, token, start = await offered(api, session_factory, email_outbox)
    response = await respond(api, "submit", {"token": token, "action": "ACCEPTED"})
    assert response.status_code == 200, response.text
    assert response.json()["application_status"] == "AWAITING_ACCOUNT"
    state = await app_state(session_factory, world["application"])
    assert (state.status, state.version) == ("AWAITING_ACCOUNT", 3)
    [admin_mail] = await outbox_rows(session_factory, "PROBATION_ACCEPTED_ADMIN")
    assert admin_mail.user_id == world["admin"]
    assert start.strftime("%d/%m/%Y") in admin_mail.body
    assert "Phòng Kỹ thuật" in admin_mail.body
    assert "điểm" not in admin_mail.body.lower()
    hr_rows = await outbox_rows(session_factory, "PROBATION_RESPONSE_HR")
    assert [row.user_id for row in hr_rows] == [world["hr"]]
    assert "ACCEPTED" in hr_rows[0].body
    assert (
        await count(
            session_factory,
            "SELECT count(*) FROM audit_events WHERE action='probation.offer_accepted'",
        )
        == 1
    )
    # Link is single-use: the page shows the receipt, a second submit is refused.
    receipt = (await respond(api, "resolve", {"token": token})).json()
    assert (receipt["completed"], receipt["outcome"]) == (True, "ACCEPTED")
    again = await respond(api, "submit", {"token": token, "action": "DECLINED"})
    assert again.status_code == 422


async def test_demo_accept_concurrently_provisions_once(
    api, apply_cleanup, session_factory, email_outbox
):
    import asyncio

    from apply_support import outbox_rows

    world, token, _ = await offered(api, session_factory, email_outbox)
    api.settings.company_email_base = "company@gmail.com"
    api.settings.email_provisioning_mode = "gmail-alias"
    payload = {"token": token, "action": "ACCEPTED"}
    replies = await asyncio.gather(respond(api, "submit", payload), respond(api, "submit", payload))
    assert sorted(reply.status_code for reply in replies) == [200, 422]
    assert (await app_state(session_factory, world["application"])).status == "ON_PROBATION"
    row = await one(
        session_factory,
        "SELECT a.email, a.status, a.password_hash, p.manager_id, p.department_id "
        "FROM probations p JOIN accounts a ON a.id=p.trainee_id WHERE p.application_id=:a",
        a=world["application"],
    )
    assert row.email.startswith("company+nv") and row.email.endswith("@gmail.com")
    assert row.status == "PENDING_SETUP" and row.password_hash is None
    assert (row.manager_id, row.department_id) == (world["manager"], world["department"])
    [mail] = await outbox_rows(session_factory, "TRAINEE_ALIAS_CREATED")
    assert mail.to_email == world["candidate_email"]
    assert row.email in mail.body and "/forgot-password" in mail.body


async def test_demo_alias_allocator_parallel_transactions(session_factory, settings):
    import asyncio

    from app.modules.probation.provisioning_service import allocate_trainee_alias

    settings.company_email_base = "company@gmail.com"
    settings.email_provisioning_mode = "gmail-alias"

    async def allocate():
        async with session_factory.begin() as session:
            return await allocate_trainee_alias(session, settings)

    results = await asyncio.gather(*(allocate() for _ in range(8)))
    assert len(set(results)) == len(results)


@pytest.mark.parametrize("note", ["  Đã nhận việc khác  ", None])
async def test_decline_records_optional_reason(
    api, apply_cleanup, session_factory, email_outbox, note
):
    from apply_support import outbox_rows

    world, token, _ = await offered(api, session_factory, email_outbox)
    body = {"token": token, "action": "DECLINED"}
    if note is not None:
        body["note"] = note
    response = await respond(api, "submit", body)
    assert response.status_code == 200, response.text
    assert (await app_state(session_factory, world["application"])).status == "PROBATION_DECLINED"
    reason = await count(
        session_factory,
        "SELECT decline_reason FROM probation_offers WHERE application_id=:a",
        a=world["application"],
    )
    assert reason == (note.strip() if note else None)
    assert len(await outbox_rows(session_factory, "PROBATION_RESPONSE_HR")) == 1
    assert await outbox_rows(session_factory, "PROBATION_ACCEPTED_ADMIN") == []


async def test_decline_reason_over_500_is_rejected(
    api, apply_cleanup, session_factory, email_outbox
):
    world, token, _ = await offered(api, session_factory, email_outbox)
    response = await respond(
        api, "submit", {"token": token, "action": "DECLINED", "note": "x" * 501}
    )
    assert response.status_code == 422
    assert (await app_state(session_factory, world["application"])).status == "INTERVIEW_PASSED"


async def test_expired_and_invalidated_links_are_blocked(
    api, apply_cleanup, session_factory, email_outbox
):
    world, token, _ = await offered(api, session_factory, email_outbox)
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "UPDATE response_links SET created_at=clock_timestamp()-interval '3 days',"
                " expires_at=clock_timestamp()-interval '1 second'"
            )
        )
    for path, body in (
        ("resolve", {"token": token}),
        ("submit", {"token": token, "action": "ACCEPTED"}),
    ):
        assert (await respond(api, path, body)).status_code == 422
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "UPDATE response_links SET expires_at=clock_timestamp()+interval '1 day',"
                " invalidated_at=clock_timestamp()"
            )
        )
    assert (await respond(api, "submit", {"token": token, "action": "ACCEPTED"})).status_code == 422
    assert (await app_state(session_factory, world["application"])).status == "INTERVIEW_PASSED"


async def expire_links(session_factory):
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "UPDATE response_links SET created_at=clock_timestamp()-interval '3 days',"
                " expires_at=clock_timestamp()-interval '1 second'"
            )
        )


async def test_sweep_declines_expired_offer_and_notifies(
    api, apply_cleanup, session_factory, settings, email_outbox
):
    from apply_support import outbox_rows

    from app.modules.responses.expiry import expire_response_links

    world, token, _ = await offered(api, session_factory, email_outbox)
    await expire_links(session_factory)
    assert await expire_response_links(session_factory, settings) == 1
    assert (await app_state(session_factory, world["application"])).status == "PROBATION_DECLINED"
    assert (
        await count(session_factory, "SELECT decline_reason FROM probation_offers")
        == "Không phản hồi trong thời hạn"
    )
    assert await count(session_factory, "SELECT outcome::text FROM response_links") == "EXPIRED"
    [candidate_mail] = await outbox_rows(session_factory, "RESPONSE_EXPIRED_CANDIDATE")
    assert candidate_mail.to_email == world["candidate_email"]
    assert "Lời mời thử việc" in candidate_mail.body
    assert len(await outbox_rows(session_factory, "RESPONSE_EXPIRED_HR")) == 1
    assert await expire_response_links(session_factory, settings) == 0


async def test_sweep_leaves_invalidated_offer_link(
    api, apply_cleanup, session_factory, settings, email_outbox
):
    from app.modules.responses.expiry import expire_response_links

    world, _, _ = await offered(api, session_factory, email_outbox)
    await expire_links(session_factory)
    async with session_factory.begin() as session:
        await session.execute(text("UPDATE response_links SET invalidated_at=clock_timestamp()"))
    assert await expire_response_links(session_factory, settings) == 0
    assert (await app_state(session_factory, world["application"])).status == "INTERVIEW_PASSED"


async def test_sweep_skips_offer_locked_by_a_response(
    api, apply_cleanup, session_factory, settings, email_outbox
):
    from app.modules.responses.expiry import expire_response_links

    world, _, _ = await offered(api, session_factory, email_outbox)
    await expire_links(session_factory)
    async with session_factory() as holder, holder.begin():
        await holder.execute(
            text("SELECT id FROM applications WHERE id=:a FOR UPDATE"), {"a": world["application"]}
        )
        assert await expire_response_links(session_factory, settings) == 0
    assert await expire_response_links(session_factory, settings) == 1
    assert (await app_state(session_factory, world["application"])).status == "PROBATION_DECLINED"
