"""Probation plan agent: a start day on every probation task, for the trainee calendar.

Existing tasks start on the day they were created (UTC+7), or on their due day when that
is earlier. The start-before-due rule is enforced by the service.
"""

from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

_COMPANY_DAY = "((({value}) AT TIME ZONE 'UTC') + interval '7 hours')::date"


def upgrade() -> None:
    op.execute(
        "ALTER TABLE probation_tasks ADD COLUMN starts_on date NOT NULL"
        f" DEFAULT {_COMPANY_DAY.format(value='now()')}"
    )
    op.execute(
        "UPDATE probation_tasks SET starts_on = LEAST("
        f"{_COMPANY_DAY.format(value='created_at')}, {_COMPANY_DAY.format(value='due_at')})"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE probation_tasks DROP COLUMN starts_on")
