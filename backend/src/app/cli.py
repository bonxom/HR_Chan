"""Operational commands: Admin bootstrap, development fixtures, auth cleanup and email.

Output is one JSON object per command. Email commands print only the outcome (status,
outbox ID, error code): never a message body, a code, a link or a credential.
"""

import argparse
import asyncio
import json
import secrets
import sys
from collections.abc import Sequence
from datetime import timedelta
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core import clock
from app.core.config import Settings, get_settings
from app.core.exceptions import AppError, Failure
from app.integrations.email.client import build_email_client
from app.integrations.email.service import build_email_service
from app.integrations.email.templates import password_link_url
from app.integrations.factories import build_cv_storage
from app.integrations.google_workspace.client import GoogleWorkspaceError
from app.integrations.google_workspace.oauth import authorize_interactively
from app.integrations.storage.client import StorageError
from app.integrations.storage.minio_storage import KEY_PATTERN
from app.modules.accounts import repository as account_repository
from app.modules.accounts import service as account_service
from app.modules.accounts.dev_fixtures import (
    DEV_ACCOUNTS as DEV_ACCOUNTS,
)
from app.modules.accounts.dev_fixtures import (
    DEV_PERSONAS,
    DEV_SEED_PASSWORD,
    dev_persona_email,
)
from app.modules.accounts.models import Account
from app.modules.accounts.rules import AccountStatus, company_alias
from app.modules.auth.passwords import hash_password_async
from app.modules.notifications.models import EmailStatus
from app.modules.notifications.rendering import InvalidRecipientError, TemplateRenderError
from app.modules.notifications.schemas import TemplateCode
from app.modules.notifications.seeds import seed_email_templates
from app.modules.notifications.service import NotificationService, TemplateNotFoundError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="app.cli")
    subcommands = parser.add_subparsers(dest="command", required=True)

    bootstrap = subcommands.add_parser(
        "bootstrap-admin", help="Create the first Admin account and send its invitation"
    )
    bootstrap.add_argument("--email", required=True)
    bootstrap.add_argument("--name", required=True)

    cleanup = subcommands.add_parser(
        "cleanup-auth", help="Remove expired rate-limiter, password-link, and token records"
    )
    cleanup.add_argument("--batch-size", type=int, default=500)

    subcommands.add_parser(
        "seed-dev-accounts",
        help="Create or refresh the development quick-login accounts (DEV_SEED_ENABLED)",
    )

    subcommands.add_parser(
        "seed-email-templates",
        help="Insert missing default email templates; edited templates are kept",
    )

    test_email = subcommands.add_parser(
        "send-test-email",
        help="Send one test email immediately through the outbox (sendNow)",
    )
    test_email.add_argument("--to", required=True)
    test_email.add_argument("--template", default=TemplateCode.OTP_APPLY.value)

    migrate_cvs = subcommands.add_parser(
        "migrate-local-cvs",
        help="Validate and copy existing encrypted HRCV1 files from a local folder into MinIO",
    )
    migrate_cvs.add_argument("--source", required=True)

    subcommands.add_parser(
        "google-authorize",
        help="Grant calendar access for the organizer account and print its refresh token",
    )
    return parser


# Giá trị minh họa rõ ràng cho thư thử; không gắn với hồ sơ hay tài khoản thật nào.
SAMPLE_VARS = {
    "full_name": "Người nhận thử nghiệm",
    "otp_code": "246810",
    "ttl_minutes": "5",
    "job_title": "Thư thử nghiệm HR Chan",
    "ttl_hours": "24",
    "application_id": "0",
    "failed_template": "TEST",
    "error_code": "demo",
}
SAMPLE_SECRETS = frozenset({"otp_code", "set_password_url"})


def auth_configuration_warnings(settings: Settings) -> list[str]:
    """Report missing credential settings so local setup failures are visible early."""
    warnings: list[str] = []
    checks = (
        (settings.require_jwt_secret, "JWT_SECRET"),
        (settings.require_limiter_secret, "LIMITER_SECRET"),
    )
    for accessor, name in checks:
        try:
            accessor()
        except AppError:
            warnings.append(f"{name} is missing or shorter than 32 characters in backend/.env")
    return warnings


def _with_auth_warnings(payload: dict, settings: Settings) -> dict:
    warnings = auth_configuration_warnings(settings)
    if not warnings:
        return payload
    return {
        **payload,
        "warnings": warnings,
        "next": "Add the missing secrets to backend/.env, restart the API, then sign in.",
    }


def _session_factory(settings: Settings) -> tuple[async_sessionmaker, object]:
    engine = create_async_engine(str(settings.database_url), pool_pre_ping=True)
    return async_sessionmaker(engine, expire_on_commit=False), engine


async def run_bootstrap(values: argparse.Namespace, settings: Settings) -> tuple[int, dict]:
    session_factory, engine = _session_factory(settings)
    client = build_email_client(settings)
    try:
        async with session_factory() as session:
            result = await account_service.bootstrap_admin(
                session,
                full_name=values.name,
                email=values.email,
                settings=settings,
                email_client=client,
            )
    finally:
        await engine.dispose()

    if isinstance(result, Failure):
        return 1, {"status": "refused", "code": result.code, "message": result.message}
    return 0, _with_auth_warnings(
        {
            "status": "created",
            "account_id": str(result.account.id),
            "email": result.account.email,
            "email_delivery": result.email_delivery,
        },
        settings,
    )


async def cleanup_auth(session_factory: async_sessionmaker, batch_size: int) -> dict[str, int]:
    """Delete only records that can no longer authorize or verify anything."""
    now = clock.utcnow()
    removed: dict[str, int] = {}
    statements = {
        "rate_limits": (
            "DELETE FROM auth_rate_limits WHERE key IN ("
            " SELECT key FROM auth_rate_limits WHERE expires_at < :now LIMIT :batch_size)",
            {"now": now, "batch_size": batch_size},
        ),
        "expired_links": (
            "DELETE FROM auth_password_links WHERE id IN ("
            " SELECT id FROM auth_password_links"
            " WHERE expires_at < :cutoff AND consumed_at IS NULL AND invalidated_at IS NULL"
            " LIMIT :batch_size)",
            {"cutoff": now - timedelta(days=1), "batch_size": batch_size},
        ),
        "retired_links": (
            "DELETE FROM auth_password_links WHERE id IN ("
            " SELECT id FROM auth_password_links WHERE expires_at < :cutoff"
            " AND (consumed_at IS NOT NULL OR invalidated_at IS NOT NULL) LIMIT :batch_size)",
            {"cutoff": now - timedelta(days=1), "batch_size": batch_size},
        ),
        "refresh_tokens": (
            "DELETE FROM auth_refresh_tokens WHERE id IN ("
            " SELECT tok.id FROM auth_refresh_tokens AS tok"
            " JOIN auth_sessions AS ses ON ses.id = tok.session_id"
            " WHERE tok.expires_at < :now AND ses.absolute_expires_at < :now LIMIT :batch_size)",
            {"now": now, "batch_size": batch_size},
        ),
    }
    async with session_factory() as session:
        for name, (statement, parameters) in statements.items():
            result = await session.execute(text(statement), parameters)
            removed[name] = result.rowcount or 0
        await session.commit()
    return removed


async def seed_dev_accounts(
    session_factory: async_sessionmaker, settings: Settings
) -> tuple[int, dict]:
    """Create or refresh the `dev.*` fixtures used by the development login buttons."""
    if not settings.dev_seed_enabled:
        return 1, {
            "status": "refused",
            "code": "dev_seed_disabled",
            "message": "Set DEV_SEED_ENABLED=true to seed development accounts",
        }

    alias_mode = settings.email_provisioning_mode == "gmail-alias"
    accounts = tuple(
        (
            dev_persona_email(persona, settings),
            persona.full_name,
            persona.account_type,
            persona.roles,
        )
        for persona in DEV_PERSONAS
    )
    if alias_mode:
        accounts = tuple(
            (
                company_alias(settings, "nv001" if persona.id == "trainee" else persona.id),
                persona.full_name,
                persona.account_type,
                persona.roles,
            )
            for persona in DEV_PERSONAS
            if persona.id != "admin"
        )
    password_hash = None if alias_mode else await hash_password_async(DEV_SEED_PASSWORD)
    async with session_factory() as session:
        await account_repository.acquire_administration_lock(session)
        if alias_mode and not await account_repository.admin_exists(session):
            return 1, {
                "status": "refused",
                "code": "bootstrap_required",
                "message": "Use bootstrap-admin to create the first Admin and send its invitation",
            }
        new_department_emails = []
        for email, full_name, account_type, roles in accounts:
            account = await account_repository.get_by_email(session, email, for_update=True)
            if account is None:
                account = Account(
                    full_name=full_name,
                    email=email,
                    account_type=account_type,
                    roles=list(roles),
                    status=AccountStatus.ACTIVE,
                    password_hash=password_hash
                    or await hash_password_async(secrets.token_urlsafe(32)),
                )
                if roles in (("DEPT_MANAGER",), ("PROBATION",)):
                    new_department_emails.append(email)
                await account_repository.add_account(session, account)
                continue
            if alias_mode:
                continue
            account.full_name = full_name
            account.account_type = account_type
            account.roles = list(roles)
            account.status = AccountStatus.ACTIVE
            account.password_hash = password_hash
        await session.execute(
            text(
                "INSERT INTO departments(name,is_active) VALUES ('Demo Recruitment',true)"
                " ON CONFLICT (name) DO NOTHING"
            )
        )
        # Trưởng bộ phận và nhân viên thử việc demo thuộc phòng demo để chọn được khi gửi
        # lời mời thử việc cho tin của phòng này.
        await session.execute(
            text(
                "UPDATE accounts SET department_id ="
                " (SELECT id FROM departments WHERE name = 'Demo Recruitment')"
                " WHERE email = ANY(CAST(:emails AS text[]))"
                " AND department_id IS NULL"
            ),
            {
                "emails": new_department_emails
                if alias_mode
                else [
                    email
                    for email, _, _, roles in accounts
                    if roles in (("DEPT_MANAGER",), ("PROBATION",))
                ]
            },
        )
        await session.execute(
            text(
                "INSERT INTO holidays(holiday_date,name)"
                " VALUES ('2027-01-01','New Year sample holiday')"
                " ON CONFLICT (holiday_date) DO NOTHING"
            )
        )
        await session.commit()

    return 0, _with_auth_warnings(
        {
            "status": "seeded",
            "accounts": [
                {"email": email, "account_type": account_type.value, "roles": list(roles)}
                for email, _name, account_type, roles in accounts
            ],
        },
        settings,
    )


async def run_cleanup(values: argparse.Namespace, settings: Settings) -> tuple[int, dict]:
    session_factory, engine = _session_factory(settings)
    try:
        removed = await cleanup_auth(session_factory, values.batch_size)
    finally:
        await engine.dispose()
    return 0, {"status": "cleaned", "removed": removed}


async def run_dev_seed(settings: Settings) -> tuple[int, dict]:
    session_factory, engine = _session_factory(settings)
    try:
        return await seed_dev_accounts(session_factory, settings)
    finally:
        await engine.dispose()


async def run_seed_templates(settings: Settings) -> tuple[int, dict]:
    session_factory, engine = _session_factory(settings)
    try:
        async with session_factory() as session:
            inserted = await seed_email_templates(session)
            await session.commit()
    finally:
        await engine.dispose()
    return 0, {"status": "seeded", "inserted": inserted}


async def run_send_test_email(values: argparse.Namespace, settings: Settings) -> tuple[int, dict]:
    """Send one sample mail via sendNow; print only the outcome, never content or secrets."""
    session_factory, engine = _session_factory(settings)
    try:
        email_service = build_email_service(settings)
        try:
            result = await NotificationService(settings).sendNow(
                session_factory,
                email_service,
                template_code=values.template,
                to=values.to,
                vars={
                    **SAMPLE_VARS,
                    "set_password_url": password_link_url(settings.frontend_url, "demo-test-only"),
                },
                secret_vars=SAMPLE_SECRETS,
            )
        except InvalidRecipientError:
            return 1, {"status": "failed", "error_code": "invalid_recipient"}
        except TemplateNotFoundError:
            return 1, {"status": "failed", "error_code": "template_not_found"}
        except TemplateRenderError:
            return 1, {"status": "failed", "error_code": "template_render_error"}
        except AppError as exc:
            return 1, {"status": "failed", "error_code": exc.code}
    finally:
        await engine.dispose()
    if result.status != EmailStatus.SENT:
        return 1, {"status": "failed", "error_code": result.error_code or "send_failed"}
    return 0, {
        "status": "sent",
        "outbox_id": result.outbox_id,
        "simulated": bool(getattr(email_service, "simulated", False)),
    }


async def run_migrate_local_cvs(values: argparse.Namespace, settings: Settings) -> tuple[int, dict]:
    """Validate HRCV1 files in --source and upload missing blobs to MinIO."""
    source = Path(values.source)
    if source.is_symlink() or not source.is_dir():
        return 1, {"status": "failed", "error_code": "source_not_found"}

    storage = build_cv_storage(settings)
    if storage is None:
        return 1, {"status": "failed", "error_code": "storage_not_configured"}

    migrated = 0
    skipped = 0
    failed = 0
    for entry in sorted(source.iterdir(), key=lambda p: p.name):
        if entry.is_symlink() or not entry.is_file():
            continue
        if not KEY_PATTERN.fullmatch(entry.name):
            continue
        key = entry.name
        try:
            if await storage.exists(key):
                skipped += 1
                continue
            blob = entry.read_bytes()
            await storage.put_raw(key, blob)
            migrated += 1
        except (OSError, StorageError):
            failed += 1

    if failed > 0:
        return 1, {
            "status": "completed_with_errors",
            "migrated": migrated,
            "skipped": skipped,
            "failed": failed,
        }
    return 0, {"status": "ok", "migrated": migrated, "skipped": skipped, "failed": 0}


async def run_google_authorize(settings: Settings) -> tuple[int, dict]:
    """One-time consent; the printed refresh token goes into GOOGLE_OAUTH_REFRESH_TOKEN."""
    if settings.google_oauth_client_id is None or settings.google_oauth_client_secret is None:
        return 1, {"status": "failed", "error_code": "oauth_client_not_configured"}
    try:
        token = await authorize_interactively(
            settings.google_oauth_client_id,
            settings.google_oauth_client_secret.get_secret_value(),
        )
    except GoogleWorkspaceError as exc:
        return 1, {"status": "failed", "error_code": str(exc)}
    return 0, {"status": "ok", "refresh_token": token}


async def dispatch(values: argparse.Namespace, settings: Settings) -> tuple[int, dict]:
    if values.command == "bootstrap-admin":
        return await run_bootstrap(values, settings)
    if values.command == "seed-dev-accounts":
        return await run_dev_seed(settings)
    if values.command == "seed-email-templates":
        return await run_seed_templates(settings)
    if values.command == "send-test-email":
        return await run_send_test_email(values, settings)
    if values.command == "migrate-local-cvs":
        return await run_migrate_local_cvs(values, settings)
    if values.command == "google-authorize":
        return await run_google_authorize(settings)
    return await run_cleanup(values, settings)


def main(argv: Sequence[str] | None = None, settings: Settings | None = None) -> int:
    values = build_parser().parse_args(argv)
    code, payload = asyncio.run(dispatch(values, settings or get_settings()))
    print(json.dumps(payload))
    return code


if __name__ == "__main__":
    sys.exit(main())
