"""Admin provisions the trainee account (round C) and the full offer-to-login flow."""

from datetime import timedelta

import pytest
from apply_support import apply_cleanup, insert_account, outbox_rows
from test_probation_offer import (
    Api,
    app_state,
    count,
    offered,
    one,
    principal,
    respond,
)

from app.modules.accounts.rules import AccountType

__all__ = ["apply_cleanup"]
pytestmark = pytest.mark.database

PROVISIONING = "/api/v1/admin/trainee-provisioning"
COMPANY_EMAIL = "trainee.new@sis.hust.edu.vn"


@pytest.fixture
def api(settings):
    return Api(settings)


async def accepted(api, session_factory, email_outbox):
    world, token, start = await offered(api, session_factory, email_outbox)
    response = await respond(api, "submit", {"token": token, "action": "ACCEPTED"})
    assert response.status_code == 200, response.text
    await email_outbox.drain()  # Admin/HR notifications of the acceptance
    world["admin_principal"] = principal(world["admin"], account_type=AccountType.ADMIN)
    return world, start


async def provision(api, world, email=COMPANY_EMAIL, version=3, who=None):
    return await api(
        who or world["admin_principal"],
        "POST",
        f"{PROVISIONING}/{world['application']}",
        json={"company_email": email, "version": version},
    )


async def test_list_shows_only_provisioning_fields(
    api, apply_cleanup, session_factory, email_outbox
):
    world, start = await accepted(api, session_factory, email_outbox)
    response = await api(world["admin_principal"], "GET", PROVISIONING)
    assert response.status_code == 200, response.text
    [item] = response.json()["items"]
    assert set(item) == {
        "application_id",
        "version",
        "candidate_name",
        "job_title",
        "department",
        "start_date",
        "duration_days",
        "manager_name",
    }
    assert item["application_id"] == world["application"]
    assert item["start_date"] == start.isoformat()
    assert item["department"] == "Phòng Kỹ thuật"
    departments = await api(world["admin_principal"], "GET", "/api/v1/admin/departments")
    assert departments.status_code == 200
    assert {"id", "name"} == set(departments.json()["items"][0])


async def test_provision_creates_account_probation_emails_and_audit(
    api, apply_cleanup, session_factory, email_outbox
):
    world, start = await accepted(api, session_factory, email_outbox)
    response = await provision(api, world)
    assert response.status_code == 201, response.text
    assert response.json()["application_status"] == "ON_PROBATION"
    account = await one(
        session_factory,
        "SELECT id, full_name, account_type::text AS type, roles, status::text AS status,"
        " password_hash, department_id FROM accounts WHERE email=:e",
        e=COMPANY_EMAIL,
    )
    assert (account.type, account.roles, account.status) == (
        "EMPLOYEE",
        ["PROBATION"],
        "PENDING_SETUP",
    )
    assert account.password_hash is None
    assert account.full_name == "Nguyễn Văn Ứng Viên"
    assert account.department_id == world["department"]
    probation = await one(
        session_factory,
        "SELECT trainee_id, manager_id, department_id, start_date, end_date,"
        " status::text AS status FROM probations WHERE application_id=:a",
        a=world["application"],
    )
    assert probation.trainee_id == account.id
    assert probation.manager_id == world["manager"]
    assert probation.department_id == world["department"]
    assert probation.start_date == start
    # 60 ngày tính cả hai đầu: ngày cuối là start + 59.
    assert probation.end_date == start + timedelta(days=59)
    assert probation.status == "ONGOING"
    state = await app_state(session_factory, world["application"])
    assert (state.status, state.version) == ("ON_PROBATION", 4)
    [welcome] = await outbox_rows(session_factory, "TRAINEE_WELCOME")
    assert welcome.to_email == COMPANY_EMAIL
    assert "#token=" not in welcome.body
    notified = {row.user_id for row in await outbox_rows(session_factory, "TRAINEE_PROVISIONED")}
    assert notified == {world["hr"], world["manager"]}
    for action in ("account.created", "probation.provisioned"):
        assert (
            await count(
                session_factory,
                "SELECT count(*) FROM audit_events WHERE action=:a AND actor_id=:admin",
                a=action,
                admin=world["admin"],
            )
            == 1
        )
    delivered = await email_outbox.drain()
    welcome_mail = next(m for m in delivered if m.to == COMPANY_EMAIL)
    assert start.strftime("%d/%m/%Y") in welcome_mail.text_body
    assert "Trần Quản Lý" in welcome_mail.text_body
    assert "#token=" in welcome_mail.text_body
    assert "mật khẩu:" not in welcome_mail.text_body.lower()


async def test_provision_rejections(api, apply_cleanup, session_factory, email_outbox):
    world, _ = await accepted(api, session_factory, email_outbox)
    wrong_domain = await provision(api, world, email="trainee@gmail.com")
    assert wrong_domain.status_code == 422
    async with session_factory.begin() as session:
        await insert_account(session, email="taken@sis.hust.edu.vn")
    duplicate = await provision(api, world, email="taken@sis.hust.edu.vn")
    assert (duplicate.status_code, duplicate.json()["error"]["code"]) == (409, "duplicate_email")
    stale = await provision(api, world, version=1)
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "version_conflict")
    hr = await provision(api, world, who=principal(world["hr"], "HR"))
    assert hr.status_code == 403
    assert (await api(principal(world["hr"], "HR"), "GET", PROVISIONING)).status_code == 403
    assert await count(session_factory, "SELECT count(*) FROM probations") == 0
    assert (await provision(api, world)).status_code == 201
    again = await provision(api, world, email="other@sis.hust.edu.vn", version=4)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "invalid_state")


async def test_full_flow_offer_to_trainee_login(
    api, apply_cleanup, session_factory, settings, email_outbox, app_client
):
    from app.modules.accounts.service import complete_password_link

    world, _ = await accepted(api, session_factory, email_outbox)
    assert (await provision(api, world)).status_code == 201
    delivered = await email_outbox.drain()
    welcome = next(m for m in delivered if m.to == COMPANY_EMAIL)
    token = welcome.text_body.split("#token=")[1].split()[0]
    async with session_factory() as session:
        completed = await complete_password_link(
            session, token=token, new_password="trainee-password-value", settings=settings
        )
    assert completed.status.value == "ACTIVE"
    login = await app_client.post(
        "/api/v1/auth/login",
        json={"email": COMPANY_EMAIL, "password": "trainee-password-value"},
        headers={"Origin": "http://localhost:5173"},
    )
    assert login.status_code == 200, login.text
    assert login.json()["account"]["roles"] == ["PROBATION"]
    assert (
        await count(
            session_factory,
            "SELECT count(*) FROM probations p JOIN accounts a ON a.id=p.trainee_id"
            " WHERE a.email=:e AND a.status='ACTIVE'",
            e=COMPANY_EMAIL,
        )
        == 1
    )
