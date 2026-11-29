"""Integration tests for HR Talent Pool API endpoints."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from apply_support import (
    apply_cleanup,
    build_world,
    insert_application,
    insert_candidate,
    insert_submission,
)
from cv_samples import make_docx, make_pdf
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.integrations.storage.client import StorageError
from app.main import create_app
from app.modules.candidates.envelope import PendingContact, pack

__all__ = ["apply_cleanup"]
pytestmark = pytest.mark.database


class FakeStore:
    def __init__(self, payloads: dict[str, bytes] | None = None, default_bytes: bytes = b""):
        self.payloads = dict(payloads or {})
        self.default_bytes = default_bytes or pack(
            make_pdf("CV ứng viên tiềm năng"),
            PendingContact("Ứng viên", "u@example.test", "0900000001"),
        )
        self.fail_keys: set[str] = set()

    async def get(self, key: str) -> bytes:
        if key in self.fail_keys:
            raise StorageError("storage failure")
        return self.payloads.get(key, self.default_bytes)


@pytest.fixture
async def api(settings):
    app = create_app(settings, storage=FakeStore())
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
            client._app = app
            yield client


async def login(client: AsyncClient, account, password: str = "employee-password-value") -> dict:
    csrf = await client.get("/api/v1/auth/csrf")
    headers = {"Origin": "http://localhost:5173", "X-CSRF-Token": csrf.json()["csrf_token"]}
    res = await client.post(
        "/api/v1/auth/login",
        json={"email": account.email, "password": password},
        headers=headers,
    )
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}", **headers}


async def insert_consent(
    session,
    *,
    candidate_id: int,
    application_id: int | None,
    source: str = "SUBMISSION_FORM",
    policy_ver: str = "talent-pool-v1",
    consented_at: datetime,
    expires_at: datetime,
    revoked_at: datetime | None = None,
) -> int:
    return await session.scalar(
        text(
            "INSERT INTO talent_pool_consents"
            " (candidate_id, application_id, source, policy_ver,"
            " consented_at, expires_at, revoked_at)"
            " VALUES (:cid, :aid, CAST(:src AS consent_source), :ver, :cat, :eat, :rat)"
            " RETURNING id"
        ),
        {
            "cid": candidate_id,
            "aid": application_id,
            "src": source,
            "ver": policy_ver,
            "cat": consented_at,
            "eat": expires_at,
            "rat": revoked_at,
        },
    )


async def audit_count(session_factory, action: str) -> int:
    async with session_factory() as session:
        return await session.scalar(
            text("SELECT count(*) FROM audit_events WHERE action = :a"), {"a": action}
        )


async def test_hr_lists_filters_searches_and_counts_talent_pool(
    api, employee_account, apply_cleanup, session_factory
):
    headers = await login(api, employee_account)
    world = await build_world(session_factory)
    now = datetime.now(UTC)

    async with session_factory.begin() as session:
        # 1. Active candidate (> 30 days left)
        await session.execute(
            text(
                "UPDATE candidates SET full_name='Nguyễn Minh Anh', phone='0911111111' WHERE id=:id"
            ),
            {"id": world.candidate_id},
        )
        await session.execute(
            text("UPDATE job_postings SET title='Backend Engineer' WHERE id=:id"),
            {"id": world.job_id},
        )
        app1 = await insert_application(
            session,
            world.candidate_id,
            world.job_id,
            world.submission_id,
            status="REJECTED",
            criteria_set_id=world.criteria_set_id,
            ai_status="SCORED",
            ai_total_score=Decimal("78.50"),
            decided_by=world.hr_id,
            decided_at=now,
            reject_reason_code="NOT_QUALIFIED",
        )
        await insert_consent(
            session,
            candidate_id=world.candidate_id,
            application_id=app1,
            source="SUBMISSION_FORM",
            consented_at=now - timedelta(days=10),
            expires_at=now + timedelta(days=355),
        )

        # 2. Expiring soon candidate (10 days left)
        c2 = await insert_candidate(
            session, email="expiring@example.test", full_name="Trần Sắp Hết Hạn", phone="0922222222"
        )
        sub2 = await insert_submission(
            session,
            c2,
            cv_original_name="tran.docx",
            cv_mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        app2 = await insert_application(session, c2, world.job_id, sub2, status="PENDING_HR_REVIEW")
        await insert_consent(
            session,
            candidate_id=c2,
            application_id=app2,
            source="THANK_YOU_LINK",
            consented_at=now - timedelta(days=355),
            expires_at=now + timedelta(days=10),
        )

        # 3. Expired candidate (-5 days)
        c3 = await insert_candidate(
            session, email="expired@example.test", full_name="Lê Hết Hạn", phone="0933333333"
        )
        sub3 = await insert_submission(session, c3)
        app3 = await insert_application(
            session,
            c3,
            world.job_id,
            sub3,
            status="REJECTED",
            decided_by=world.hr_id,
            decided_at=now,
            reject_reason_code="POSITION_FILLED",
        )
        await insert_consent(
            session,
            candidate_id=c3,
            application_id=app3,
            source="SUBMISSION_FORM",
            consented_at=now - timedelta(days=400),
            expires_at=now - timedelta(days=5),
        )

        # 4. Revoked candidate — must never appear
        c4 = await insert_candidate(
            session, email="revoked@example.test", full_name="Phạm Đã Rút", phone="0944444444"
        )
        await insert_consent(
            session,
            candidate_id=c4,
            application_id=None,
            source="SUBMISSION_FORM",
            consented_at=now - timedelta(days=5),
            expires_at=now + timedelta(days=360),
            revoked_at=now - timedelta(days=1),
        )

        # 5. Anonymized candidate — must never appear
        c5 = await insert_candidate(
            session, email="anon@example.test", full_name="Ẩn Danh", phone="0955555555"
        )
        await session.execute(
            text("UPDATE candidates SET anonymized_at = :now WHERE id = :id"),
            {"now": now, "id": c5},
        )
        await insert_consent(
            session,
            candidate_id=c5,
            application_id=None,
            source="SUBMISSION_FORM",
            consented_at=now - timedelta(days=5),
            expires_at=now + timedelta(days=360),
        )

    before_audit = await audit_count(session_factory, "talent_pool.listed")

    # Default filter = active (includes active + expiring_soon)
    res = await api.get("/api/v1/talent-pool", headers=headers)
    assert res.status_code == 200, res.text
    assert res.headers["cache-control"] == "private, no-store"
    body = res.json()
    assert body["counts"] == {"active": 2, "expiring_soon": 1, "expired": 1}
    assert body["total"] == 2
    assert [item["candidate_id"] for item in body["items"]] == [world.candidate_id, c2]
    assert body["items"][0]["job_title"] == "Backend Engineer"
    assert body["items"][0]["source"] == "SUBMISSION_FORM"
    assert body["items"][0]["is_expired"] is False
    assert body["items"][0]["cv_mime_type"] == "application/pdf"
    assert await audit_count(session_factory, "talent_pool.listed") == before_audit + 1

    # Expiring soon filter
    exp_soon = await api.get("/api/v1/talent-pool?status=expiring_soon", headers=headers)
    assert [item["candidate_id"] for item in exp_soon.json()["items"]] == [c2]

    # Expired filter
    expired = await api.get("/api/v1/talent-pool?status=expired", headers=headers)
    assert [item["candidate_id"] for item in expired.json()["items"]] == [c3]
    assert expired.json()["items"][0]["is_expired"] is True

    # All filter (excludes revoked and anonymized)
    all_res = await api.get("/api/v1/talent-pool?status=all", headers=headers)
    assert all_res.json()["total"] == 3
    returned_ids = {item["candidate_id"] for item in all_res.json()["items"]}
    assert returned_ids == {world.candidate_id, c2, c3}

    # Search by phone, email, job title
    by_phone = await api.get("/api/v1/talent-pool?q=0922222222", headers=headers)
    assert [item["candidate_id"] for item in by_phone.json()["items"]] == [c2]

    by_job = await api.get("/api/v1/talent-pool?q=Backend&page_size=1&page=1", headers=headers)
    assert by_job.json()["total"] == 2
    assert len(by_job.json()["items"]) == 1

    # Sort by expires_at asc puts c2 first
    sorted_res = await api.get("/api/v1/talent-pool?sort=expires_at&order=asc", headers=headers)
    assert [item["candidate_id"] for item in sorted_res.json()["items"]] == [c2, world.candidate_id]


async def test_hr_cv_download_and_preview_enforce_active_consent_and_errors(
    api, employee_account, apply_cleanup, session_factory
):
    headers = await login(api, employee_account)
    world = await build_world(session_factory)
    now = datetime.now(UTC)
    docx_bytes = make_docx("Kinh nghiệm 5 năm Python FastAPI PostgreSQL")

    async with session_factory.begin() as session:
        # Active candidate with DOCX CV
        sub_docx = await insert_submission(
            session,
            world.candidate_id,
            cv_storage_key="cv/talent-docx.enc",
            cv_original_name="nguyen-van-a.docx",
            cv_mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        app1 = await insert_application(session, world.candidate_id, world.job_id, sub_docx)
        await insert_consent(
            session,
            candidate_id=world.candidate_id,
            application_id=app1,
            consented_at=now - timedelta(days=1),
            expires_at=now + timedelta(days=364),
        )

        # Expired candidate
        c_exp = await insert_candidate(session, email="exp@example.test")
        sub_exp = await insert_submission(session, c_exp, cv_storage_key="cv/expired.enc")
        app_exp = await insert_application(session, c_exp, world.job_id, sub_exp)
        await insert_consent(
            session,
            candidate_id=c_exp,
            application_id=app_exp,
            consented_at=now - timedelta(days=400),
            expires_at=now - timedelta(days=1),
        )

        # Candidate with corrupted CV
        c_bad = await insert_candidate(session, email="bad@example.test")
        sub_bad = await insert_submission(
            session,
            c_bad,
            cv_storage_key="cv/bad.enc",
            cv_original_name="broken.docx",
            cv_mime_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        )
        app_bad = await insert_application(session, c_bad, world.job_id, sub_bad)
        await insert_consent(
            session,
            candidate_id=c_bad,
            application_id=app_bad,
            consented_at=now - timedelta(days=1),
            expires_at=now + timedelta(days=364),
        )

    store: FakeStore = api._app.state.cv_storage
    store.payloads["cv/talent-docx.enc"] = pack(
        docx_bytes, PendingContact("Nguyễn Văn A", "a@example.test", "0912345678")
    )
    store.payloads["cv/bad.enc"] = pack(
        b"not-a-valid-zip", PendingContact("Bad", "bad@example.test", "0912345679")
    )

    # Active download succeeds & logs audit
    dl_before = await audit_count(session_factory, "talent_pool.cv_downloaded")
    dl = await api.get(f"/api/v1/talent-pool/{world.candidate_id}/cv", headers=headers)
    assert dl.status_code == 200
    assert dl.content == docx_bytes
    assert dl.headers["cache-control"] == "private, no-store"
    assert "nguyen-van-a.docx" in dl.headers["content-disposition"]
    assert await audit_count(session_factory, "talent_pool.cv_downloaded") == dl_before + 1

    # Active preview succeeds & logs audit
    pv_before = await audit_count(session_factory, "talent_pool.cv_previewed")
    pv = await api.get(f"/api/v1/talent-pool/{world.candidate_id}/cv/preview", headers=headers)
    assert pv.status_code == 200, pv.text
    assert pv.headers["cache-control"] == "private, no-store"
    pv_body = pv.json()
    assert pv_body["filename"] == "nguyen-van-a.docx"
    assert "FastAPI" in pv_body["text"]
    assert pv_body["is_truncated"] is False
    assert await audit_count(session_factory, "talent_pool.cv_previewed") == pv_before + 1

    # Expired consent blocked with 404 (PDPA guard)
    assert (await api.get(f"/api/v1/talent-pool/{c_exp}/cv", headers=headers)).status_code == 404
    assert (
        await api.get(f"/api/v1/talent-pool/{c_exp}/cv/preview", headers=headers)
    ).status_code == 404

    # Unknown candidate -> 404
    assert (await api.get("/api/v1/talent-pool/999999/cv", headers=headers)).status_code == 404

    # Corrupted CV -> 422 cv_unreadable
    bad_res = await api.get(f"/api/v1/talent-pool/{c_bad}/cv/preview", headers=headers)
    assert bad_res.status_code == 422
    assert bad_res.json()["error"]["code"] == "cv_unreadable"

    # Storage error -> 503 cv_unavailable
    store.fail_keys.add("cv/talent-docx.enc")
    err_res = await api.get(f"/api/v1/talent-pool/{world.candidate_id}/cv", headers=headers)
    assert err_res.status_code == 503
    assert err_res.json()["error"]["code"] == "cv_unavailable"


@pytest.mark.parametrize("role", ["admin", "interviewer"])
async def test_talent_pool_routes_require_hr(
    api, role, admin_account, active_account_factory, apply_cleanup
):
    account = (
        admin_account
        if role == "admin"
        else await active_account_factory("tp-reader@sis.hust.edu.vn", ["INTERVIEWER"])
    )
    headers = await login(
        api,
        account,
        "administrator-password-value" if role == "admin" else "employee-password-value",
    )
    for path in (
        "/api/v1/talent-pool",
        "/api/v1/talent-pool/1/cv",
        "/api/v1/talent-pool/1/cv/preview",
    ):
        assert (await api.get(path, headers=headers)).status_code == 403
        assert (await api.get(path)).status_code == 401
