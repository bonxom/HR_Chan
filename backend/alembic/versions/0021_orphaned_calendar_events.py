"""Durable retry queue for orphaned Google Calendar events whose cancellation failed."""

from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE orphaned_calendar_events (
            id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            google_event_id text NOT NULL UNIQUE,
            attempts        integer NOT NULL DEFAULT 0,
            last_error      text,
            created_at      timestamptz NOT NULL DEFAULT now(),
            next_retry_at   timestamptz NOT NULL DEFAULT now(),
            resolved_at     timestamptz
        )
    """)
    op.execute(
        "CREATE INDEX ix_orphaned_calendar_events_pending"
        " ON orphaned_calendar_events (next_retry_at, id) WHERE resolved_at IS NULL"
    )


def downgrade():
    op.execute("DROP INDEX ix_orphaned_calendar_events_pending")
    op.execute("DROP TABLE orphaned_calendar_events")
