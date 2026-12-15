"""Allow anonymous candidate-portal AI calls and job-matching operations in metering."""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

_OLD_OPERATIONS = (
    "'cv_parse','cv_score','job_draft','candidate_compare','interview_questions',"
    "'reschedule_extract'"
)
_NEW_OPERATIONS = (
    _OLD_OPERATIONS + ",'job_query_rewrite','job_match_explain','job_embedding','query_embedding'"
)


def _replace(operations: str, sources: str) -> None:
    op.execute("ALTER TABLE ai_usage_calls DROP CONSTRAINT ck_ai_usage_calls_ai_call_operation")
    op.execute("ALTER TABLE ai_usage_calls DROP CONSTRAINT ck_ai_usage_calls_ai_call_source")
    op.execute(
        "ALTER TABLE ai_usage_calls ADD CONSTRAINT ck_ai_usage_calls_ai_call_operation "
        f"CHECK (operation IN ({operations}))"
    )
    op.execute(
        "ALTER TABLE ai_usage_calls ADD CONSTRAINT ck_ai_usage_calls_ai_call_source "
        f"CHECK (execution_source IN ({sources}))"
    )


def upgrade() -> None:
    _replace(_NEW_OPERATIONS, "'API','WORKER','PUBLIC'")


def downgrade() -> None:
    op.execute(
        "DELETE FROM ai_usage_calls WHERE execution_source = 'PUBLIC' OR operation IN "
        "('job_query_rewrite','job_match_explain','job_embedding','query_embedding')"
    )
    _replace(_OLD_OPERATIONS, "'API','WORKER'")
