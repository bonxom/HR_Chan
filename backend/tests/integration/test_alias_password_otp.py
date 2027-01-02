import re
from datetime import timedelta

import pytest
from pydantic import SecretStr
from sqlalchemy import select

from app.core import clock
from app.core.otp.models import OtpCode, OtpPurpose
from app.modules.accounts.models import Account
from app.modules.accounts.rules import AccountStatus, AccountType

pytestmark = pytest.mark.database
ORIGIN = {"Origin": "http://localhost:5173"}
AUTH = "/api/v1/auth"


@pytest.fixture
async def aliases(clean_database, settings, session_factory):
    settings.email_provisioning_mode = "gmail-alias"
    settings.email_provider = "smtp"
    settings.smtp_host = "localhost"
    settings.company_email_base = "company@gmail.com"
    settings.otp_secret = SecretStr("password-recovery-test-secret-1234567890")
    addresses = [f"company+nv{n:03d}@gmail.com" for n in (1, 2)]
    async with session_factory.begin() as session:
        for email in addresses:
            session.add(
                Account(
                    email=email,
                    full_name="Trainee",
                    account_type=AccountType.EMPLOYEE,
                    roles=["PROBATION"],
                    status=AccountStatus.PENDING_SETUP,
                )
            )
    return addresses


async def request_code(client, email):
    response = await client.post(f"{AUTH}/password/recovery", headers=ORIGIN, json={"email": email})
    assert response.status_code == 202
    assert response.json() == {"status": "accepted", "method": "otp"}


async def complete(client, email, code):
    return await client.post(
        f"{AUTH}/password/complete-otp",
        headers=ORIGIN,
        json={"email": email, "code": code, "new_password": "new-personal-password"},
    )


async def test_alias_otp_sets_password_once_and_allows_trainee_login(
    aliases, app_client, email_outbox, session_factory
):
    first, second = aliases
    await request_code(app_client, first)
    await request_code(app_client, first)
    await request_code(app_client, "company+missing@gmail.com")
    [mail] = await email_outbox.drain()
    assert mail.to == first
    code = re.search(r"\b[0-9]{6}\b", mail.text_body)[0]
    async with session_factory() as session:
        row = await session.scalar(select(OtpCode).where(OtpCode.email == first))
        assert row.purpose == OtpPurpose.RESET_PASSWORD and row.code_hash != code
    assert (await complete(app_client, second, code)).status_code == 400
    assert (await complete(app_client, first, code)).status_code == 204
    assert (await complete(app_client, first, code)).status_code == 400
    login = await app_client.post(
        f"{AUTH}/login", headers=ORIGIN, json={"email": first, "password": "new-personal-password"}
    )
    assert login.status_code == 200
    assert login.json()["account"]["roles"] == ["PROBATION"]


async def test_wrong_codes_lock_only_the_target_alias(aliases, app_client, email_outbox):
    first, second = aliases
    await request_code(app_client, first)
    await request_code(app_client, second)
    messages = await email_outbox.drain()
    codes = {mail.to: re.search(r"\b[0-9]{6}\b", mail.text_body)[0] for mail in messages}
    wrong = f"{(int(codes[first]) + 1) % 1000000:06d}"
    for _ in range(5):
        assert (await complete(app_client, first, wrong)).status_code == 400
    assert (await complete(app_client, first, codes[first])).status_code == 400
    assert (await complete(app_client, second, codes[second])).status_code == 204


async def test_pending_failed_and_expired_password_otp_cannot_be_used(
    aliases, app_client, email_outbox, monkeypatch
):
    from app.core.otp import crypto

    code = crypto.generate_code()
    monkeypatch.setattr(crypto, "generate_code", lambda: code)
    first, second = aliases
    await request_code(app_client, first)
    assert (await complete(app_client, first, code)).status_code == 400
    email_outbox.failing = True
    await email_outbox.drain()
    assert (await complete(app_client, first, code)).status_code == 400
    email_outbox.failing = False
    await request_code(app_client, second)
    await email_outbox.drain()
    later = clock.utcnow() + timedelta(hours=1)
    monkeypatch.setattr(clock, "utcnow", lambda: later)
    assert (await complete(app_client, second, code)).status_code == 400
