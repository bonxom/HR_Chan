"""Interview prep: AI question set and private notes per interview."""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE interview_preps (
            interview_id bigint PRIMARY KEY REFERENCES interviews(id) ON DELETE CASCADE,
            questions jsonb CHECK (questions IS NULL OR jsonb_typeof(questions) = 'object'),
            notes text CHECK (notes IS NULL OR char_length(notes) <= 5000),
            model varchar(100),
            generated_at timestamptz,
            generated_by uuid REFERENCES accounts(id),
            updated_at timestamptz NOT NULL DEFAULT now(),
            version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
            CONSTRAINT interview_preps_generated_pair CHECK (
                (questions IS NULL) = (generated_at IS NULL)
            )
        )
    """)


def downgrade():
    op.execute("DROP TABLE interview_preps")
