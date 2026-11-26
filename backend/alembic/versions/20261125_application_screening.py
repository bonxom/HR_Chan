"""Add criterion thresholds and durable application screening state."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "application_screening"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("criteria", sa.Column("threshold", sa.Numeric(5, 2), nullable=True))
    op.create_check_constraint(
        "criteria_threshold_check", "criteria", "threshold IS NULL OR threshold BETWEEN 0 AND 100"
    )
    op.add_column("applications", sa.Column("ai_result", postgresql.JSONB(), nullable=True))
    op.add_column(
        "applications",
        sa.Column("ai_attempt_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "applications", sa.Column("ai_next_attempt_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "applications", sa.Column("ai_claim_token", postgresql.UUID(as_uuid=True), nullable=True)
    )
    op.add_column(
        "applications", sa.Column("ai_claim_expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        "applications_ai_attempt_count_check", "applications", "ai_attempt_count BETWEEN 0 AND 3"
    )
    op.create_check_constraint(
        "applications_ai_claim_pair_check",
        "applications",
        "(ai_claim_token IS NULL) = (ai_claim_expires_at IS NULL)",
    )
    op.create_check_constraint(
        "applications_ai_result_object_check",
        "applications",
        "ai_result IS NULL OR jsonb_typeof(ai_result) = 'object'",
    )
    op.create_index(
        "applications_screening_due_idx",
        "applications",
        ["ai_next_attempt_at", "submitted_at", "id"],
        postgresql_where=sa.text("status = 'SCORING' AND ai_status = 'PENDING'"),
    )


def downgrade() -> None:
    op.drop_index("applications_screening_due_idx", table_name="applications")
    for name in (
        "applications_ai_result_object_check",
        "applications_ai_claim_pair_check",
        "applications_ai_attempt_count_check",
    ):
        op.drop_constraint(name, "applications", type_="check")
    for name in (
        "ai_claim_expires_at",
        "ai_claim_token",
        "ai_next_attempt_at",
        "ai_attempt_count",
        "ai_result",
    ):
        op.drop_column("applications", name)
    op.drop_constraint("criteria_threshold_check", "criteria", type_="check")
    op.drop_column("criteria", "threshold")
