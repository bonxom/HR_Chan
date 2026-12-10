"""Read-performance indexes for HR recruitment reports; additive migration."""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        """
        CREATE INDEX ix_applications_submitted_job
        ON applications (submitted_at, job_id)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_interviews_application_id_id
        ON interviews (application_id, id)
        """
    )
    op.execute(
        """
        CREATE INDEX ix_response_links_interview_outcome
        ON response_links (interview_id, id)
        WHERE purpose = 'CONFIRM_INTERVIEW' AND outcome IS NOT NULL
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX ix_response_links_interview_outcome")
    op.execute("DROP INDEX ix_interviews_application_id_id")
    op.execute("DROP INDEX ix_applications_submitted_job")
