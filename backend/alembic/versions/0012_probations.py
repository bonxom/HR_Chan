"""Probation round C: account department and the probations table (db/schema_25.sql).

Account foreign keys are UUIDs to accounts.id (context 00 §4.11). Email templates are
added by the idempotent startup seed, like the other templates.
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE accounts ADD COLUMN department_id bigint REFERENCES departments(id)")
    op.execute("CREATE TYPE probation_status AS ENUM ('ONGOING','PASSED','FAILED')")
    op.execute("""
        CREATE TABLE probations (
            id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            application_id   bigint NOT NULL UNIQUE REFERENCES applications(id),
            trainee_id       uuid NOT NULL REFERENCES accounts(id),
            manager_id       uuid NOT NULL REFERENCES accounts(id),
            department_id    bigint NOT NULL REFERENCES departments(id),
            start_date       date NOT NULL,
            end_date         date NOT NULL,
            status           probation_status NOT NULL DEFAULT 'ONGOING',
            concluded_by     uuid REFERENCES accounts(id),
            concluded_at     timestamptz,
            conclusion_note  text,
            CONSTRAINT probations_dates CHECK (end_date >= start_date),
            CONSTRAINT probations_trainee_not_manager CHECK (trainee_id <> manager_id),
            CONSTRAINT probations_concluded_pair
                CHECK ((status = 'ONGOING') = (concluded_at IS NULL)),
            CONSTRAINT probations_concluded_by
                CHECK (status = 'ONGOING' OR concluded_by IS NOT NULL)
        )
    """)


def downgrade():
    op.execute("DROP TABLE probations")
    op.execute("DROP TYPE probation_status")
    op.execute("ALTER TABLE accounts DROP COLUMN department_id")
