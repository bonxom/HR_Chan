"""Allocate distinct trainee alias suffixes without modifying existing data."""

from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE SEQUENCE trainee_alias_number AS bigint")


def downgrade():
    op.execute("DROP SEQUENCE trainee_alias_number")
