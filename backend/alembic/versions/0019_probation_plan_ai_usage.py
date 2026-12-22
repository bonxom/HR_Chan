"""Probation plan agent: AI usage operation for drafting onboarding plans."""

from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None

_OLD_OPERATIONS = (
    "'cv_parse','cv_score','job_draft','candidate_compare','interview_questions',"
    "'reschedule_extract','job_query_rewrite','job_match_explain','job_embedding',"
    "'query_embedding','cv_embedding','talent_query_rewrite','talent_match_explain'"
)
_PLAN_OPERATIONS = "'probation_plan'"


def _operations(values: str) -> None:
    op.execute("ALTER TABLE ai_usage_calls DROP CONSTRAINT ck_ai_usage_calls_ai_call_operation")
    op.execute(
        "ALTER TABLE ai_usage_calls ADD CONSTRAINT ck_ai_usage_calls_ai_call_operation "
        f"CHECK (operation IN ({values}))"
    )


def upgrade() -> None:
    _operations(_OLD_OPERATIONS + "," + _PLAN_OPERATIONS)


def downgrade() -> None:
    op.execute(f"DELETE FROM ai_usage_calls WHERE operation IN ({_PLAN_OPERATIONS})")
    _operations(_OLD_OPERATIONS)
