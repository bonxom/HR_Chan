"""Admin email templates (UC5.14; BR46, NFR15, NFR18)."""

import pytest
from application_flow_support import (
    apply_cleanup,
    error_code,
    field_errors,
    flow_cleanup,
    flow_factory,
)
from sqlalchemy import text
from test_account_admin import EMPLOYEE_PASSWORD, admin_headers, auth_headers
from test_departments_admin import audit_rows

from app.integrations.email.errors import TemporaryEmailError
from app.modules.notifications.rendering import placeholders, render_template
from app.modules.notifications.samples import SAMPLE_VALUES
from app.modules.notifications.schemas import TemplateCode
from app.modules.notifications.seeds import TEMPLATE_SEEDS
from app.modules.notifications.service import NotificationService

pytestmark = pytest.mark.database

__all__ = ["apply_cleanup", "flow_cleanup", "flow_factory"]

URL = "/api/v1/admin/email-templates"
SEEDS = {seed.code.value: seed for seed in TEMPLATE_SEEDS}
OTP = SEEDS["OTP_APPLY"]
OTP_BODY = "Chào {full_name}, mã cho {job_title} là {otp_code}, hiệu lực {ttl_minutes} phút."


async def templates(client, headers) -> dict:
    response = await client.get(URL, headers=headers)
    assert response.status_code == 200, response.text
    return {item["code"]: item for item in response.json()["items"]}


async def save(client, headers, code, *, subject, body, stamp=None):
    stamp = stamp or (await templates(client, headers))[code]["updated_at"]
    return await client.patch(
        f"{URL}/{code}",
        headers=headers,
        json={"subject": subject, "body": body, "expected_updated_at": stamp},
    )


@pytest.mark.parametrize("seed", TEMPLATE_SEEDS, ids=lambda seed: seed.code.value)
def test_every_default_template_is_valid_and_has_sample_data(seed):
    from app.modules.notifications.template_service import content_errors

    assert content_errors(seed, seed.subject, seed.body) == {}
    rendered = render_template(
        seed.subject, seed.body, SAMPLE_VALUES, required_vars=seed.required_vars
    ).full
    assert placeholders(rendered.subject) == placeholders(rendered.text_body) == []


async def test_list_shows_variables_and_default_state(admin_account, app_client):
    headers = await admin_headers(app_client)
    items = await templates(app_client, headers)
    assert set(items) == set(SEEDS)
    otp = items["OTP_APPLY"]
    assert (otp["subject"], otp["body"]) == (OTP.subject, OTP.body)
    assert otp["variables"] == list(OTP.required_vars)
    assert otp["secret_variables"] == ["otp_code"]
    assert items["ACCOUNT_INVITATION"]["secret_variables"] == ["set_password_url"]
    assert otp["is_default"] is True and otp["updated_by"] is None


async def test_templates_are_admin_only(active_account_factory, app_client):
    account = await active_account_factory("hr.templates@sis.hust.edu.vn", ["HR"])
    headers = await auth_headers(app_client, account.email, EMPLOYEE_PASSWORD)
    content = {"subject": "a", "body": "b"}
    stamp = {"expected_updated_at": "2026-12-15T00:00:00Z"}
    for method, path, body in (
        ("GET", "", None),
        ("PATCH", "/OTP_APPLY", {**content, **stamp}),
        ("POST", "/OTP_APPLY/preview", content),
        ("POST", "/OTP_APPLY/test", content),
        ("POST", "/OTP_APPLY/reset", stamp),
    ):
        assert (await app_client.request(method, URL + path, json=body)).status_code == 401
        denied = await app_client.request(method, URL + path, json=body, headers=headers)
        assert denied.status_code == 403, (method, path, denied.text)


async def test_save_applies_to_new_mail_and_keeps_queued_mail(
    admin_account, app_client, session_factory, settings
):
    async def queue():
        async with session_factory.begin() as session:
            outbox_id = await NotificationService(settings).enqueue(
                session,
                template_code=TemplateCode.REJECT_THANK_YOU,
                to="ung.vien@example.test",
                vars={"full_name": "An", "job_title": "Kế toán"},
            )
        return outbox_id

    async def subject_of(outbox_id):
        async with session_factory() as session:
            return await session.scalar(
                text("SELECT subject FROM email_outbox WHERE id=:id"), {"id": outbox_id}
            )

    headers = await admin_headers(app_client)
    queued = await queue()
    old_subject = await subject_of(queued)
    saved = await save(
        app_client,
        headers,
        "REJECT_THANK_YOU",
        subject="Kết quả\r\nBcc: ai.do@example.test {job_title}",
        body="Chào {full_name},\r\ncảm ơn bạn.",
    )
    assert saved.status_code == 200, saved.text
    item = saved.json()
    assert item["subject"] == "Kết quả Bcc: ai.do@example.test {job_title}"
    assert item["body"] == "Chào {full_name},\ncảm ơn bạn."
    assert item["is_default"] is False and item["updated_by"] == admin_account.full_name
    assert await subject_of(queued) == old_subject
    assert await subject_of(await queue()) == "Kết quả Bcc: ai.do@example.test Kế toán"
    # Nhật ký chỉ có mã mẫu và tên trường, không có nội dung.
    assert await audit_rows(session_factory, "email_template.updated") == [
        ("REJECT_THANK_YOU", {"changed_fields": ["subject", "body"]})
    ]


async def test_saving_the_same_content_changes_nothing(admin_account, app_client, session_factory):
    headers = await admin_headers(app_client)
    before = (await templates(app_client, headers))["OTP_APPLY"]
    same = await save(app_client, headers, "OTP_APPLY", subject=OTP.subject, body=OTP.body)
    assert same.status_code == 200
    assert same.json() == before
    assert await audit_rows(session_factory, "email_template.updated") == []


@pytest.mark.parametrize(
    ("subject", "body", "field", "mentions"),
    [
        ("Mã", OTP_BODY.replace("{otp_code}", ""), "body", "{otp_code}"),
        ("Mã", OTP_BODY + " {luong}", "body", "{luong}"),
        ("Mã {luong}", OTP_BODY, "subject", "{luong}"),
        ("Mã", OTP_BODY + " {full_name.__class__}", "body", "{full_name.__class__}"),
        ("Mã {otp_code}", OTP_BODY, "subject", "{otp_code}"),
        (" \r\n ", OTP_BODY, "subject", "255"),
        ("x" * 256, OTP_BODY, "subject", "255"),
        ("Mã", "   ", "body", ""),
        ("Mã", OTP_BODY + "\x00", "body", ""),
    ],
)
async def test_invalid_content_is_refused_everywhere(
    admin_account, app_client, subject, body, field, mentions
):
    headers = await admin_headers(app_client)
    before = (await templates(app_client, headers))["OTP_APPLY"]
    rejected = [await save(app_client, headers, "OTP_APPLY", subject=subject, body=body)]
    for action in ("preview", "test"):
        rejected.append(
            await app_client.post(
                f"{URL}/OTP_APPLY/{action}",
                headers=headers,
                json={"subject": subject, "body": body},
            )
        )
    for response in rejected:
        errors = field_errors(response)
        assert list(errors) == [field]
        assert mentions in errors[field]
    assert (await templates(app_client, headers))["OTP_APPLY"] == before


async def test_stale_and_unknown_templates(admin_account, app_client):
    headers = await admin_headers(app_client)
    stamp = (await templates(app_client, headers))["OTP_APPLY"]["updated_at"]
    first = await save(app_client, headers, "OTP_APPLY", subject="Mã mới", body=OTP_BODY)
    assert first.status_code == 200
    stale = await save(
        app_client, headers, "OTP_APPLY", subject="Mã khác", body=OTP_BODY, stamp=stamp
    )
    assert (stale.status_code, error_code(stale)) == (409, "stale_template")
    unknown = await save(app_client, headers, "THANK_YOU", subject="Mã", body=OTP_BODY, stamp=stamp)
    assert (unknown.status_code, error_code(unknown)) == (404, "template_not_found")


async def test_preview_uses_the_real_renderer_without_saving(admin_account, app_client):
    headers = await admin_headers(app_client)
    response = await app_client.post(
        f"{URL}/OTP_APPLY/preview",
        headers=headers,
        json={"subject": "Mã\r\ncho {job_title}", "body": "<script>x</script>\n" + OTP_BODY},
    )
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["subject"] == f"Mã cho {SAMPLE_VALUES['job_title']}"
    assert "<script>" in preview["text_body"]
    assert "<script>" not in preview["html_body"] and "&lt;script&gt;" in preview["html_body"]
    assert SAMPLE_VALUES["otp_code"] in preview["html_body"]
    assert (await templates(app_client, headers))["OTP_APPLY"]["is_default"] is True


async def test_reset_restores_the_default(admin_account, app_client, session_factory):
    headers = await admin_headers(app_client)
    saved = await save(app_client, headers, "OTP_APPLY", subject=OTP.subject, body=OTP_BODY)
    stamp = saved.json()["updated_at"]
    url = f"{URL}/OTP_APPLY/reset"
    stale = await app_client.post(
        url, headers=headers, json={"expected_updated_at": "2026-01-01T00:00:00Z"}
    )
    assert error_code(stale) == "stale_template"
    reset = await app_client.post(url, headers=headers, json={"expected_updated_at": stamp})
    assert reset.status_code == 200, reset.text
    assert reset.json()["body"] == OTP.body and reset.json()["is_default"] is True
    assert (
        await audit_rows(session_factory, "email_template.updated")
        == [("OTP_APPLY", {"changed_fields": ["body"]})] * 2
    )


# ---- gửi thử ----------------------------------------------------------------------------


async def send_test(app, headers, **extra):
    return await app.client.post(
        f"{URL}/OTP_APPLY/test",
        headers=headers,
        json={"subject": "Thử {job_title}", "body": OTP_BODY, **extra},
    )


async def test_test_mail_goes_only_to_the_signed_in_admin(
    admin_account, flow_factory, session_factory
):
    app = await flow_factory()
    headers = await admin_headers(app.client)
    sent = await send_test(app, headers, to="nguoi.khac@example.test")
    assert sent.status_code == 200, sent.text
    [message] = app.email.delivered
    assert message.to == admin_account.email
    assert message.subject == f"Thử {SAMPLE_VALUES['job_title']}"
    async with session_factory() as session:
        assert (
            await session.scalar(
                text("SELECT count(*) FROM email_outbox WHERE template_code='OTP_APPLY'")
            )
            == 0
        )


async def test_failed_test_mail_is_reported_and_does_not_block_saving(admin_account, flow_factory):
    app = await flow_factory()
    headers = await admin_headers(app.client)
    app.email.outcomes = [TemporaryEmailError("smtp_timeout")]
    failed = await send_test(app, headers)
    assert (failed.status_code, error_code(failed)) == (503, "email_unavailable")
    saved = await save(app.client, headers, "OTP_APPLY", subject="Mã", body=OTP_BODY)
    assert saved.status_code == 200
    # Cổng thư mô phỏng không gửi ra ngoài nên không được báo đã gửi.
    app.email.simulated = True
    assert error_code(await send_test(app, headers)) == "email_unavailable"
    assert len(app.email.attempted) == 1


async def test_test_mail_is_limited_to_ten_per_hour(admin_account, flow_factory):
    app = await flow_factory()
    headers = await admin_headers(app.client)
    for _ in range(10):
        assert (await send_test(app, headers)).status_code == 200
    limited = await send_test(app, headers)
    assert (limited.status_code, error_code(limited)) == (429, "rate_limited")
    assert int(limited.headers["retry-after"]) > 0
    assert len(app.email.delivered) == 10
