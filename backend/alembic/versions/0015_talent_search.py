"""Talent-pool semantic search: CV embedding index and its AI usage operations."""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None

_OLD_OPERATIONS = (
    "'cv_parse','cv_score','job_draft','candidate_compare','interview_questions',"
    "'reschedule_extract','job_query_rewrite','job_match_explain','job_embedding',"
    "'query_embedding'"
)
_TALENT_OPERATIONS = "'cv_embedding','talent_query_rewrite','talent_match_explain'"


def _operations(values: str) -> None:
    op.execute("ALTER TABLE ai_usage_calls DROP CONSTRAINT ck_ai_usage_calls_ai_call_operation")
    op.execute(
        "ALTER TABLE ai_usage_calls ADD CONSTRAINT ck_ai_usage_calls_ai_call_operation "
        f"CHECK (operation IN ({values}))"
    )


def upgrade() -> None:
    _operations(_OLD_OPERATIONS + "," + _TALENT_OPERATIONS)
    op.execute(
        "CREATE INDEX cv_submissions_embedding_hnsw ON cv_submissions "
        "USING hnsw (embedding vector_cosine_ops) WHERE embedding IS NOT NULL"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS cv_submissions_embedding_hnsw")
    op.execute(f"DELETE FROM ai_usage_calls WHERE operation IN ({_TALENT_OPERATIONS})")
    _operations(_OLD_OPERATIONS)
