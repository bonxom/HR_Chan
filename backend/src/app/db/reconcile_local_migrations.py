"""One-time reconciliation of the unpublished local 0021-0023 migration chain.

Use only with a verified backup of that local database. Published main migration
IDs remain unchanged. No business rows are rewritten or removed.
"""

import argparse
import asyncio
import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import URL, inspect, text
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.config import BACKEND_DIR, Settings


def _upgrade(connection, filename):
    path = BACKEND_DIR / "alembic" / "versions" / filename
    spec = importlib.util.spec_from_file_location("reconcile_step", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with Operations.context(MigrationContext.configure(connection)):
        module.upgrade()


def _snapshot(connection, columns=None):
    inspector = inspect(connection)
    if columns is None:
        columns = {
            table: [c["name"] for c in inspector.get_columns(table, schema="public")]
            for table in inspector.get_table_names(schema="public")
            if table != "alembic_version"
        }
    quote = connection.dialect.identifier_preparer.quote
    hashes = {}
    for table, names in columns.items():
        selected = ",".join(quote(name) for name in names)
        hashes[table] = connection.execute(
            text(
                "SELECT count(*), md5(coalesce(string_agg(row_to_json(t)::text, '' "
                "ORDER BY row_to_json(t)::text), '')) FROM "
                f"(SELECT {selected} FROM public.{quote(table)}) t"
            )
        ).one()
    return columns, hashes


async def reconcile(url, expected_database, *, apply=False):
    engine = create_async_engine(url if isinstance(url, URL) else str(url))
    try:
        async with engine.begin() as conn:
            database = await conn.scalar(text("SELECT current_database()"))
            if database != expected_database:
                raise ValueError("Database identity mismatch")
            version = await conn.scalar(text("SELECT version_num FROM alembic_version"))
            columns, before = await conn.run_sync(_snapshot)
            local_chain = (
                version == "0023"
                and "calendar_operations" in columns
                and "calendar_provider" in columns.get("interviews", [])
                and "calendar_id" in columns.get("interviews", [])
                and "delivery_id" in columns.get("otp_codes", [])
                and "orphaned_calendar_events" not in columns
                and "calendar_event_id" not in columns.get("probation_tasks", [])
                and await conn.scalar(text("SELECT to_regclass('public.trainee_alias_number')"))
            )
            if not local_chain:
                raise ValueError("Not the expected unpublished local migration chain")
            sequence_before = (
                await conn.execute(text("SELECT last_value,is_called FROM trainee_alias_number"))
            ).one()
            if not apply:
                return "verified local chain; no changes made"
            await conn.run_sync(_upgrade, "0021_orphaned_calendar_events.py")
            await conn.run_sync(_upgrade, "0022_probation_task_calendar.py")
            # The local fixture schema retained the pre-0014 source constraint.
            # Restore the already-published 0014 contract without changing rows.
            await conn.execute(
                text("ALTER TABLE ai_usage_calls DROP CONSTRAINT ck_ai_usage_calls_ai_call_source")
            )
            await conn.execute(
                text(
                    "ALTER TABLE ai_usage_calls ADD CONSTRAINT ck_ai_usage_calls_ai_call_source "
                    "CHECK (execution_source IN ('API','WORKER','PUBLIC'))"
                )
            )
            _, after = await conn.run_sync(_snapshot, columns)
            sequence_after = (
                await conn.execute(text("SELECT last_value,is_called FROM trainee_alias_number"))
            ).one()
            if before != after or sequence_before != sequence_after:
                raise ValueError("Existing data changed; rolling back")
            await conn.execute(text("UPDATE alembic_version SET version_num='0025'"))
            return "reconciled to 0025; all existing table contents and alias sequence preserved"
    finally:
        await engine.dispose()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-database", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup-file", type=Path)
    args = parser.parse_args()
    if args.apply and (
        not args.backup_file
        or not args.backup_file.is_file()
        or args.backup_file.stat().st_size == 0
    ):
        parser.error("--apply requires an existing, verified --backup-file")
    try:
        result = asyncio.run(
            reconcile(Settings().database_url, args.expected_database, apply=args.apply)
        )
    except Exception as exc:
        # Never expose connection strings or SQL parameters from an exception.
        raise SystemExit(f"Reconciliation refused/failed: {type(exc).__name__}") from None
    print(result)


if __name__ == "__main__":
    main()
