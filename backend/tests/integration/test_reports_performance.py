"""NFR02 performance benchmark for HR recruitment reports over 10,000 applications / 366 days."""

import os
import platform
import sys
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from conftest import EMPLOYEE_EMAIL, EMPLOYEE_PASSWORD, TEST_ORIGIN
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

pytestmark = pytest.mark.database

APP_COUNT = 10_000
FROM_DATE = "2025-12-10"
TO_DATE = "2026-12-10"


@pytest.fixture
async def perf_cleanup(clean_database, session_factory) -> AsyncIterator[None]:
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


def _machine_memory_gb() -> str:
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        for line in meminfo.read_text().splitlines():
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                return f"{kb / (1024 * 1024):.1f} GiB"
    return "unknown"


async def _seed_10k_workload(
    session: AsyncSession,
    *,
    hr_id,
    interviewer_id,
) -> tuple[int, int, dict[str, int]]:
    # 1. 4 departments
    dept_ids = (
        await session.scalars(
            text(
                "INSERT INTO departments (name) "
                "SELECT 'Perf Dept ' || g FROM generate_series(1, 4) g "
                "RETURNING id"
            )
        )
    ).all()

    # 2. 12 job postings (DRAFT first, then CriteriaSets, then OPEN)
    job_ids: list[int] = []
    cs_by_job: dict[int, list[int]] = {}
    for j in range(12):
        dept_id = dept_ids[j % 4]
        job_id = await session.scalar(
            text(
                "INSERT INTO job_postings "
                "(title, department_id, description, requirements, headcount, work_mode, location, "
                " deadline, status, created_by) "
                "VALUES (:title, :dept_id, 'Desc', 'Reqs', 5, 'Hybrid', 'HN', '2027-01-01', "
                "'DRAFT', :hr_id) RETURNING id"
            ),
            {"title": f"Perf Job {j + 1:02d}", "dept_id": dept_id, "hr_id": hr_id},
        )
        assert job_id is not None
        cs1 = await session.scalar(
            text(
                "INSERT INTO criteria_sets (job_id, version_no, auto_invite_threshold, created_by) "
                "VALUES (:job_id, 1, 70.00, :hr_id) RETURNING id"
            ),
            {"job_id": job_id, "hr_id": hr_id},
        )
        cs2 = await session.scalar(
            text(
                "INSERT INTO criteria_sets (job_id, version_no, auto_invite_threshold, created_by) "
                "VALUES (:job_id, 2, 78.00, :hr_id) RETURNING id"
            ),
            {"job_id": job_id, "hr_id": hr_id},
        )
        assert cs1 is not None and cs2 is not None
        await session.execute(
            text(
                "UPDATE job_postings SET current_criteria_set_id = :cs2, status = 'OPEN' "
                "WHERE id = :job_id"
            ),
            {"cs2": cs2, "job_id": job_id},
        )
        job_ids.append(int(job_id))
        cs_by_job[int(job_id)] = [int(cs1), int(cs2)]

    # Build SQL arrays for bulk insert of 10,000 candidates, cv_submissions, applications.
    v1_ids = [cs_by_job[jid][0] for jid in job_ids]
    v2_ids = [cs_by_job[jid][1] for jid in job_ids]

    await session.execute(
        text(
            """
            INSERT INTO candidates (email, full_name, phone, created_at)
            SELECT
                'perf_cand_' || g || '@example.com',
                'Perf Candidate ' || g,
                '09' || lpad((g % 100000000)::text, 8, '0'),
                TIMESTAMPTZ '2025-12-10 01:00:00+00' + ((g - 1) * INTERVAL '52 minutes')
            FROM generate_series(1, :n) g
            """
        ),
        {"n": APP_COUNT},
    )

    await session.execute(
        text(
            """
            WITH cands AS (
                SELECT id, created_at, row_number() OVER (ORDER BY id) AS rn
                FROM candidates
            )
            INSERT INTO cv_submissions (
                candidate_id, cv_storage_key, cv_original_name, cv_mime_type, cv_size_bytes,
                cv_sha256, cv_scan_status, consent_at, consent_policy_ver, parse_status,
                parsed_data, created_at, expires_at
            )
            SELECT
                id,
                'perf-key-' || rn,
                'cv_' || rn || '.pdf',
                'application/pdf',
                2048,
                lpad(md5('perf-' || rn), 64, '0'),
                'CLEAN'::scan_status,
                created_at,
                'v1',
                'PARSED'::parse_status,
                '{"skills": ["Python"]}'::jsonb,
                created_at,
                created_at + INTERVAL '24 hours'
            FROM cands
            """
        )
    )

    # Insert 10,000 applications covering all AI statuses, recommendations, and lifecycle buckets.
    await session.execute(
        text(
            """
            WITH subs AS (
                SELECT
                    s.id AS submission_id,
                    s.candidate_id,
                    s.created_at AS submitted_at,
                    row_number() OVER (ORDER BY s.id) AS rn
                FROM cv_submissions s
            ),
            mapped AS (
                SELECT
                    submission_id,
                    candidate_id,
                    submitted_at,
                    rn,
                    (CAST(:job_ids AS bigint[]))[((rn - 1) % 12) + 1] AS job_id,
                    CASE WHEN rn % 2 = 0
                        THEN (CAST(:v2_ids AS bigint[]))[((rn - 1) % 12) + 1]
                        ELSE (CAST(:v1_ids AS bigint[]))[((rn - 1) % 12) + 1]
                    END AS criteria_set_id,
                    (rn % 20) AS bucket
                FROM subs
            )
            INSERT INTO applications (
                candidate_id, job_id, submission_id, status, submitted_at, criteria_set_id,
                ai_status, ai_total_score, ai_result, decided_by, decided_at,
                reject_reason_code, updated_at
            )
            SELECT
                candidate_id,
                job_id,
                submission_id,
                CASE
                    WHEN bucket = 0 THEN 'SCORING'::application_status
                    WHEN bucket IN (1, 2) THEN 'PENDING_HR_REVIEW'::application_status
                    WHEN bucket IN (3, 4, 5) THEN 'REJECTED'::application_status
                    WHEN bucket IN (6, 7) THEN 'INTERVIEW_INVITED'::application_status
                    WHEN bucket = 8 THEN 'INTERVIEW_CONFIRMED'::application_status
                    WHEN bucket IN (9, 10) THEN 'INTERVIEW_DECLINED'::application_status
                    WHEN bucket IN (11, 12, 13, 14) THEN 'INTERVIEW_PASSED'::application_status
                    ELSE 'INTERVIEW_FAILED'::application_status
                END,
                submitted_at,
                criteria_set_id,
                CASE
                    WHEN bucket = 0 THEN 'PENDING'::ai_score_status
                    WHEN bucket = 1 THEN 'NEEDS_REVIEW'::ai_score_status
                    WHEN bucket = 2 THEN 'FAILED'::ai_score_status
                    ELSE 'SCORED'::ai_score_status
                END,
                CASE
                    WHEN bucket IN (0, 1, 2) THEN NULL
                    ELSE round((10 + ((rn * 17) % 90))::numeric, 2)
                END,
                CASE
                    WHEN bucket IN (0, 1, 2) THEN NULL
                    ELSE jsonb_build_object(
                        'recommendation',
                        CASE
                            WHEN bucket IN (6, 7, 8, 11, 12, 13, 14) THEN 'INVITE_RECOMMENDED'
                            WHEN bucket IN (9, 10, 15, 16) THEN 'CONSIDER'
                            WHEN bucket IN (3, 4, 17, 18) THEN 'LOW_SCORE'
                            ELSE 'REVIEW_REQUIRED'
                        END,
                        'scored_at',
                        to_char((submitted_at + INTERVAL '2 hours') AT TIME ZONE 'UTC',
                                'YYYY-MM-DD"T"HH24:MI:SS"+00:00"')
                    )
                END,
                CASE WHEN bucket IN (3, 4, 5) THEN CAST(:hr_id AS uuid) ELSE NULL END,
                CASE WHEN bucket IN (3, 4, 5) THEN submitted_at + INTERVAL '6 hours' ELSE NULL END,
                CASE WHEN bucket IN (3, 4, 5) THEN 'NOT_FIT' ELSE NULL END,
                submitted_at
            FROM mapped
            """
        ),
        {
            "job_ids": job_ids,
            "v1_ids": v1_ids,
            "v2_ids": v2_ids,
            "hr_id": hr_id,
        },
    )

    # Insert primary interviews for buckets 5..19 (including bucket 5 = cancelled then rejected,
    # plus multi-interview histories of 2-3 interviews for buckets 6, 7, 11!).
    await session.execute(
        text(
            """
            WITH apps AS (
                SELECT
                    id AS application_id,
                    submitted_at,
                    row_number() OVER (ORDER BY id) AS rn
                FROM applications
            ),
            iv_apps AS (
                SELECT application_id, submitted_at, rn, (rn % 20) AS bucket
                FROM apps
                WHERE (rn % 20) >= 5
            )
            -- Round 1 cancelled interviews for multi-interview apps (buckets 6, 7, 11)
            INSERT INTO interviews (
                application_id, interviewer_id, start_at, end_at, status,
                auto_scheduled, created_by, created_at
            )
            SELECT
                application_id,
                :iv_id,
                TIMESTAMPTZ '2026-01-01 02:00:00+00' + (rn * INTERVAL '2 hours'),
                TIMESTAMPTZ '2026-01-01 03:00:00+00' + (rn * INTERVAL '2 hours'),
                'CANCELLED'::interview_status,
                false,
                :hr_id,
                submitted_at + INTERVAL '10 hours'
            FROM iv_apps
            WHERE bucket IN (6, 7, 11)
            """
        ),
        {"iv_id": interviewer_id, "hr_id": hr_id},
    )

    # Round 2 cancelled interviews for 3-interview history (bucket 6)
    await session.execute(
        text(
            """
            WITH apps AS (
                SELECT
                    id AS application_id,
                    submitted_at,
                    row_number() OVER (ORDER BY id) AS rn
                FROM applications
            )
            INSERT INTO interviews (
                application_id, interviewer_id, start_at, end_at, status,
                auto_scheduled, created_by, created_at
            )
            SELECT
                application_id,
                :iv_id,
                TIMESTAMPTZ '2028-01-01 02:00:00+00' + (rn * INTERVAL '2 hours'),
                TIMESTAMPTZ '2028-01-01 03:00:00+00' + (rn * INTERVAL '2 hours'),
                'CANCELLED'::interview_status,
                false,
                :hr_id,
                submitted_at + INTERVAL '18 hours'
            FROM apps
            WHERE (rn % 20) = 6
            """
        ),
        {"iv_id": interviewer_id, "hr_id": hr_id},
    )

    # Final / latest interview per invited application (buckets 5..19).
    await session.execute(
        text(
            """
            WITH apps AS (
                SELECT
                    id AS application_id,
                    submitted_at,
                    row_number() OVER (ORDER BY id) AS rn
                FROM applications
            ),
            iv_apps AS (
                SELECT application_id, submitted_at, rn, (rn % 20) AS bucket
                FROM apps
                WHERE (rn % 20) >= 5
            )
            INSERT INTO interviews (
                application_id, interviewer_id, start_at, end_at, status,
                auto_scheduled, decline_reason, created_by, created_at
            )
            SELECT
                application_id,
                :iv_id,
                TIMESTAMPTZ '2030-01-01 02:00:00+00' + (rn * INTERVAL '2 hours'),
                TIMESTAMPTZ '2030-01-01 03:00:00+00' + (rn * INTERVAL '2 hours'),
                CASE
                    WHEN bucket IN (5, 9, 10) THEN 'CANCELLED'::interview_status
                    WHEN bucket IN (6, 7) THEN 'SCHEDULED'::interview_status
                    WHEN bucket = 8 THEN 'CONFIRMED'::interview_status
                    ELSE 'COMPLETED'::interview_status
                END,
                false,
                CASE
                    WHEN bucket = 9 THEN 'Bận lịch đột xuất'
                    WHEN bucket = 10 THEN 'Không phản hồi trong thời hạn'
                    ELSE NULL
                END,
                :hr_id,
                submitted_at + INTERVAL '24 hours'
            FROM iv_apps
            """
        ),
        {"iv_id": interviewer_id, "hr_id": hr_id},
    )

    # Response links for declined / expired latest interviews (buckets 9, 10)
    await session.execute(
        text(
            """
            WITH latest_iv AS (
                SELECT DISTINCT ON (i.application_id)
                    i.id AS interview_id,
                    i.application_id,
                    i.created_at,
                    a.status,
                    i.decline_reason
                FROM interviews i
                JOIN applications a ON a.id = i.application_id
                WHERE a.status = 'INTERVIEW_DECLINED'
                ORDER BY i.application_id, i.id DESC
            )
            INSERT INTO response_links (
                token_hash, purpose, application_id, interview_id,
                created_at, expires_at, used_at, outcome
            )
            SELECT
                lpad(md5('perf-rl-' || interview_id), 64, '0'),
                'CONFIRM_INTERVIEW'::link_purpose,
                application_id,
                interview_id,
                created_at,
                created_at + INTERVAL '2 days',
                created_at + INTERVAL '1 hour',
                CASE
                    WHEN decline_reason = 'Không phản hồi trong thời hạn'
                        THEN 'EXPIRED'::link_outcome
                    ELSE 'DECLINED'::link_outcome
                END
            FROM latest_iv
            """
        )
    )

    # Interview results for COMPLETED interviews (PASS for INTERVIEW_PASSED, FAIL/NO_SHOW for
    # INTERVIEW_FAILED except leaving ~1/5 of INTERVIEW_FAILED without result as unknown).
    await session.execute(
        text(
            """
            WITH completed_iv AS (
                SELECT DISTINCT ON (i.application_id)
                    i.id AS interview_id,
                    i.application_id,
                    i.created_at,
                    a.status,
                    (i.application_id % 5) AS mod5
                FROM interviews i
                JOIN applications a ON a.id = i.application_id
                WHERE i.status = 'COMPLETED'
                ORDER BY i.application_id, i.id DESC
            )
            INSERT INTO interview_results (interview_id, result, no_show, entered_by, entered_at)
            SELECT
                interview_id,
                CASE
                    WHEN status = 'INTERVIEW_PASSED' THEN 'PASS'::pass_fail
                    WHEN mod5 IN (0, 1) THEN 'FAIL'::pass_fail
                    ELSE NULL
                END,
                CASE
                    WHEN status = 'INTERVIEW_PASSED' THEN false
                    WHEN mod5 IN (0, 1) THEN false
                    ELSE true
                END,
                :iv_id,
                created_at + INTERVAL '2 days'
            FROM completed_iv
            WHERE status = 'INTERVIEW_PASSED' OR mod5 <> 4
            """
        ),
        {"iv_id": interviewer_id},
    )

    await session.commit()

    counts = {
        "departments": int(await session.scalar(text("SELECT count(*) FROM departments")) or 0),
        "jobs": int(await session.scalar(text("SELECT count(*) FROM job_postings")) or 0),
        "criteria_sets": int(await session.scalar(text("SELECT count(*) FROM criteria_sets")) or 0),
        "applications": int(await session.scalar(text("SELECT count(*) FROM applications")) or 0),
        "interviews": int(await session.scalar(text("SELECT count(*) FROM interviews")) or 0),
        "interview_results": int(
            await session.scalar(text("SELECT count(*) FROM interview_results")) or 0
        ),
        "response_links": int(
            await session.scalar(text("SELECT count(*) FROM response_links")) or 0
        ),
    }
    return job_ids[0], cs_by_job[job_ids[0]][1], counts


async def test_reports_nfr02_performance_10k_366_days(
    app_client: AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    employee_account,
    active_account_factory,
    perf_cleanup,
) -> None:
    interviewer = await active_account_factory("perf-iv@sis.hust.edu.vn", ["INTERVIEWER"])

    t_seed_start = time.perf_counter()
    async with session_factory() as session:
        sample_job_id, sample_cs_id, counts = await _seed_10k_workload(
            session,
            hr_id=employee_account.id,
            interviewer_id=interviewer.id,
        )
        pg_version = await session.scalar(text("SELECT version()"))
    seed_secs = time.perf_counter() - t_seed_start

    assert counts["applications"] == APP_COUNT

    login_resp = await app_client.post(
        "/api/v1/auth/login",
        json={"email": EMPLOYEE_EMAIL, "password": EMPLOYEE_PASSWORD},
        headers={"Origin": TEST_ORIGIN},
    )
    assert login_resp.status_code == 200
    hr_hdrs = {
        "Authorization": f"Bearer {login_resp.json()['access_token']}",
        "Origin": TEST_ORIGIN,
    }

    cases: list[tuple[str, str, float]] = [
        (
            "1. AI screening (366d, unfiltered)",
            f"/api/v1/reports/ai-screening?from_date={FROM_DATE}&to_date={TO_DATE}",
            5.0,
        ),
        (
            "2. AI screening (366d, job_id)",
            f"/api/v1/reports/ai-screening?from_date={FROM_DATE}&to_date={TO_DATE}&job_id={sample_job_id}",
            5.0,
        ),
        (
            "3. AI screening (366d, job_id + criteria_set_id)",
            f"/api/v1/reports/ai-screening?from_date={FROM_DATE}&to_date={TO_DATE}"
            f"&job_id={sample_job_id}&criteria_set_id={sample_cs_id}",
            5.0,
        ),
        (
            "4. Funnel (366d, unfiltered)",
            f"/api/v1/reports/funnel?from_date={FROM_DATE}&to_date={TO_DATE}",
            5.0,
        ),
        (
            "5. Funnel (366d, job_id)",
            f"/api/v1/reports/funnel?from_date={FROM_DATE}&to_date={TO_DATE}&job_id={sample_job_id}",
            5.0,
        ),
        (
            "6. Export AI screening XLSX (366d)",
            f"/api/v1/reports/ai-screening/export?format=xlsx&from_date={FROM_DATE}&to_date={TO_DATE}",
            10.0,
        ),
        (
            "7. Export AI screening PDF (366d)",
            f"/api/v1/reports/ai-screening/export?format=pdf&from_date={FROM_DATE}&to_date={TO_DATE}",
            10.0,
        ),
        (
            "8. Export Funnel XLSX (366d)",
            f"/api/v1/reports/funnel/export?format=xlsx&from_date={FROM_DATE}&to_date={TO_DATE}",
            10.0,
        ),
        (
            "9. Export Funnel PDF (366d)",
            f"/api/v1/reports/funnel/export?format=pdf&from_date={FROM_DATE}&to_date={TO_DATE}",
            10.0,
        ),
    ]

    print("\n=== NFR02 Performance Environment ===")
    print(f"Python: {sys.version.split()[0]} | Platform: {platform.platform()}")
    print(f"CPU count: {os.cpu_count()} | Memory: {_machine_memory_gb()}")
    print(f"PostgreSQL: {pg_version}")
    print(f"Seeded workload ({seed_secs:.2f}s): {counts}")
    print(f"Timestamp (UTC): {datetime.now(UTC).isoformat()}")
    print("=== Measured Results (1 warm-up + 3 runs) ===")

    for label, url, limit_s in cases:
        # Warm-up
        warm = await app_client.get(url, headers=hr_hdrs)
        assert warm.status_code == 200, (
            f"Warm-up failed for {label}: {warm.status_code} {warm.text}"
        )

        durations: list[float] = []
        for _ in range(3):
            t0 = time.perf_counter()
            resp = await app_client.get(url, headers=hr_hdrs)
            _ = resp.content
            elapsed = time.perf_counter() - t0
            assert resp.status_code == 200, f"{label} failed: {resp.status_code}"
            durations.append(elapsed)

        max_d = max(durations)
        runs_str = ", ".join(f"{d:.3f}s" for d in durations)
        print(f"  {label}: [{runs_str}] | max={max_d:.3f}s (limit < {limit_s:.1f}s)")
        assert max_d < limit_s, f"{label} exceeded NFR02 limit: max={max_d:.3f}s >= {limit_s}s"
