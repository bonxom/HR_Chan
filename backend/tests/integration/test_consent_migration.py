from uuid import uuid4

import pytest
from apply_support import insert_account, insert_candidate, insert_draft_job
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool
from test_scoring_migration import upgrade


async def test_consent_upgrade_preserves_rows_and_guards_active_grants(db_engine):
    async with create_async_engine(db_engine.url, poolclass=NullPool).connect() as connection:
        schema = "consent_migration_" + uuid4().hex
        await connection.execute(text(f"CREATE SCHEMA {schema}"))
        await connection.execute(text(f"SET LOCAL search_path={schema},public"))
        await connection.run_sync(upgrade, "base", "0007")
        account = await insert_account(connection)
        job = await insert_draft_job(connection, created_by=account)
        candidate = await insert_candidate(connection)
        await connection.run_sync(upgrade, "0007", "0008")
        assert await connection.scalar(text("SELECT id FROM job_postings")) == job
        query = text(
            "INSERT INTO talent_pool_consents(candidate_id,source,policy_ver,expires_at)"
            " VALUES(:candidate,'THANK_YOU_LINK','talent-pool-v1',now()+interval '1 year')"
        )
        await connection.execute(query, {"candidate": candidate})
        with pytest.raises(IntegrityError):
            async with connection.begin_nested():
                await connection.execute(query, {"candidate": candidate})
        assert (
            await connection.scalar(
                text("SELECT value FROM system_settings WHERE key='talent_pool_months'")
            )
            == 12
        )


async def test_submission_consent_migration_adds_enum_and_updates_reject_template(db_engine):
    from app.modules.candidates.consent_models import ConsentSource

    assert ConsentSource.SUBMISSION_FORM.value == "SUBMISSION_FORM"
    engine = create_async_engine(db_engine.url, poolclass=NullPool)
    schema = "consent_sub_mig_" + uuid4().hex
    try:
        async with engine.begin() as connection:
            await connection.execute(text(f"CREATE SCHEMA {schema}"))
            await connection.execute(text(f"SET LOCAL search_path={schema},public"))
            await connection.run_sync(upgrade, "base", "application_screening")
            await connection.execute(
                text(
                    "INSERT INTO email_templates(code, subject, body, required_vars)"
                    " VALUES ("
                    "'REJECT_THANK_YOU',"
                    "'Cảm ơn bạn đã ứng tuyển – {job_title}',"
                    "'Xin chào {full_name}, {job_title}. {consent_url} {response_deadline}',"
                    "ARRAY['full_name','job_title','consent_url','response_deadline']"
                    ")"
                )
            )
            await connection.run_sync(upgrade, "application_screening", "talent_pool_submission")

        async with engine.begin() as connection:
            await connection.execute(text(f"SET LOCAL search_path={schema},public"))
            candidate = await insert_candidate(connection)
            await connection.execute(
                text(
                    "INSERT INTO talent_pool_consents(candidate_id,source,policy_ver,expires_at)"
                    " VALUES(:candidate,'SUBMISSION_FORM','talent-pool-v1',now()+interval '1 year')"
                ),
                {"candidate": candidate},
            )
            row = (
                await connection.execute(
                    text(
                        "SELECT body, required_vars FROM email_templates"
                        " WHERE code='REJECT_THANK_YOU'"
                    )
                )
            ).one()
            assert set(row.required_vars) == {"full_name", "job_title"}
            assert "{consent_url}" not in row.body
            assert "{response_deadline}" not in row.body

        # Custom admin template without consent_url must remain untouched.
        schema_custom = "consent_sub_custom_" + uuid4().hex
        try:
            async with engine.begin() as connection:
                await connection.execute(text(f"CREATE SCHEMA {schema_custom}"))
                await connection.execute(text(f"SET LOCAL search_path={schema_custom},public"))
                await connection.run_sync(upgrade, "base", "application_screening")
                await connection.execute(
                    text(
                        "INSERT INTO email_templates(code, subject, body, required_vars)"
                        " VALUES ('REJECT_THANK_YOU', 'Custom', 'Hi {full_name} {job_title}',"
                        " ARRAY['full_name','job_title'])"
                    )
                )
                await connection.run_sync(
                    upgrade, "application_screening", "talent_pool_submission"
                )
                body = await connection.scalar(
                    text("SELECT body FROM email_templates WHERE code='REJECT_THANK_YOU'")
                )
                assert body == "Hi {full_name} {job_title}"
        finally:
            async with engine.begin() as connection:
                await connection.execute(text(f"DROP SCHEMA IF EXISTS {schema_custom} CASCADE"))
    finally:
        async with engine.begin() as connection:
            await connection.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        await engine.dispose()
