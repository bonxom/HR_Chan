"""Probation round D2: accounts after the conclusion (BR44) and the BR30 role guard."""

import pytest
from apply_support import apply_cleanup, insert_account
from sqlalchemy import text
from test_probation_offer import principal
from test_probation_tasks import Api, make_world

from app.modules.accounts.rules import AccountType

__all__ = ["apply_cleanup"]
pytestmark = pytest.mark.database

PENDING = "/api/v1/admin/probation-accounts"
ACCOUNTS = "/api/v1/accounts"


@pytest.fixture
def api(settings):
    return Api(settings)


async def add_admin(session_factory):
    async with session_factory.begin() as session:
        admin = await insert_account(session, roles=[], account_type="ADMIN")
    return principal(admin, account_type=AccountType.ADMIN)


async def account_row(session_factory, account_id):
    async with session_factory() as session:
        return (
            await session.execute(
                text("SELECT roles, status::text AS status FROM accounts WHERE id=:a"),
                {"a": account_id},
            )
        ).one()


async def audit_rows(session_factory, action, target):
    async with session_factory() as session:
        return list(
            (
                await session.execute(
                    text(
                        "SELECT actor_id, metadata FROM audit_events"
                        " WHERE action=:a AND target_id=:t"
                    ),
                    {"a": action, "t": str(target)},
                )
            ).all()
        )


async def worlds(session_factory):
    passed = await make_world(session_factory, status="PASSED")
    failed = await make_world(session_factory, status="FAILED")
    ongoing = await make_world(session_factory)
    return passed, failed, ongoing


async def test_list_shows_only_passed_unprocessed_trainees(api, apply_cleanup, session_factory):
    admin = await add_admin(session_factory)
    passed, failed, ongoing = await worlds(session_factory)
    response = await api(admin, "GET", PENDING)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "private, no-store"
    [item] = response.json()["items"]
    assert item["account_id"] == str(passed["trainee"])
    assert set(item) == {
        "account_id",
        "full_name",
        "email",
        "job_title",
        "department_name",
        "end_date",
        "concluded_at",
    }
    assert (item["full_name"], item["email"]) == ("Lê Thử Việc", passed["trainee_email"])
    assert item["end_date"] == passed["end_date"].isoformat()

    # A locked PASSED trainee is no longer pending.
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE accounts SET status='LOCKED' WHERE id=:a"), {"a": passed["trainee"]}
        )
    assert (await api(admin, "GET", PENDING)).json()["items"] == []


async def test_assign_roles_replaces_probation_role(api, apply_cleanup, session_factory):
    admin = await add_admin(session_factory)
    passed, failed, ongoing = await worlds(session_factory)
    path = f"{PENDING}/{passed['trainee']}/roles"
    for invalid in ([], ["PROBATION"], ["UNKNOWN"], ["HR", "HR"]):
        rejected = await api(admin, "POST", path, json={"roles": invalid})
        assert rejected.status_code == 422, invalid

    done = await api(admin, "POST", path, json={"roles": ["INTERVIEWER", "DEPT_MANAGER"]})
    assert done.status_code == 200, done.text
    assert done.json()["roles"] == ["INTERVIEWER", "DEPT_MANAGER"]
    row = await account_row(session_factory, passed["trainee"])
    assert (row.roles, row.status) == (["INTERVIEWER", "DEPT_MANAGER"], "ACTIVE")
    [event] = await audit_rows(session_factory, "account.roles_replaced", passed["trainee"])
    assert event.actor_id == admin.account_id
    assert event.metadata["previous_roles"] == ["PROBATION"]
    assert (await api(admin, "GET", PENDING)).json()["items"] == []
    # Processed, FAILED and ONGOING trainees are not pending.
    for world in (passed, failed, ongoing):
        again = await api(
            admin, "POST", f"{PENDING}/{world['trainee']}/roles", json={"roles": ["HR"]}
        )
        assert again.status_code == 404


async def test_lock_with_completion_reason(api, apply_cleanup, session_factory):
    admin = await add_admin(session_factory)
    passed, failed, ongoing = await worlds(session_factory)
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "INSERT INTO auth_sessions (id, account_id, credential_version, created_at,"
                " last_activity_at, absolute_expires_at) VALUES (gen_random_uuid(), :a, 1, now(),"
                " now(),"
                " now() + interval '1 day')"
            ),
            {"a": passed["trainee"]},
        )
    done = await api(admin, "POST", f"{PENDING}/{passed['trainee']}/lock")
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "LOCKED"
    row = await account_row(session_factory, passed["trainee"])
    assert (row.roles, row.status) == (["PROBATION"], "LOCKED")
    [event] = await audit_rows(session_factory, "account.locked", passed["trainee"])
    assert event.metadata["reason"] == "Hoàn thành thử việc"
    async with session_factory() as session:
        live = await session.scalar(
            text("SELECT count(*) FROM auth_sessions WHERE account_id=:a AND revoked_at IS NULL"),
            {"a": passed["trainee"]},
        )
    assert live == 0
    for world in (passed, failed, ongoing):
        assert (await api(admin, "POST", f"{PENDING}/{world['trainee']}/lock")).status_code == 404


async def test_only_admin_reaches_the_pending_page(api, apply_cleanup, session_factory):
    await add_admin(session_factory)
    passed = await make_world(session_factory, status="PASSED")
    for who in (
        principal(passed["hr"], "HR"),
        principal(passed["manager"], "DEPT_MANAGER"),
        principal(passed["trainee"], "PROBATION"),
    ):
        assert (await api(who, "GET", PENDING)).status_code == 403
        assert (
            await api(who, "POST", f"{PENDING}/{passed['trainee']}/roles", json={"roles": ["HR"]})
        ).status_code == 403
        assert (await api(who, "POST", f"{PENDING}/{passed['trainee']}/lock")).status_code == 403


async def test_generic_role_change_refuses_probation_role(api, apply_cleanup, session_factory):
    admin = await add_admin(session_factory)
    passed = await make_world(session_factory, status="PASSED")
    trainee = await api(
        admin, "PUT", f"{ACCOUNTS}/{passed['trainee']}/roles", json={"roles": ["HR"]}
    )
    assert (trainee.status_code, trainee.json()["error"]["code"]) == (409, "probation_role_managed")
    grant = await api(
        admin, "PUT", f"{ACCOUNTS}/{passed['hr']}/roles", json={"roles": ["PROBATION"]}
    )
    assert (grant.status_code, grant.json()["error"]["code"]) == (409, "probation_role_managed")
    ordinary = await api(
        admin, "PUT", f"{ACCOUNTS}/{passed['hr']}/roles", json={"roles": ["HR", "INTERVIEWER"]}
    )
    assert ordinary.status_code == 200, ordinary.text
    assert (await account_row(session_factory, passed["trainee"])).roles == ["PROBATION"]


async def lock_directly(session_factory, account_id):
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE accounts SET status='LOCKED' WHERE id=:a"), {"a": account_id}
        )


async def test_unlock_refuses_trainee_with_recorded_conclusion(api, apply_cleanup, session_factory):
    """UC5.05: a probation account whose period has a conclusion stays locked."""
    admin = await add_admin(session_factory)
    passed, failed, ongoing = await worlds(session_factory)
    for world in (passed, failed):
        await lock_directly(session_factory, world["trainee"])
        refused = await api(admin, "POST", f"{ACCOUNTS}/{world['trainee']}/unlock")
        assert (refused.status_code, refused.json()["error"]["code"]) == (
            409,
            "probation_concluded",
        )
        row = await account_row(session_factory, world["trainee"])
        assert (row.roles, row.status) == (["PROBATION"], "LOCKED")
        assert await audit_rows(session_factory, "account.unlocked", world["trainee"]) == []

    # Probation still running: the ordinary unlock applies.
    await lock_directly(session_factory, ongoing["trainee"])
    reopened = await api(admin, "POST", f"{ACCOUNTS}/{ongoing['trainee']}/unlock")
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["account"]["status"] == "PASSWORD_RESET_REQUIRED"


async def test_unlock_allows_former_trainee_with_official_roles(
    api, apply_cleanup, session_factory
):
    admin = await add_admin(session_factory)
    passed = await make_world(session_factory, status="PASSED")
    assigned = await api(
        admin, "POST", f"{PENDING}/{passed['trainee']}/roles", json={"roles": ["INTERVIEWER"]}
    )
    assert assigned.status_code == 200, assigned.text
    await lock_directly(session_factory, passed["trainee"])
    reopened = await api(admin, "POST", f"{ACCOUNTS}/{passed['trainee']}/unlock")
    assert reopened.status_code == 200, reopened.text
    assert reopened.json()["account"]["status"] == "PASSWORD_RESET_REQUIRED"
