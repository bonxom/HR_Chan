"""Probation round D1: tasks, submissions, review, summary and conclusion."""

import io
import zipfile
from datetime import UTC, date, datetime, timedelta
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
    outbox_rows,
)
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_probation_offer import Store, downgrade, principal
from test_scoring_migration import upgrade

from app.integrations.antivirus.client import ScannerUnavailableError, ScanVerdict

COMPANY_TZ_OFFSET = timedelta(hours=7)
MANAGER = "/api/v1/manager"
TRAINEE = "/api/v1/trainee"
PDF = b"%PDF-1.7\n% task file\n"
TEN_MB = 10 * 1024 * 1024

__all__ = ["apply_cleanup"]
pytestmark = pytest.mark.database


async def _rejected(connection, sql, params=None, error=IntegrityError):
    with pytest.raises(error):
        async with connection.begin_nested():
            await connection.execute(text(sql), params or {})


async def test_schema_0017_probation_tasks_constraints_and_downgrade(db_engine):
    async with create_async_engine(db_engine.url, poolclass=NullPool).connect() as connection:
        schema = "probation_d1_" + uuid4().hex
        await connection.execute(text(f"CREATE SCHEMA {schema}"))
        await connection.execute(text(f"SET LOCAL search_path = {schema}, public"))
        await connection.run_sync(upgrade, "base", "0017")
        department = await insert_department(connection)
        manager = await insert_account(connection, roles=["DEPT_MANAGER"])
        trainee = await insert_account(connection, roles=["PROBATION"])
        job = await insert_draft_job(connection, created_by=manager)
        candidate = await insert_candidate(connection)
        submission = await insert_submission(connection, candidate)
        application = await insert_application(
            connection, candidate, job, submission, status="ON_PROBATION"
        )
        probation = await connection.scalar(
            text(
                "INSERT INTO probations (application_id, trainee_id, manager_id, department_id,"
                " start_date, end_date) VALUES (:a, :t, :m, :d, :s, :e) RETURNING id"
            ),
            {
                "a": application,
                "t": trainee,
                "m": manager,
                "d": department,
                "s": date(2026, 12, 14),
                "e": date(2027, 2, 12),
            },
        )
        await _rejected(
            connection,
            "UPDATE probations SET status='FAILED', concluded_by=:m, concluded_at=now(),"
            " conclusion_note=repeat('x', 2001) WHERE id=:p",
            {"m": manager, "p": probation},
        )

        new_task = text(
            "INSERT INTO probation_tasks (probation_id, title, due_at, created_by)"
            " VALUES (:p, :title, '2027-01-10 17:00+07', :m) RETURNING id, version"
        )
        task, version = (
            await connection.execute(new_task, {"p": probation, "title": "Task 1", "m": manager})
        ).one()
        assert version == 1
        other = await connection.scalar(new_task, {"p": probation, "title": "Task 2", "m": manager})
        await _rejected(
            connection,
            "UPDATE probation_tasks SET title=repeat('x', 201) WHERE id=:t",
            {"t": task},
            error=DBAPIError,
        )
        await _rejected(
            connection,
            "UPDATE probation_tasks SET attachments=(SELECT jsonb_agg(g)"
            " FROM generate_series(1, 6) g) WHERE id=:t",
            {"t": task},
        )
        await _rejected(
            connection, "UPDATE probation_tasks SET deleted_at=now() WHERE id=:t", {"t": other}
        )
        await _rejected(connection, "UPDATE probation_tasks SET version=0 WHERE id=:t", {"t": task})
        await connection.execute(
            text(
                "UPDATE probation_tasks SET deleted_at=now(), delete_reason='Giao trùng',"
                " version=version+1 WHERE id=:t"
            ),
            {"t": other},
        )

        await _rejected(
            connection,
            "INSERT INTO task_submissions (task_id, storage_key) VALUES (:t, 'k1')",
            {"t": task},
        )
        await _rejected(
            connection,
            "INSERT INTO task_submissions (task_id, storage_key, file_name, size_bytes,"
            " mime_type) VALUES (:t, 'k1', 'a.pdf', 10485761, 'application/pdf')",
            {"t": task},
        )
        await _rejected(
            connection, "INSERT INTO task_submissions (task_id) VALUES (:t)", {"t": task}
        )
        await connection.execute(
            text(
                "INSERT INTO task_submissions (task_id, storage_key, file_name, size_bytes,"
                " mime_type) VALUES (:t, 'k1', 'a.pdf', 2048, 'application/pdf')"
            ),
            {"t": task},
        )
        await _rejected(
            connection,
            "UPDATE task_submissions SET content_link='https://x' WHERE task_id=:t",
            {"t": task},
            error=DBAPIError,
        )
        await connection.execute(
            text(
                "UPDATE task_submissions SET content_link='https://x', revision=revision+1"
                " WHERE task_id=:t"
            ),
            {"t": task},
        )
        await _rejected(
            connection,
            "UPDATE task_submissions SET result='FAIL' WHERE task_id=:t",
            {"t": task},
        )
        await connection.execute(
            text(
                "UPDATE task_submissions SET result='PASS', reviewed_by=:m, reviewed_at=now()"
                " WHERE task_id=:t"
            ),
            {"t": task, "m": manager},
        )
        await _rejected(
            connection,
            "UPDATE task_submissions SET note='sửa', revision=revision+1 WHERE task_id=:t",
            {"t": task},
            error=DBAPIError,
        )

        await connection.run_sync(downgrade, "0017", "0016")
        for table in ("probation_tasks", "task_submissions"):
            assert await connection.scalar(text(f"SELECT to_regclass('{schema}.{table}')")) is None
        assert (
            await connection.scalar(
                text(
                    "SELECT count(*) FROM pg_constraint"
                    " WHERE conname = 'probations_conclusion_note_check'"
                    " AND connamespace = CAST(:s AS regnamespace)"
                ),
                {"s": schema},
            )
            == 0
        )
        await connection.rollback()


async def test_seeded_templates_include_probation_task_codes(db_session):
    codes = set(
        await db_session.scalars(
            text(
                "SELECT code FROM email_templates WHERE (code LIKE 'PROBATION_TASK_%'"
                " AND code <> 'PROBATION_TASK_DUE_REMINDER') OR code = 'PROBATION_CONCLUDED'"
            )
        )
    )
    assert codes == {
        "PROBATION_TASK_ASSIGNED",
        "PROBATION_TASK_UPDATED",
        "PROBATION_TASK_SUBMITTED",
        "PROBATION_TASK_REVIEWED",
        "PROBATION_CONCLUDED",
    }


# ---- API world -----------------------------------------------------------------------


class MemoryStorage:
    """In-memory probation file store; ``fail`` makes every call raise like MinIO down."""

    def __init__(self):
        self.blobs: dict[str, bytes] = {}
        self.deleted: list[str] = []
        self.fail = False

    async def put(self, data: bytes) -> str:
        if self.fail:
            raise OSError("down")
        key = uuid4().hex
        self.blobs[key] = data
        return key

    async def get(self, key: str) -> bytes:
        if self.fail:
            raise OSError("down")
        return self.blobs[key]

    async def delete(self, key: str) -> None:
        self.deleted.append(key)
        self.blobs.pop(key, None)


class FakeScanner:
    def __init__(self):
        self.verdict = ScanVerdict.CLEAN
        self.unavailable = False
        self.scanned = 0

    async def scan(self, data: bytes) -> ScanVerdict:
        if self.unavailable:
            raise ScannerUnavailableError()
        self.scanned += 1
        return self.verdict


class Api:
    def __init__(self, settings):
        self.settings = settings
        self.storage = MemoryStorage()
        self.scanner = FakeScanner()

    async def __call__(self, who, method, path, **kwargs):
        from httpx import ASGITransport, AsyncClient

        from app.core.security import get_current_principal
        from app.main import create_app

        app = create_app(
            self.settings, storage=Store(), scanner=self.scanner, probation_storage=self.storage
        )
        app.dependency_overrides[get_current_principal] = lambda: who
        async with app.router.lifespan_context(app):
            async with AsyncClient(transport=ASGITransport(app), base_url="http://t") as client:
                return await client.request(method, path, **kwargs)


@pytest.fixture
def api(settings):
    return Api(settings)


async def make_world(session_factory, *, start=None, days=60, status="ONGOING"):
    """Manager, trainee and an ONGOING probation; another manager, HR and an interviewer."""
    today = (datetime.now(UTC) + COMPANY_TZ_OFFSET).date()
    start = start or today - timedelta(days=10)
    async with session_factory.begin() as session:
        hr = await insert_account(session, roles=["HR"])
        department = await insert_department(session, "Phòng Kỹ thuật")
        manager = await insert_account(session, roles=["DEPT_MANAGER"])
        other_manager = await insert_account(session, roles=["DEPT_MANAGER"])
        trainee_email = f"tts-{uuid4().hex[:8]}@sis.hust.edu.vn"
        trainee = await insert_account(session, roles=["PROBATION"], email=trainee_email)
        await session.execute(
            text("UPDATE accounts SET full_name='Lê Thử Việc', department_id=:d WHERE id=:t"),
            {"d": department, "t": trainee},
        )
        await session.execute(
            text("UPDATE accounts SET full_name='Trần Quản Lý', department_id=:d WHERE id=:m"),
            {"d": department, "m": manager},
        )
        job = await insert_draft_job(session, created_by=hr, title="Lập trình viên Backend")
        candidate = await insert_candidate(session)
        submission = await insert_submission(session, candidate)
        application = await insert_application(
            session, candidate, job, submission, status="ON_PROBATION"
        )
        probation = await session.scalar(
            text(
                "INSERT INTO probations (application_id, trainee_id, manager_id, department_id,"
                " start_date, end_date, status, concluded_by, concluded_at, conclusion_note)"
                " VALUES (:a, :t, :m, :d, :s, :e, CAST(:st AS probation_status), :cb, :ca, :n)"
                " RETURNING id"
            ),
            {
                "a": application,
                "t": trainee,
                "m": manager,
                "d": department,
                "s": start,
                "e": start + timedelta(days=days),
                "st": status,
                "cb": None if status == "ONGOING" else manager,
                "ca": None if status == "ONGOING" else datetime.now(UTC),
                "n": None if status == "ONGOING" else "Đã kết luận",
            },
        )
    return dict(
        hr=hr,
        manager=manager,
        other_manager=other_manager,
        trainee=trainee,
        trainee_email=trainee_email,
        application=application,
        probation=probation,
        end_date=start + timedelta(days=days),
    )


@pytest.fixture
async def world(apply_cleanup, session_factory):
    return await make_world(session_factory)


def as_manager(world):
    return principal(world["manager"], "DEPT_MANAGER")


def as_trainee(world):
    return principal(world["trainee"], "PROBATION")


def due(days=5, hour=17):
    """An aware due time ``days`` from now at ``hour`` o'clock company time."""
    local = datetime.now(UTC) + COMPANY_TZ_OFFSET + timedelta(days=days)
    return local.replace(hour=hour, minute=0, second=0, microsecond=0).isoformat()[:19] + "+07:00"


def today_end():
    """23:59 today, company time: still due today and not after a probation ending today."""
    today = (datetime.now(UTC) + COMPANY_TZ_OFFSET).date()
    return f"{today.isoformat()}T23:59:00+07:00"


def task_body(**overrides):
    body = {"title": "Viết API danh sách", "description": "Dùng FastAPI", "due_at": due()}
    body.update(overrides)
    return body


async def create_task(api, world, **overrides):
    response = await api(
        as_manager(world),
        "POST",
        f"{MANAGER}/probations/{world['probation']}/tasks",
        json=task_body(**overrides),
    )
    assert response.status_code == 201, response.text
    return response.json()


async def scalar(session_factory, sql, **params):
    async with session_factory() as session:
        return await session.scalar(text(sql), params)


async def audit_count(session_factory, action):
    return await scalar(
        session_factory, "SELECT count(*) FROM audit_events WHERE action=:a", a=action
    )


def docx_bytes(member="word/document.xml"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr(member, "<x/>")
    return buffer.getvalue()


# ---- manager: list, detail, tasks ----------------------------------------------------


async def test_manager_sees_only_own_probations(api, world):
    listed = await api(as_manager(world), "GET", f"{MANAGER}/probations")
    assert listed.status_code == 200, listed.text
    assert listed.headers["cache-control"] == "private, no-store"
    [item] = listed.json()["items"]
    assert item["id"] == world["probation"]
    assert (item["trainee_name"], item["job_title"], item["status"]) == (
        "Lê Thử Việc",
        "Lập trình viên Backend",
        "ONGOING",
    )
    assert item["summary"]["total"] == 0

    other = principal(world["other_manager"], "DEPT_MANAGER")
    assert (await api(other, "GET", f"{MANAGER}/probations")).json()["items"] == []
    detail_path = f"{MANAGER}/probations/{world['probation']}"
    assert (await api(other, "GET", detail_path)).status_code == 404
    for who in (principal(world["hr"], "HR"), as_trainee(world)):
        assert (await api(who, "GET", f"{MANAGER}/probations")).status_code == 403

    detail = await api(as_manager(world), "GET", detail_path)
    assert detail.status_code == 200, detail.text
    assert detail.json()["tasks"] == []
    assert detail.json()["version"] == 1


async def test_create_task_queues_email_and_audit(api, world, session_factory):
    task = await create_task(api, world)
    assert (task["title"], task["version"], task["attachments"]) == (
        "Viết API danh sách",
        1,
        [],
    )
    assert task["submission"] is None
    rows = await outbox_rows(session_factory, "PROBATION_TASK_ASSIGNED")
    assert [row.to_email for row in rows] == [world["trainee_email"]]
    assert await audit_count(session_factory, "probation.task_created") == 1


async def test_create_task_rejects_invalid_input(api, world, session_factory):
    path = f"{MANAGER}/probations/{world['probation']}/tasks"
    end_next_day = datetime.combine(world["end_date"] + timedelta(days=1), datetime.min.time())
    bad = [
        {"title": "   "},
        {"title": "x" * 201},
        {"description": "x" * 5001},
        {"due_at": due(days=-1)},
        {"due_at": end_next_day.isoformat() + "+07:00"},
        {"due_at": due()[:19]},  # no time zone
    ]
    for overrides in bad:
        response = await api(as_manager(world), "POST", path, json=task_body(**overrides))
        assert response.status_code == 422, (overrides, response.text)
    other = principal(world["other_manager"], "DEPT_MANAGER")
    assert (await api(other, "POST", path, json=task_body())).status_code == 404
    assert (
        await api(principal(world["hr"], "HR"), "POST", path, json=task_body())
    ).status_code == 403
    assert await scalar(session_factory, "SELECT count(*) FROM probation_tasks") == 0


async def test_concluded_probation_is_read_only(api, apply_cleanup, session_factory):
    world = await make_world(session_factory, status="PASSED")
    path = f"{MANAGER}/probations/{world['probation']}/tasks"
    response = await api(as_manager(world), "POST", path, json=task_body())
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "probation_concluded"


async def test_update_and_delete_task_rules(api, world, session_factory):
    task = await create_task(api, world)
    path = f"{MANAGER}/probation-tasks/{task['id']}"
    updated = await api(
        as_manager(world), "PATCH", path, json=task_body(title="Viết API v2", version=1)
    )
    assert updated.status_code == 200, updated.text
    assert (updated.json()["title"], updated.json()["version"]) == ("Viết API v2", 2)
    stale = await api(as_manager(world), "PATCH", path, json=task_body(version=1))
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "version_conflict")
    assert len(await outbox_rows(session_factory, "PROBATION_TASK_UPDATED")) == 1

    no_reason = await api(as_manager(world), "DELETE", path, json={"reason": " ", "version": 2})
    assert no_reason.status_code == 422

    # A submitted task cannot be deleted; a reviewed task cannot be updated.
    async with session_factory.begin() as session:
        await session.execute(
            text("INSERT INTO task_submissions (task_id, content_link) VALUES (:t, 'https://x')"),
            {"t": task["id"]},
        )
    submitted = await api(as_manager(world), "DELETE", path, json={"reason": "Trùng", "version": 2})
    assert (submitted.status_code, submitted.json()["error"]["code"]) == (
        409,
        "task_has_submission",
    )
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "UPDATE task_submissions SET result='PASS', reviewed_by=:m, reviewed_at=now()"
                " WHERE task_id=:t"
            ),
            {"t": task["id"], "m": world["manager"]},
        )
    reviewed = await api(as_manager(world), "PATCH", path, json=task_body(version=2))
    assert (reviewed.status_code, reviewed.json()["error"]["code"]) == (409, "task_reviewed")

    other = await create_task(api, world, title="Task sẽ xóa")
    other_path = f"{MANAGER}/probation-tasks/{other['id']}"
    deleted = await api(
        as_manager(world), "DELETE", other_path, json={"reason": "Giao trùng", "version": 1}
    )
    assert deleted.status_code == 204, deleted.text
    detail = await api(as_manager(world), "GET", f"{MANAGER}/probations/{world['probation']}")
    assert [t["id"] for t in detail.json()["tasks"]] == [task["id"]]
    assert await audit_count(session_factory, "probation.task_deleted") == 1
    gone = await api(as_manager(world), "PATCH", other_path, json=task_body(version=2))
    assert gone.status_code == 404


# ---- manager: attachments --------------------------------------------------------------


async def upload(api, world, task_id, data=PDF, name="de-bai.pdf"):
    return await api(
        as_manager(world),
        "POST",
        f"{MANAGER}/probation-tasks/{task_id}/attachments",
        files={"file": (name, data, "application/octet-stream")},
    )


async def test_attachments_are_checked_stored_and_downloaded(api, world, session_factory):
    task = await create_task(api, world)
    added = await upload(api, world, task["id"])
    assert added.status_code == 201, added.text
    body = added.json()
    assert body["version"] == 2
    assert body["attachments"] == [
        {
            "index": 0,
            "file_name": "de-bai.pdf",
            "size_bytes": len(PDF),
            "mime_type": "application/pdf",
        }
    ]
    assert api.scanner.scanned == 1
    [key] = api.storage.blobs

    for who in (as_manager(world), as_trainee(world)):
        prefix = MANAGER if who.roles == ("DEPT_MANAGER",) else TRAINEE
        download = await api(who, "GET", f"{prefix}/probation-tasks/{task['id']}/attachments/0")
        assert download.status_code == 200, download.text
        assert download.content == PDF
        assert download.headers["cache-control"] == "private, no-store"
        assert download.headers["content-disposition"].startswith("attachment;")
    other = principal(world["other_manager"], "DEPT_MANAGER")
    assert (
        await api(other, "GET", f"{MANAGER}/probation-tasks/{task['id']}/attachments/0")
    ).status_code == 404

    docx = await upload(api, world, task["id"], data=docx_bytes(), name="mo-ta.docx")
    assert docx.json()["attachments"][1]["mime_type"].endswith("wordprocessingml.document")
    for name, data in (("a.txt", b"plain text"), ("fake.pdf", b"MZ\x90\x00 exe")):
        rejected = await upload(api, world, task["id"], data=data, name=name)
        assert rejected.status_code == 422, rejected.text
    api.scanner.verdict = ScanVerdict.INFECTED
    assert (await upload(api, world, task["id"])).status_code == 422
    api.scanner.verdict = ScanVerdict.CLEAN
    api.scanner.unavailable = True
    assert (await upload(api, world, task["id"])).status_code == 503
    api.scanner.unavailable = False
    too_big = await upload(api, world, task["id"], data=b"%PDF-" + b"x" * TEN_MB)
    assert too_big.status_code == 413

    for _ in range(3):
        assert (await upload(api, world, task["id"])).status_code == 201
    sixth = await upload(api, world, task["id"])
    assert (sixth.status_code, sixth.json()["error"]["code"]) == (422, "too_many_attachments")

    removed = await api(
        as_manager(world), "DELETE", f"{MANAGER}/probation-tasks/{task['id']}/attachments/0"
    )
    assert removed.status_code == 200, removed.text
    assert len(removed.json()["attachments"]) == 4
    assert key in api.storage.deleted


# ---- trainee: submissions; manager: review --------------------------------------------


async def submit(api, world, task_id, *, link=None, note=None, revision=None, file=None, **extra):
    data = {
        key: str(value)
        for key, value in {"link": link, "note": note, "revision": revision, **extra}.items()
        if value is not None
    }
    files = {"file": (file[0], file[1], "application/octet-stream")} if file else None
    return await api(
        as_trainee(world),
        "PUT",
        f"{TRAINEE}/probation-tasks/{task_id}/submission",
        data=data,
        files=files,
    )


async def review(api, world, task_id, **body):
    return await api(
        as_manager(world), "POST", f"{MANAGER}/probation-tasks/{task_id}/review", json=body
    )


async def test_trainee_sees_own_probation_only(api, world, apply_cleanup, session_factory):
    task = await create_task(api, world)
    mine = await api(as_trainee(world), "GET", f"{TRAINEE}/probation")
    assert mine.status_code == 200, mine.text
    assert mine.headers["cache-control"] == "private, no-store"
    assert [t["id"] for t in mine.json()["tasks"]] == [task["id"]]
    assert mine.json()["job_title"] == "Lập trình viên Backend"

    other = await make_world(session_factory)
    stranger = await api(
        as_trainee(world),
        "GET",
        f"{TRAINEE}/probation-tasks/{(await create_task(api, other))['id']}/attachments/0",
    )
    assert stranger.status_code == 404
    assert (await api(as_manager(world), "GET", f"{TRAINEE}/probation")).status_code == 403


async def test_submit_link_file_and_update(api, world, session_factory):
    task = await create_task(api, world)
    assert (await submit(api, world, task["id"])).status_code == 422  # nothing submitted
    bad_link = await submit(api, world, task["id"], link="javascript:alert(1)")
    assert bad_link.status_code == 422
    assert (
        await submit(api, world, task["id"], link="https://x", note="n" * 1001)
    ).status_code == 422

    first = await submit(api, world, task["id"], link=" https://git.cty.vn/bai1 ", note="Xong")
    assert first.status_code == 200, first.text
    sub = first.json()["submission"]
    assert (sub["content_link"], sub["note"], sub["revision"], sub["late"]) == (
        "https://git.cty.vn/bai1",
        "Xong",
        1,
        False,
    )
    assert [r.to_email for r in await outbox_rows(session_factory, "PROBATION_TASK_SUBMITTED")] == [
        await scalar(session_factory, "SELECT email FROM accounts WHERE id=:m", m=world["manager"])
    ]

    stale = await submit(api, world, task["id"], link="https://x", revision=5)
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "version_conflict")

    # PUT replaces link and note as sent; the stored file is kept unless replaced/removed.
    with_file = await submit(
        api,
        world,
        task["id"],
        revision=1,
        link="https://git.cty.vn/bai1",
        file=("bai-lam.pdf", PDF),
    )
    assert with_file.status_code == 200, with_file.text
    sub = with_file.json()["submission"]
    assert (sub["revision"], sub["file_name"], sub["content_link"], sub["note"]) == (
        2,
        "bai-lam.pdf",
        "https://git.cty.vn/bai1",
        None,
    )
    [first_key] = api.storage.blobs

    replaced = await submit(api, world, task["id"], revision=2, file=("v2.pdf", PDF + b"v2"))
    assert replaced.json()["submission"]["file_name"] == "v2.pdf"
    assert replaced.json()["submission"]["content_link"] is None
    assert first_key in api.storage.deleted
    kept = await submit(api, world, task["id"], revision=3, note="Bổ sung ghi chú")
    assert (kept.json()["submission"]["file_name"], kept.json()["submission"]["revision"]) == (
        "v2.pdf",
        4,
    )

    for who, prefix in ((as_trainee(world), TRAINEE), (as_manager(world), MANAGER)):
        download = await api(who, "GET", f"{prefix}/probation-tasks/{task['id']}/submission/file")
        assert (download.status_code, download.content) == (200, PDF + b"v2")

    only_file_removed = await submit(api, world, task["id"], revision=4, remove_file="true")
    assert only_file_removed.json()["error"]["code"] == "submission_empty"
    removed = await submit(api, world, task["id"], revision=4, link="https://x", remove_file="true")
    assert removed.json()["submission"]["file_name"] is None
    assert len(api.storage.blobs) == 0
    assert await audit_count(session_factory, "probation.task_submitted") == 5


async def test_late_submission_is_flagged(api, world, session_factory):
    task = await create_task(api, world)
    async with session_factory.begin() as session:
        await session.execute(
            text("UPDATE probation_tasks SET due_at = now() - interval '1 hour' WHERE id=:t"),
            {"t": task["id"]},
        )
    late = await submit(api, world, task["id"], link="https://x")
    assert late.json()["submission"]["late"] is True
    detail = await api(as_trainee(world), "GET", f"{TRAINEE}/probation")
    assert detail.json()["summary"]["late"] == 1


async def test_review_rules(api, world, session_factory):
    task = await create_task(api, world)
    assert (await review(api, world, task["id"], result="PASS", revision=1)).status_code == 409
    await submit(api, world, task["id"], link="https://x")
    no_comment = await review(api, world, task["id"], result="FAIL", comment="  ", revision=1)
    assert no_comment.status_code == 422
    await submit(api, world, task["id"], link="https://y", revision=1)  # trainee replaced it
    changed = await review(api, world, task["id"], result="PASS", revision=1)
    assert (changed.status_code, changed.json()["error"]["code"]) == (409, "submission_changed")
    other = principal(world["other_manager"], "DEPT_MANAGER")
    assert (
        await api(
            other,
            "POST",
            f"{MANAGER}/probation-tasks/{task['id']}/review",
            json={"result": "PASS", "revision": 2},
        )
    ).status_code == 404

    passed = await review(api, world, task["id"], result="FAIL", comment="Thiếu test", revision=2)
    assert passed.status_code == 200, passed.text
    sub = passed.json()["submission"]
    assert (sub["result"], sub["review_comment"]) == ("FAIL", "Thiếu test")
    rows = await outbox_rows(session_factory, "PROBATION_TASK_REVIEWED")
    assert [r.to_email for r in rows] == [world["trainee_email"]]
    assert await audit_count(session_factory, "probation.task_reviewed") == 1

    again = await review(api, world, task["id"], result="PASS", revision=2)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "already_reviewed")
    locked = await submit(api, world, task["id"], link="https://z", revision=2)
    assert (locked.status_code, locked.json()["error"]["code"]) == (409, "task_reviewed")
    summary = (
        await api(as_manager(world), "GET", f"{MANAGER}/probations/{world['probation']}")
    ).json()["summary"]
    assert (summary["total"], summary["failed"], summary["pending_review"]) == (1, 1, 0)


# ---- summary and conclusion -------------------------------------------------------------


async def conclude(api, world, **body):
    return await api(
        as_manager(world),
        "POST",
        f"{MANAGER}/probations/{world['probation']}/conclusion",
        json={"result": "PASSED", "note": "Hoàn thành tốt", "version": 1, **body},
    )


async def ending_today(session_factory):
    today = (datetime.now(UTC) + COMPANY_TZ_OFFSET).date()
    return await make_world(session_factory, start=today - timedelta(days=30), days=30)


async def test_summary_counts(api, world, session_factory):
    ids = [(await create_task(api, world, title=f"Task {n}"))["id"] for n in range(6)]
    passed, failed, pending, overdue, deleted, late = ids
    for task_id in (passed, failed, pending, late):
        assert (await submit(api, world, task_id, link="https://x")).status_code == 200
    await review(api, world, passed, result="PASS", revision=1)
    await review(api, world, failed, result="FAIL", comment="Chưa đạt", revision=1)
    await api(
        as_manager(world),
        "DELETE",
        f"{MANAGER}/probation-tasks/{deleted}",
        json={"reason": "Giao nhầm", "version": 1},
    )
    async with session_factory.begin() as session:
        await session.execute(
            text(
                "UPDATE probation_tasks SET due_at = now() - interval '1 day' WHERE id = ANY(:ids)"
            ),
            {"ids": [overdue, late]},
        )
    expected = {
        "total": 5,
        "passed": 1,
        "failed": 1,
        "pending_review": 2,
        "not_submitted": 1,
        "overdue": 1,
        "late": 1,
    }
    manager_view = await api(as_manager(world), "GET", f"{MANAGER}/probations/{world['probation']}")
    trainee_view = await api(as_trainee(world), "GET", f"{TRAINEE}/probation")
    assert manager_view.json()["summary"] == expected
    assert trainee_view.json()["summary"] == expected


async def test_conclusion_window_and_pending_reviews(api, world, apply_cleanup, session_factory):
    early = await conclude(api, world)
    assert (early.status_code, early.json()["error"]["code"]) == (422, "conclusion_too_early")
    detail = (
        await api(as_manager(world), "GET", f"{MANAGER}/probations/{world['probation']}")
    ).json()
    assert detail["conclusion"]["can_conclude"] is False
    assert date.fromisoformat(detail["conclusion"]["opens_on"]) < world["end_date"]

    ending = await ending_today(session_factory)
    task = await create_task(api, ending, due_at=today_end())
    await submit(api, ending, task["id"], link="https://x")
    pending = await conclude(api, ending)
    assert (pending.status_code, pending.json()["error"]["code"]) == (422, "pending_review")
    assert (await conclude(api, ending, note="  ")).status_code == 422
    assert (await conclude(api, ending, note="x" * 2001)).status_code == 422
    view = (
        await api(as_manager(ending), "GET", f"{MANAGER}/probations/{ending['probation']}")
    ).json()
    assert view["conclusion"]["can_conclude"] is False
    assert view["conclusion"]["blocked_reason"]


async def test_conclusion_locks_probation_and_notifies(api, apply_cleanup, session_factory):
    world = await ending_today(session_factory)
    task = await create_task(api, world, due_at=today_end())
    await submit(api, world, task["id"], link="https://x")
    await review(api, world, task["id"], result="PASS", revision=1)
    unsubmitted = await create_task(api, world, title="Chưa nộp", due_at=today_end())
    async with session_factory.begin() as session:
        hr_email = await session.scalar(
            text("SELECT email FROM accounts WHERE id=:h"), {"h": world["hr"]}
        )

    stale = await conclude(api, world, version=7)
    assert (stale.status_code, stale.json()["error"]["code"]) == (409, "version_conflict")
    other = principal(world["other_manager"], "DEPT_MANAGER")
    assert (
        await api(
            other,
            "POST",
            f"{MANAGER}/probations/{world['probation']}/conclusion",
            json={"result": "PASSED", "note": "x", "version": 1},
        )
    ).status_code == 404

    done = await conclude(api, world, result="FAILED", note="Chưa đạt yêu cầu vị trí")
    assert done.status_code == 200, done.text
    body = done.json()
    assert (body["status"], body["version"], body["conclusion_note"]) == (
        "FAILED",
        2,
        "Chưa đạt yêu cầu vị trí",
    )
    assert body["conclusion"]["can_conclude"] is False
    async with session_factory() as session:
        app_status = await session.scalar(
            text("SELECT status::text FROM applications WHERE id=:a"), {"a": world["application"]}
        )
    assert app_status == "PROBATION_FAILED"
    rows = await outbox_rows(session_factory, "PROBATION_CONCLUDED")
    by_email = {row.to_email: row.body for row in rows}
    assert set(by_email) == {world["trainee_email"], hr_email}
    assert "Chưa đạt yêu cầu vị trí" in by_email[world["trainee_email"]]
    assert "Chưa đạt yêu cầu vị trí" not in by_email[hr_email]
    assert await audit_count(session_factory, "probation.concluded") == 1

    # Everything is read-only after the conclusion.
    path = f"{MANAGER}/probations/{world['probation']}/tasks"
    assert (
        await api(as_manager(world), "POST", path, json=task_body(due_at=today_end()))
    ).status_code == 409
    assert (await submit(api, world, unsubmitted["id"], link="https://x")).status_code == 409
    again = await conclude(api, world, version=2)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "probation_concluded")
    trainee_view = await api(as_trainee(world), "GET", f"{TRAINEE}/probation")
    assert trainee_view.json()["status"] == "FAILED"


async def test_full_flow_provision_assign_submit_review_conclude(
    api, apply_cleanup, session_factory, email_outbox
):
    from test_trainee_provisioning import COMPANY_EMAIL, accepted, provision

    offer_world, _ = await accepted(api, session_factory, email_outbox)
    assert (await provision(api, offer_world)).status_code == 201
    today = (datetime.now(UTC) + COMPANY_TZ_OFFSET).date()
    async with session_factory.begin() as session:
        trainee = await session.scalar(
            text("SELECT id FROM accounts WHERE email=:e"), {"e": COMPANY_EMAIL}
        )
        probation = await session.scalar(
            text("SELECT id FROM probations WHERE trainee_id=:t"), {"t": trainee}
        )
        # Thời gian trôi tới ngày kết thúc thử việc.
        await session.execute(
            text("UPDATE probations SET start_date = :s, end_date = :e WHERE id=:p"),
            {"p": probation, "s": today - timedelta(days=30), "e": today},
        )
    world = {"manager": offer_world["manager"], "trainee": trainee, "probation": probation}
    task = await create_task(api, world, due_at=today_end())
    submitted = await submit(
        api, world, task["id"], link="https://git.cty.vn/bai", file=("bai.pdf", PDF)
    )
    assert submitted.status_code == 200, submitted.text
    reviewed = await review(api, world, task["id"], result="PASS", comment="Tốt", revision=1)
    assert reviewed.status_code == 200, reviewed.text
    concluded = await conclude(api, world, version=4)
    assert concluded.status_code == 200, concluded.text
    assert concluded.json()["status"] == "PASSED"
    async with session_factory() as session:
        status = await session.scalar(
            text("SELECT status::text FROM applications WHERE id=:a"),
            {"a": offer_world["application"]},
        )
    assert status == "PROBATION_PASSED"


# ---- round D2: Admin is told when a trainee passes (BR44) -------------------------------


async def test_seeded_templates_include_d2_codes(db_session):
    codes = set(
        await db_session.scalars(
            text(
                "SELECT code FROM email_templates WHERE code IN ('PROBATION_PASSED_ADMIN',"
                " 'PROBATION_CONCLUSION_REMINDER', 'PROBATION_CONCLUSION_OVERDUE',"
                " 'PROBATION_TASK_DUE_REMINDER')"
            )
        )
    )
    assert len(codes) == 4


@pytest.mark.parametrize(("result", "admin_mails"), [("PASSED", 1), ("FAILED", 0)])
async def test_passed_conclusion_emails_admin_without_note(
    api, apply_cleanup, session_factory, result, admin_mails
):
    world = await ending_today(session_factory)
    async with session_factory.begin() as session:
        admin = await insert_account(session, roles=[], account_type="ADMIN")
        admin_email = await session.scalar(
            text("SELECT email FROM accounts WHERE id=:a"), {"a": admin}
        )
    done = await conclude(api, world, result=result, note="Nhận xét bí mật của quản lý")
    assert done.status_code == 200, done.text
    rows = await outbox_rows(session_factory, "PROBATION_PASSED_ADMIN")
    assert len(rows) == admin_mails
    for row in rows:
        assert row.to_email == admin_email
        assert "Lê Thử Việc" in row.body
        assert "Nhận xét bí mật" not in row.body
        assert "/app/admin/probation-accounts" in row.body
