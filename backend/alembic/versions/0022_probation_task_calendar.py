"""Probation task events on Google Calendar: event id and the task version it reflects.

A live task needs a sync while ``calendar_synced_version`` differs from ``version``; a
deleted task needs its event removed while ``calendar_event_id`` is still set. Existing
tasks start unsynced and get events from the worker.
"""

from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE probation_tasks ADD COLUMN calendar_event_id text")
    op.execute("ALTER TABLE probation_tasks ADD COLUMN calendar_synced_version integer")
    op.execute(
        "CREATE INDEX ix_probation_tasks_calendar_pending ON probation_tasks (id)"
        " WHERE deleted_at IS NULL AND calendar_synced_version IS DISTINCT FROM version"
    )
    op.execute(
        "CREATE INDEX ix_probation_tasks_calendar_deleted ON probation_tasks (id)"
        " WHERE deleted_at IS NOT NULL AND calendar_event_id IS NOT NULL"
    )


def downgrade():
    op.execute("DROP INDEX ix_probation_tasks_calendar_deleted")
    op.execute("DROP INDEX ix_probation_tasks_calendar_pending")
    op.execute("ALTER TABLE probation_tasks DROP COLUMN calendar_synced_version")
    op.execute("ALTER TABLE probation_tasks DROP COLUMN calendar_event_id")
