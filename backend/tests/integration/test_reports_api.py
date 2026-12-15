"""End-to-end integration tests for HR recruitment reports API and snapshot consistency."""

import asyncio
import hashlib
import logging
import uuid
from collections.abc import AsyncIterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from io import BytesIO
from zipfile import ZipFile

import openpyxl
import pytest
from conftest import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    EMPLOYEE_EMAIL,
    EMPLOYEE_PASSWORD,
    TEST_ORIGIN,
)
from httpx import AsyncClient
from pypdf import PdfReader
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.response_links import LinkOutcome, LinkPurpose, ResponseLink
from app.modules.applications.models import AiScoreStatus, Application, ApplicationStatus
from app.modules.candidates.models import Candidate, CvSubmission, ParseStatus, ScanStatus
from app.modules.departments.models import Department
from app.modules.interviews.models import Interview, InterviewResult, InterviewStatus, PassFail
from app.modules.recruitment.models import CriteriaSet, JobPosting, JobStatus

pytestmark = pytest.mark.database

SECRET_CANDIDATE_NAME = "Nguyễn Văn Bí Mật"
SECRET_CANDIDATE_EMAIL = "bi.mat.candidate@example.com"
SECRET_CANDIDATE_PHONE = "0912345678"
SECRET_CV_QUOTE = "SECRET-CV-EVIDENCE-TOKEN-999111"
SECRET_DECLINE_NOTE = "Gọi tôi số 0987654321 secret-decline-contact@example.com"


@pytest.fixture
async def reports_cleanup(clean_database, session_factory) -> AsyncIterator[None]:
    # accounts.department_id references departments: TRUNCATE ... departments CASCADE would
    # also empty accounts and the email templates the account fixtures need.
    cleanup_sql = (
        text(
            "TRUNCATE TABLE response_links, interview_results, interviews, applications, "
            "cv_submissions, candidates, criteria_sets, job_postings CASCADE"
        ),
        text("UPDATE accounts SET department_id = NULL WHERE department_id IS NOT NULL"),
        text("DELETE FROM departments"),
    )
    async with session_factory() as session:
        for statement in cleanup_sql:
            await session.execute(statement)
        await session.commit()
    yield
    async with session_factory() as session:
        for statement in cleanup_sql:
            await session.execute(statement)
        await session.commit()


async def _login(client: AsyncClient, email: str, password: str) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": password},
        headers={"Origin": TEST_ORIGIN},
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}", "Origin": TEST_ORIGIN}


async def _seed_org_and_jobs(session: AsyncSession, hr_id: uuid.UUID) -> dict[str, int]:
    d_eng = Department(name="Engineering")
    d_ops = Department(name="+SUM(1,1)")
    session.add_all([d_eng, d_ops])
    await session.flush()

    j_be = JobPosting(
        title="Backend Engineer",
        department_id=d_eng.id,
        status=JobStatus.DRAFT,
        description="Backend",
        requirements="Python",
        headcount=2,
        work_mode="Onsite",
        location="HN",
        deadline=date(2027, 1, 1),
        created_by=hr_id,
    )
    j_fe = JobPosting(
        title="=1+1",
        department_id=d_ops.id,
        status=JobStatus.DRAFT,
        description="Frontend",
        requirements="React",
        headcount=1,
        work_mode="Hybrid",
        location="HN",
        deadline=date(2027, 1, 1),
        created_by=hr_id,
    )
    session.add_all([j_be, j_fe])
    await session.flush()

    cs_be_v1 = CriteriaSet(
        job_id=j_be.id,
        version_no=1,
        auto_invite_threshold=Decimal("70.00"),
        created_by=hr_id,
    )
    cs_be_v2 = CriteriaSet(
        job_id=j_be.id,
        version_no=2,
        auto_invite_threshold=Decimal("80.00"),
        created_by=hr_id,
    )
    cs_fe_v1 = CriteriaSet(
        job_id=j_fe.id,
        version_no=1,
        auto_invite_threshold=Decimal("65.00"),
        created_by=hr_id,
    )
    session.add_all([cs_be_v1, cs_be_v2, cs_fe_v1])
    await session.flush()

    j_be.current_criteria_set_id = cs_be_v2.id
    j_be.status = JobStatus.OPEN
    j_fe.current_criteria_set_id = cs_fe_v1.id
    j_fe.status = JobStatus.OPEN
    await session.flush()

    return {
        "d_eng": d_eng.id,
        "d_ops": d_ops.id,
        "j_be": j_be.id,
        "j_fe": j_fe.id,
        "cs_be_v1": cs_be_v1.id,
        "cs_be_v2": cs_be_v2.id,
        "cs_fe_v1": cs_fe_v1.id,
    }


async def _add_application(
    session: AsyncSession,
    *,
    idx: int,
    job_id: int,
    criteria_set_id: int | None,
    submitted_at: datetime,
    status: ApplicationStatus,
    ai_status: AiScoreStatus,
    ai_total_score: Decimal | None = None,
    ai_recommendation: str | None = None,
    ai_scored_at: datetime | None = None,
    decided_by: uuid.UUID | None = None,
    candidate_name: str | None = None,
    candidate_email: str | None = None,
    candidate_phone: str | None = None,
) -> Application:
    cand = Candidate(
        email=candidate_email or f"cand{idx}@example.com",
        full_name=candidate_name or f"Ứng Viên {idx}",
        phone=candidate_phone or f"09{idx:08d}"[:10],
        created_at=submitted_at,
    )
    session.add(cand)
    await session.flush()

    sub = CvSubmission(
        candidate_id=cand.id,
        cv_storage_key=f"cv-{idx}-{uuid.uuid4().hex[:8]}",
        cv_original_name=f"cv_{idx}.pdf",
        cv_mime_type="application/pdf",
        cv_size_bytes=1024,
        cv_sha256=hashlib.sha256(f"cv-{idx}".encode()).hexdigest(),
        cv_scan_status=ScanStatus.CLEAN,
        consent_at=submitted_at,
        consent_policy_ver="v1",
        parse_status=ParseStatus.PARSED,
        parsed_data={"skills": ["Python"]},
        created_at=submitted_at,
        expires_at=submitted_at + timedelta(hours=24),
    )
    session.add(sub)
    await session.flush()

    ai_result = None
    if ai_recommendation is not None or ai_scored_at is not None:
        ai_result = {
            "recommendation": ai_recommendation,
            "scored_at": ai_scored_at.isoformat() if ai_scored_at else None,
            "evidence_quote": SECRET_CV_QUOTE,
        }

    kwargs: dict = {}
    if ai_result is not None:
        kwargs["ai_result"] = ai_result

    app_row = Application(
        candidate_id=cand.id,
        job_id=job_id,
        submission_id=sub.id,
        status=status,
        submitted_at=submitted_at,
        criteria_set_id=criteria_set_id,
        ai_status=ai_status,
        ai_total_score=ai_total_score,
        decided_by=decided_by if status is ApplicationStatus.REJECTED else None,
        decided_at=submitted_at + timedelta(hours=3)
        if status is ApplicationStatus.REJECTED
        else None,
        reject_reason_code="NOT_FIT" if status is ApplicationStatus.REJECTED else None,
        updated_at=submitted_at,
        **kwargs,
    )
    session.add(app_row)
    await session.flush()
    return app_row


async def _add_interview(
    session: AsyncSession,
    *,
    application_id: int,
    interviewer_id: uuid.UUID,
    hr_id: uuid.UUID,
    start_at: datetime,
    created_at: datetime,
    status: InterviewStatus,
    decline_reason: str | None = None,
) -> Interview:
    iv = Interview(
        application_id=application_id,
        interviewer_id=interviewer_id,
        start_at=start_at,
        end_at=start_at + timedelta(hours=1),
        status=status,
        auto_scheduled=False,
        decline_reason=decline_reason,
        created_by=hr_id,
        created_at=created_at,
    )
    session.add(iv)
    await session.flush()
    return iv


async def _add_confirm_link(
    session: AsyncSession,
    *,
    application_id: int,
    interview_id: int,
    created_at: datetime,
    outcome: LinkOutcome | None,
) -> ResponseLink:
    link = ResponseLink(
        token_hash=hashlib.sha256(uuid.uuid4().bytes).hexdigest(),
        purpose=LinkPurpose.CONFIRM_INTERVIEW,
        application_id=application_id,
        interview_id=interview_id,
        created_at=created_at,
        expires_at=created_at + timedelta(days=2),
        used_at=created_at + timedelta(hours=1) if outcome is not None else None,
        outcome=outcome,
    )
    session.add(link)
    await session.flush()
    return link


async def test_reports_rbac_and_filter_validation(
    app_client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    employee_account,
    admin_account,
    active_account_factory,
    reports_cleanup,
) -> None:
    # Unauthenticated -> 401 invalid_session
    for path in (
        "/api/v1/reports/filters",
        "/api/v1/reports/ai-screening",
        "/api/v1/reports/funnel",
        "/api/v1/reports/ai-screening/export?format=xlsx",
    ):
        r = await app_client.get(path)
        assert r.status_code == 401
        assert r.json()["error"]["code"] == "invalid_session"

    # Non-HR roles (ADMIN, INTERVIEWER, DEPT_MANAGER, PROBATION) -> 403 forbidden
    interviewer = await active_account_factory("iv@sis.hust.edu.vn", ["INTERVIEWER"])
    manager = await active_account_factory("mgr@sis.hust.edu.vn", ["DEPT_MANAGER"])
    probation = await active_account_factory("prob@sis.hust.edu.vn", ["PROBATION"])

    for email, pwd in (
        (ADMIN_EMAIL, ADMIN_PASSWORD),
        (interviewer.email, EMPLOYEE_PASSWORD),
        (manager.email, EMPLOYEE_PASSWORD),
        (probation.email, EMPLOYEE_PASSWORD),
    ):
        hdrs = await _login(app_client, email, pwd)
        for path in (
            "/api/v1/reports/filters",
            "/api/v1/reports/ai-screening",
            "/api/v1/reports/funnel",
            "/api/v1/reports/funnel/export?format=pdf",
        ):
            r = await app_client.get(path, headers=hdrs)
            assert r.status_code == 403, f"Expected 403 for {email} on {path}: {r.status_code}"
            assert r.json()["error"]["code"] == "forbidden"

    # Seed departments/jobs for HR filter validation tests
    async with session_factory() as session:
        ids = await _seed_org_and_jobs(session, employee_account.id)
        await session.commit()

    hr_hdrs = await _login(app_client, EMPLOYEE_EMAIL, EMPLOYEE_PASSWORD)

    # Filter options endpoint
    rf = await app_client.get("/api/v1/reports/filters", headers=hr_hdrs)
    assert rf.status_code == 200
    fdata = rf.json()
    assert len(fdata["departments"]) == 2
    assert len(fdata["jobs"]) == 2
    assert fdata["default_from_date"] <= fdata["default_to_date"]

    # Validation errors
    cases = [
        (
            "/api/v1/reports/ai-screening?from_date=2026-12-10&to_date=2026-12-01",
            422,
            "invalid_date_range",
        ),
        ("/api/v1/reports/ai-screening?from_date=2026-12-01", 422, "invalid_date_range"),
        ("/api/v1/reports/funnel?to_date=2026-12-10", 422, "invalid_date_range"),
        (
            "/api/v1/reports/ai-screening?from_date=2025-12-01&to_date=2026-12-10",
            422,
            "date_range_too_long",
        ),
        ("/api/v1/reports/ai-screening?department_id=999999", 404, "department_not_found"),
        ("/api/v1/reports/ai-screening?job_id=999999", 404, "job_not_found"),
        (
            f"/api/v1/reports/ai-screening?job_id={ids['j_be']}&criteria_set_id=999999",
            404,
            "criteria_set_not_found",
        ),
        (
            f"/api/v1/reports/ai-screening?department_id={ids['d_eng']}&job_id={ids['j_fe']}",
            422,
            "filter_mismatch",
        ),
        (
            f"/api/v1/reports/ai-screening?job_id={ids['j_be']}&criteria_set_id={ids['cs_fe_v1']}",
            422,
            "filter_mismatch",
        ),
        (
            f"/api/v1/reports/ai-screening?criteria_set_id={ids['cs_be_v1']}",
            422,
            "job_required_for_criteria_set",
        ),
        (
            "/api/v1/reports/ai-screening?group_by=criteria_version",
            422,
            "job_required_for_criteria_breakdown",
        ),
        (
            f"/api/v1/reports/funnel/export?format=xlsx&criteria_set_id={ids['cs_be_v1']}",
            422,
            "invalid_filter_for_report",
        ),
        ("/api/v1/reports/funnel/export?format=pdf&group_by=job", 422, "invalid_filter_for_report"),
    ]
    for url, expected_status, expected_code in cases:
        res = await app_client.get(url, headers=hr_hdrs)
        assert res.status_code == expected_status, f"{url} -> {res.status_code} {res.text}"
        assert res.json()["error"]["code"] == expected_code

    # Empty cohort export -> 409 report_empty and zero audit events
    empty_res = await app_client.get(
        "/api/v1/reports/ai-screening/export?format=xlsx&from_date=2026-01-01&to_date=2026-01-10",
        headers=hr_hdrs,
    )
    assert empty_res.status_code == 409
    assert empty_res.json()["error"]["code"] == "report_empty"
    async with session_factory() as session:
        cnt = await session.scalar(
            text("SELECT count(*) FROM audit_events WHERE action = 'report.exported'")
        )
        assert cnt == 0


async def test_reports_end_to_end_accuracy_privacy_exports_and_audit(
    app_client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    employee_account,
    active_account_factory,
    reports_cleanup,
    caplog: pytest.LogCaptureFixture,
) -> None:
    interviewer = await active_account_factory("iv2@sis.hust.edu.vn", ["INTERVIEWER"])
    base = datetime(2026, 12, 1, 2, 0, tzinfo=UTC)

    async with session_factory() as session:
        ids = await _seed_org_and_jobs(session, employee_account.id)
        j_be, j_fe = ids["j_be"], ids["j_fe"]
        cs_be_v1, cs_be_v2, cs_fe_v1 = ids["cs_be_v1"], ids["cs_be_v2"], ids["cs_fe_v1"]

        # 1: INVITE_RECOMMENDED, PASS (the ONLY PASS in a 12-app cohort -> tests small rate_sample)
        a1 = await _add_application(
            session,
            idx=1,
            job_id=j_be,
            criteria_set_id=cs_be_v2,
            submitted_at=base,
            status=ApplicationStatus.INTERVIEW_PASSED,
            ai_status=AiScoreStatus.SCORED,
            ai_total_score=Decimal("88.00"),
            ai_recommendation="INVITE_RECOMMENDED",
            ai_scored_at=base + timedelta(hours=2),
            candidate_name=SECRET_CANDIDATE_NAME,
            candidate_email=SECRET_CANDIDATE_EMAIL,
            candidate_phone=SECRET_CANDIDATE_PHONE,
        )
        iv1 = await _add_interview(
            session,
            application_id=a1.id,
            interviewer_id=interviewer.id,
            hr_id=employee_account.id,
            start_at=base + timedelta(days=2),
            created_at=base + timedelta(hours=10),
            status=InterviewStatus.COMPLETED,
        )
        session.add(
            InterviewResult(
                interview_id=iv1.id,
                result=PassFail.PASS,
                no_show=False,
                entered_by=interviewer.id,
                entered_at=base + timedelta(days=2, hours=2),
            )
        )

        # 2: CONSIDER, recorded FAIL
        a2 = await _add_application(
            session,
            idx=2,
            job_id=j_be,
            criteria_set_id=cs_be_v2,
            submitted_at=base,
            status=ApplicationStatus.INTERVIEW_FAILED,
            ai_status=AiScoreStatus.SCORED,
            ai_total_score=Decimal("68.00"),
            ai_recommendation="CONSIDER",
            ai_scored_at=base + timedelta(hours=3),
        )
        iv2 = await _add_interview(
            session,
            application_id=a2.id,
            interviewer_id=interviewer.id,
            hr_id=employee_account.id,
            start_at=base + timedelta(days=3),
            created_at=base + timedelta(hours=12),
            status=InterviewStatus.COMPLETED,
        )
        session.add(
            InterviewResult(
                interview_id=iv2.id,
                result=PassFail.FAIL,
                no_show=False,
                entered_by=interviewer.id,
                entered_at=base + timedelta(days=3, hours=2),
            )
        )

        # 3: LOW_SCORE, HR override -> NO_SHOW
        a3 = await _add_application(
            session,
            idx=3,
            job_id=j_be,
            criteria_set_id=cs_be_v1,
            submitted_at=base,
            status=ApplicationStatus.INTERVIEW_FAILED,
            ai_status=AiScoreStatus.SCORED,
            ai_total_score=Decimal("25.00"),
            ai_recommendation="LOW_SCORE",
            ai_scored_at=base + timedelta(hours=1),
        )
        iv3 = await _add_interview(
            session,
            application_id=a3.id,
            interviewer_id=interviewer.id,
            hr_id=employee_account.id,
            start_at=base + timedelta(days=4),
            created_at=base + timedelta(hours=14),
            status=InterviewStatus.COMPLETED,
        )
        session.add(
            InterviewResult(
                interview_id=iv3.id,
                result=None,
                no_show=True,
                entered_by=interviewer.id,
                entered_at=base + timedelta(days=4, hours=2),
            )
        )

        # 4: INTERVIEW_FAILED WITHOUT InterviewResult -> interview_outcome_unknown_count = 1
        a4 = await _add_application(
            session,
            idx=4,
            job_id=j_be,
            criteria_set_id=cs_be_v1,
            submitted_at=base,
            status=ApplicationStatus.INTERVIEW_FAILED,
            ai_status=AiScoreStatus.SCORED,
            ai_total_score=Decimal("74.00"),
            ai_recommendation="CONSIDER",
            ai_scored_at=base + timedelta(hours=2),
        )
        await _add_interview(
            session,
            application_id=a4.id,
            interviewer_id=interviewer.id,
            hr_id=employee_account.id,
            start_at=base + timedelta(days=5),
            created_at=base + timedelta(hours=16),
            status=InterviewStatus.COMPLETED,
        )

        # 5: Candidate declined with SENSITIVE free-text decline_reason (must NEVER leak!)
        a5 = await _add_application(
            session,
            idx=5,
            job_id=j_fe,
            criteria_set_id=cs_fe_v1,
            submitted_at=base,
            status=ApplicationStatus.INTERVIEW_DECLINED,
            ai_status=AiScoreStatus.SCORED,
            ai_total_score=Decimal("78.00"),
            ai_recommendation="INVITE_RECOMMENDED",
            ai_scored_at=base + timedelta(hours=2),
        )
        iv5 = await _add_interview(
            session,
            application_id=a5.id,
            interviewer_id=interviewer.id,
            hr_id=employee_account.id,
            start_at=base + timedelta(days=6),
            created_at=base + timedelta(hours=18),
            status=InterviewStatus.CANCELLED,
            decline_reason=SECRET_DECLINE_NOTE,
        )
        await _add_confirm_link(
            session,
            application_id=a5.id,
            interview_id=iv5.id,
            created_at=base + timedelta(hours=18),
            outcome=LinkOutcome.DECLINED,
        )

        # 6: Candidate no-response via EXPIRED response link
        a6 = await _add_application(
            session,
            idx=6,
            job_id=j_fe,
            criteria_set_id=cs_fe_v1,
            submitted_at=base,
            status=ApplicationStatus.INTERVIEW_DECLINED,
            ai_status=AiScoreStatus.SCORED,
            ai_total_score=Decimal("62.00"),
            ai_recommendation="CONSIDER",
            ai_scored_at=base + timedelta(hours=2),
        )
        iv6 = await _add_interview(
            session,
            application_id=a6.id,
            interviewer_id=interviewer.id,
            hr_id=employee_account.id,
            start_at=base + timedelta(days=7),
            created_at=base + timedelta(hours=20),
            status=InterviewStatus.CANCELLED,
            decline_reason="Không phản hồi trong thời hạn",
        )
        await _add_confirm_link(
            session,
            application_id=a6.id,
            interview_id=iv6.id,
            created_at=base + timedelta(hours=20),
            outcome=LinkOutcome.EXPIRED,
        )

        # 7: Invite -> HR cancel -> HR reject (ever_invited=True, rejected_after_invitation_count=1)
        a7 = await _add_application(
            session,
            idx=7,
            job_id=j_be,
            criteria_set_id=cs_be_v2,
            submitted_at=base,
            status=ApplicationStatus.REJECTED,
            ai_status=AiScoreStatus.SCORED,
            ai_total_score=Decimal("30.00"),
            ai_recommendation="LOW_SCORE",
            ai_scored_at=base + timedelta(hours=2),
            decided_by=employee_account.id,
        )
        await _add_interview(
            session,
            application_id=a7.id,
            interviewer_id=interviewer.id,
            hr_id=employee_account.id,
            start_at=base + timedelta(days=8),
            created_at=base + timedelta(hours=22),
            status=InterviewStatus.CANCELLED,
        )

        # 8: Invite -> HR cancel -> re-invite (2 interviews, counted ONCE in INVITED!)
        a8 = await _add_application(
            session,
            idx=8,
            job_id=j_be,
            criteria_set_id=cs_be_v2,
            submitted_at=base,
            status=ApplicationStatus.INTERVIEW_INVITED,
            ai_status=AiScoreStatus.SCORED,
            ai_total_score=Decimal("82.00"),
            ai_recommendation="INVITE_RECOMMENDED",
            ai_scored_at=base + timedelta(hours=2),
        )
        await _add_interview(
            session,
            application_id=a8.id,
            interviewer_id=interviewer.id,
            hr_id=employee_account.id,
            start_at=base + timedelta(days=9),
            created_at=base + timedelta(hours=6),
            status=InterviewStatus.CANCELLED,
        )
        await _add_interview(
            session,
            application_id=a8.id,
            interviewer_id=interviewer.id,
            hr_id=employee_account.id,
            start_at=base + timedelta(days=10),
            created_at=base + timedelta(hours=40),
            status=InterviewStatus.SCHEDULED,
        )

        # 9: Invite -> HR cancel -> returned to PENDING_HR_REVIEW (returned_to_review_count=1)
        a9 = await _add_application(
            session,
            idx=9,
            job_id=j_be,
            criteria_set_id=cs_be_v2,
            submitted_at=base,
            status=ApplicationStatus.PENDING_HR_REVIEW,
            ai_status=AiScoreStatus.SCORED,
            ai_total_score=Decimal("55.00"),
            ai_recommendation="REVIEW_REQUIRED",
            ai_scored_at=base + timedelta(hours=2),
        )
        await _add_interview(
            session,
            application_id=a9.id,
            interviewer_id=interviewer.id,
            hr_id=employee_account.id,
            start_at=base + timedelta(days=11),
            created_at=base + timedelta(hours=24),
            status=InterviewStatus.CANCELLED,
        )

        # 10: Rejected at screening (never invited), NEEDS_REVIEW
        await _add_application(
            session,
            idx=10,
            job_id=j_be,
            criteria_set_id=cs_be_v2,
            submitted_at=base,
            status=ApplicationStatus.REJECTED,
            ai_status=AiScoreStatus.NEEDS_REVIEW,
            ai_total_score=None,
            ai_recommendation="REVIEW_REQUIRED",
            ai_scored_at=None,
            decided_by=employee_account.id,
        )

        # 11: Pending HR review (never invited), FAILED
        await _add_application(
            session,
            idx=11,
            job_id=j_fe,
            criteria_set_id=cs_fe_v1,
            submitted_at=base,
            status=ApplicationStatus.PENDING_HR_REVIEW,
            ai_status=AiScoreStatus.FAILED,
        )

        # 12: Pending AI scoring (SCORING / PENDING)
        await _add_application(
            session,
            idx=12,
            job_id=j_fe,
            criteria_set_id=cs_fe_v1,
            submitted_at=base,
            status=ApplicationStatus.SCORING,
            ai_status=AiScoreStatus.PENDING,
        )

        await session.commit()

    # Verify repository SQL projection never selects decline_reason or candidate PII!
    from app.modules.reports import repository as reports_repo

    async with session_factory() as session:
        stmt = reports_repo.build_cohort_query(
            start_utc=datetime(2026, 11, 30, 17, 0, tzinfo=UTC),
            end_utc=datetime(2026, 12, 11, 17, 0, tzinfo=UTC),
            department_id=None,
            job_id=None,
            criteria_set_id=None,
        )
        selected_names = [col.key for col in stmt.selected_columns]
        assert "latest_interview_is_expiry_decline" in selected_names
        for forbidden in ("decline_reason", "full_name", "email", "phone", "ai_result"):
            assert forbidden not in selected_names
        rows = await reports_repo.fetch_cohort_applications(
            session,
            start_utc=datetime(2026, 11, 30, 17, 0, tzinfo=UTC),
            end_utc=datetime(2026, 12, 11, 17, 0, tzinfo=UTC),
            department_id=None,
            job_id=None,
            criteria_set_id=None,
        )
        assert len(rows) == 12
        assert SECRET_DECLINE_NOTE not in repr(rows)

    hr_hdrs = await _login(app_client, EMPLOYEE_EMAIL, EMPLOYEE_PASSWORD)

    with caplog.at_level(logging.DEBUG):
        # 1. AI Screening JSON
        r_ai = await app_client.get(
            "/api/v1/reports/ai-screening?from_date=2026-12-01&to_date=2026-12-10",
            headers=hr_hdrs,
        )
        assert r_ai.status_code == 200, r_ai.text
        ai_json = r_ai.json()
        assert ai_json["summary"]["total_applications"] == 12
        assert ai_json["summary"]["is_small_sample"] is False
        assert ai_json["summary"]["invite_recommended_interview_pass_rate"] == "100.00"
        assert ai_json["summary"]["rate_samples"]["invite_recommended_interview_pass_rate"] == {
            "sample_count": 1,
            "is_small_sample": True,
        }
        consider = next(
            c for c in ai_json["recommendation_cohorts"] if c["recommendation"] == "CONSIDER"
        )
        assert consider["interview_outcome_unknown_count"] == 1
        assert consider["interview_attended_count"] == 1
        assert consider["interview_failed_count"] == 1

        # 2. Funnel JSON
        r_fn = await app_client.get(
            "/api/v1/reports/funnel?from_date=2026-12-01&to_date=2026-12-10",
            headers=hr_hdrs,
        )
        assert r_fn.status_code == 200, r_fn.text
        fn_json = r_fn.json()
        assert fn_json["summary"]["total_applications"] == 12
        assert fn_json["summary"]["invited_count"] == 9  # apps 1..9
        assert fn_json["summary"]["attended_count"] == 2  # apps 1 (PASS) and 2 (FAIL)
        assert fn_json["summary"]["passed_count"] == 1  # app 1
        assert fn_json["summary"]["probation_stage_available"] is False
        drop = fn_json["dropoffs"]
        assert drop == {
            "pending_review_count": 2,  # apps 11, 12
            "rejected_at_screening_count": 1,  # app 10
            "returned_to_review_count": 1,  # app 9
            "rejected_after_invitation_count": 1,  # app 7
            "awaiting_interview_or_result_count": 1,  # app 8
            "candidate_declined_count": 1,  # app 5
            "candidate_no_response_count": 1,  # app 6
            "interview_no_show_count": 1,  # app 3
            "interview_failed_count": 1,  # app 2
            "interview_outcome_unknown_count": 1,  # app 4
        }
        assert sum(drop.values()) + fn_json["summary"]["passed_count"] == 12

        # 3. Exports (4 combinations) + headers + formula safety + privacy + audit
        expected_exports = [
            (
                "ai-screening",
                "xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "bao-cao-ai-screening-2026-12-01-den-2026-12-10.xlsx",
            ),
            (
                "ai-screening",
                "pdf",
                "application/pdf",
                "bao-cao-ai-screening-2026-12-01-den-2026-12-10.pdf",
            ),
            (
                "funnel",
                "xlsx",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                "bao-cao-funnel-2026-12-01-den-2026-12-10.xlsx",
            ),
            (
                "funnel",
                "pdf",
                "application/pdf",
                "bao-cao-funnel-2026-12-01-den-2026-12-10.pdf",
            ),
        ]
        all_exported_text: list[str] = [r_ai.text, r_fn.text]
        for rtype, fmt, mime, fname in expected_exports:
            res = await app_client.get(
                f"/api/v1/reports/{rtype}/export?format={fmt}&from_date=2026-12-01&to_date=2026-12-10",
                headers=hr_hdrs,
            )
            assert res.status_code == 200, res.text
            assert res.headers["content-type"].startswith(mime)
            assert res.headers["cache-control"] == "private, no-store"
            cd = res.headers["content-disposition"]
            assert f'filename="{fname}"' in cd
            assert f"filename*=UTF-8''{fname}" in cd
            assert (
                "content-disposition"
                in res.headers.get("access-control-expose-headers", "").lower()
            )

            if fmt == "xlsx":
                with ZipFile(BytesIO(res.content)) as zf:
                    assert not any("externalLinks" in n for n in zf.namelist())
                wb = openpyxl.load_workbook(BytesIO(res.content), data_only=False)
                for ws in wb.worksheets:
                    for row in ws.iter_rows():
                        for cell in row:
                            assert cell.data_type != "f"
                            if cell.value is not None:
                                all_exported_text.append(str(cell.value))
            else:
                reader = PdfReader(BytesIO(res.content))
                assert len(reader.pages) >= 1
                all_exported_text.append(" ".join((p.extract_text() or "") for p in reader.pages))

    # Zero PII anywhere in JSON, exports, logs, or audit events!
    combined_output = "\n".join(all_exported_text) + "\n" + caplog.text
    for secret in (
        SECRET_CANDIDATE_NAME,
        SECRET_CANDIDATE_EMAIL,
        SECRET_CANDIDATE_PHONE,
        SECRET_CV_QUOTE,
        SECRET_DECLINE_NOTE,
    ):
        assert secret not in combined_output

    async with session_factory() as session:
        events = (
            await session.execute(
                text(
                    "SELECT target_type, target_id, metadata FROM audit_events "
                    "WHERE action = 'report.exported' ORDER BY timestamp"
                )
            )
        ).all()
        assert len(events) == 4
        for target_type, target_id, meta in events:
            assert target_type == "report"
            assert target_id in ("ai-screening", "funnel")
            assert set(meta.keys()) <= {
                "report_type",
                "export_format",
                "from_date",
                "to_date",
                "department_id",
                "job_id",
                "criteria_set_id",
            }
            for secret in (
                SECRET_CANDIDATE_NAME,
                SECRET_CANDIDATE_EMAIL,
                SECRET_CANDIDATE_PHONE,
                SECRET_DECLINE_NOTE,
            ):
                assert secret not in str(meta)


async def test_reports_snapshot_consistency_and_export_failure_writes_no_audit(
    app_client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    employee_account,
    reports_cleanup,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    base = datetime(2026, 12, 1, 2, 0, tzinfo=UTC)
    async with session_factory() as session:
        ids = await _seed_org_and_jobs(session, employee_account.id)
        await _add_application(
            session,
            idx=1,
            job_id=ids["j_be"],
            criteria_set_id=ids["cs_be_v2"],
            submitted_at=base,
            status=ApplicationStatus.PENDING_HR_REVIEW,
            ai_status=AiScoreStatus.SCORED,
            ai_total_score=Decimal("80.00"),
            ai_recommendation="INVITE_RECOMMENDED",
            ai_scored_at=base + timedelta(hours=1),
        )
        await session.commit()

    hr_hdrs = await _login(app_client, EMPLOYEE_EMAIL, EMPLOYEE_PASSWORD)

    # Synchronize mid-request: pause right before fetch_cohort_applications AFTER snapshot
    # has been established by snapshot_timestamp() and filter lookup, commit a new application
    # in an independent session, then resume. REPEATABLE READ must NOT see the new row!
    from app.modules.reports import repository as reports_repo

    entered = asyncio.Event()
    release = asyncio.Event()
    orig_fetch = reports_repo.fetch_cohort_applications
    call_count = 0

    async def barrier_fetch(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            entered.set()
            await release.wait()
        return await orig_fetch(*args, **kwargs)

    monkeypatch.setattr(reports_repo, "fetch_cohort_applications", barrier_fetch)

    req_task = asyncio.create_task(
        app_client.get(
            f"/api/v1/reports/ai-screening?from_date=2026-12-01&to_date=2026-12-10&job_id={ids['j_be']}",
            headers=hr_hdrs,
        )
    )
    try:
        await asyncio.wait_for(entered.wait(), timeout=5)

        # Commit a brand-new application from an independent session while request 1 is mid-flight.
        async with session_factory() as writer:
            await _add_application(
                writer,
                idx=2,
                job_id=ids["j_be"],
                criteria_set_id=ids["cs_be_v2"],
                submitted_at=base + timedelta(hours=1),
                status=ApplicationStatus.REJECTED,
                ai_status=AiScoreStatus.SCORED,
                ai_total_score=Decimal("40.00"),
                ai_recommendation="LOW_SCORE",
                ai_scored_at=base + timedelta(hours=2),
                decided_by=employee_account.id,
            )
            await writer.commit()
    finally:
        release.set()
        r1 = await asyncio.wait_for(req_task, timeout=5)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["summary"]["total_applications"] == 1
    assert sum(row["total_applications"] for row in d1["breakdown"]) == 1

    # Subsequent request sees the committed row (total = 2).
    r2 = await app_client.get(
        f"/api/v1/reports/ai-screening?from_date=2026-12-01&to_date=2026-12-10&job_id={ids['j_be']}",
        headers=hr_hdrs,
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["summary"]["total_applications"] == 2
    assert d2["as_of"] != d1["as_of"]

    # Also verify export runs through the same REPEATABLE READ snapshot path.
    entered_exp = asyncio.Event()
    release_exp = asyncio.Event()
    exp_calls = 0

    async def barrier_fetch_export(*args, **kwargs):
        nonlocal exp_calls
        exp_calls += 1
        if exp_calls == 1:
            entered_exp.set()
            await release_exp.wait()
        return await orig_fetch(*args, **kwargs)

    monkeypatch.setattr(reports_repo, "fetch_cohort_applications", barrier_fetch_export)
    exp_task = asyncio.create_task(
        app_client.get(
            f"/api/v1/reports/ai-screening/export?format=xlsx&from_date=2026-12-01&to_date=2026-12-10&job_id={ids['j_be']}",
            headers=hr_hdrs,
        )
    )
    try:
        await asyncio.wait_for(entered_exp.wait(), timeout=5)
        async with session_factory() as writer:
            await _add_application(
                writer,
                idx=3,
                job_id=ids["j_be"],
                criteria_set_id=ids["cs_be_v2"],
                submitted_at=base + timedelta(hours=2),
                status=ApplicationStatus.PENDING_HR_REVIEW,
                ai_status=AiScoreStatus.SCORED,
                ai_total_score=Decimal("75.00"),
                ai_recommendation="CONSIDER",
                ai_scored_at=base + timedelta(hours=3),
            )
            await writer.commit()
    finally:
        release_exp.set()
        r_exp = await asyncio.wait_for(exp_task, timeout=5)

    assert r_exp.status_code == 200
    wb = openpyxl.load_workbook(BytesIO(r_exp.content), data_only=False)
    ws1 = wb["Tổng quan & Phân bố điểm"]
    # Find "Tổng hồ sơ trong kỳ" row and verify snapshot stayed at 2 (not 3).
    total_val = None
    for row in ws1.iter_rows(values_only=True):
        if row and row[0] == "Tổng hồ sơ trong kỳ":
            total_val = row[1]
            break
    assert total_val == 2

    # Export failure writes ZERO new audit events!
    async with session_factory() as session:
        before_fail_cnt = await session.scalar(
            text("SELECT count(*) FROM audit_events WHERE action = 'report.exported'")
        )
        assert before_fail_cnt == 1

    from app.modules.reports import exporters as reports_exporters

    def boom(*_args, **_kwargs):
        raise RuntimeError("simulated renderer failure")

    monkeypatch.setattr(reports_exporters, "render_ai_screening_xlsx", boom)
    from httpx import ASGITransport

    transport = ASGITransport(app=app_client._transport.app, raise_app_exceptions=False)  # type: ignore[attr-defined]
    async with AsyncClient(transport=transport, base_url="http://testserver") as raw_client:
        r_fail = await raw_client.get(
            "/api/v1/reports/ai-screening/export?format=xlsx&from_date=2026-12-01&to_date=2026-12-10",
            headers=hr_hdrs,
        )
    assert r_fail.status_code == 500
    async with session_factory() as session:
        cnt = await session.scalar(
            text("SELECT count(*) FROM audit_events WHERE action = 'report.exported'")
        )
        assert cnt == before_fail_cnt
