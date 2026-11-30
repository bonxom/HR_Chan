"""Interview results (db/schema_25.sql) and the no-link thank-you template."""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE TYPE pass_fail AS ENUM ('PASS','FAIL')")
    op.execute("""
        CREATE TABLE interview_results (
            interview_id bigint PRIMARY KEY REFERENCES interviews(id),
            result pass_fail,
            no_show boolean NOT NULL DEFAULT false,
            evaluation jsonb,
            comment text CHECK (comment IS NULL OR char_length(comment) <= 2000),
            entered_by uuid NOT NULL REFERENCES accounts(id),
            entered_at timestamptz NOT NULL DEFAULT now(),
            CONSTRAINT interview_results_noshow_xor CHECK (no_show = (result IS NULL))
        )
    """)


def downgrade():
    op.execute("DROP TABLE interview_results")
    op.execute("DROP TYPE pass_fail")
