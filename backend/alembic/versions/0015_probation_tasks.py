"""Probation round D1: probation tasks and task submissions (db/schema_25.sql, 14/12).

Account foreign keys are UUIDs to accounts.id (context 00 §4.11). Email templates are
added by the idempotent startup seed, like the other templates.
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        "ALTER TABLE probations ADD CONSTRAINT probations_conclusion_note_check"
        " CHECK (conclusion_note IS NULL OR char_length(conclusion_note) <= 2000)"
    )
    op.execute("""
        CREATE TABLE probation_tasks (
            id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            probation_id  bigint NOT NULL REFERENCES probations(id),
            title         varchar(200) NOT NULL,
            description   text CHECK (description IS NULL OR char_length(description) <= 5000),
            attachments   jsonb NOT NULL DEFAULT '[]' CHECK (
                            jsonb_typeof(attachments) = 'array'
                            AND jsonb_array_length(attachments) <= 5),
            due_at        timestamptz NOT NULL,
            created_by    uuid NOT NULL REFERENCES accounts(id),
            created_at    timestamptz NOT NULL DEFAULT now(),
            deleted_at    timestamptz,
            delete_reason varchar(500),
            version       integer NOT NULL DEFAULT 1 CHECK (version >= 1),
            CONSTRAINT probation_tasks_delete_pair
                CHECK ((deleted_at IS NULL) = (delete_reason IS NULL))
        )
    """)
    op.execute(
        "CREATE INDEX probation_tasks_probation_idx ON probation_tasks (probation_id)"
        " WHERE deleted_at IS NULL"
    )
    op.execute("""
        CREATE TABLE task_submissions (
            id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            task_id         bigint NOT NULL UNIQUE REFERENCES probation_tasks(id),
            content_link    varchar(500),
            storage_key     varchar(100) UNIQUE,
            file_name       varchar(255),
            size_bytes      integer CHECK (size_bytes IS NULL OR size_bytes BETWEEN 1 AND 10485760),
            mime_type       varchar(100),
            submitted_at    timestamptz NOT NULL DEFAULT now(),
            result          pass_fail,
            review_comment  text CHECK (
                              review_comment IS NULL OR char_length(review_comment) <= 2000),
            reviewed_by     uuid REFERENCES accounts(id),
            reviewed_at     timestamptz,
            note            varchar(1000),
            revision        smallint NOT NULL DEFAULT 1 CHECK (revision >= 1),
            CONSTRAINT task_submissions_has_content
                CHECK (content_link IS NOT NULL OR storage_key IS NOT NULL),
            CONSTRAINT task_submissions_file_meta CHECK (
                (storage_key IS NULL) = (file_name IS NULL)
                AND (storage_key IS NULL) = (size_bytes IS NULL)
                AND (storage_key IS NULL) = (mime_type IS NULL)),
            CONSTRAINT task_submissions_review_triple CHECK (
                (result IS NULL) = (reviewed_at IS NULL)
                AND (result IS NULL) = (reviewed_by IS NULL))
        )
    """)
    op.execute("""
        CREATE FUNCTION trg_submission_locked() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
          IF OLD.result IS NOT NULL THEN
            RAISE EXCEPTION 'Bài nộp đã được đánh giá, không sửa được';
          END IF;
          IF NEW.result IS NULL AND (NEW.content_link IS DISTINCT FROM OLD.content_link
               OR NEW.storage_key IS DISTINCT FROM OLD.storage_key
               OR NEW.file_name IS DISTINCT FROM OLD.file_name
               OR NEW.note IS DISTINCT FROM OLD.note)
             AND NEW.revision <= OLD.revision THEN
            RAISE EXCEPTION 'Cập nhật bài nộp phải tăng revision';
          END IF;
          RETURN NEW;
        END $$
    """)
    op.execute(
        "CREATE TRIGGER task_submissions_locked BEFORE UPDATE ON task_submissions"
        " FOR EACH ROW EXECUTE FUNCTION trg_submission_locked()"
    )


def downgrade():
    op.execute("DROP TABLE task_submissions")
    op.execute("DROP FUNCTION trg_submission_locked()")
    op.execute("DROP TABLE probation_tasks")
    op.execute("ALTER TABLE probations DROP CONSTRAINT probations_conclusion_note_check")
