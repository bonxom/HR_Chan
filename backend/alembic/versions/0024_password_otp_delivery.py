"""Bind password OTP verification to delivery of its specific outbox message."""

from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "ALTER TABLE otp_codes ADD COLUMN delivery_id bigint "
        "REFERENCES email_outbox(id) ON DELETE SET NULL"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE otp_codes DROP COLUMN delivery_id")
