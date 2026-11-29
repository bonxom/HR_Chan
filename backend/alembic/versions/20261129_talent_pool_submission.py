"""Add SUBMISSION_FORM consent source and simplify default REJECT_THANK_YOU template.

Note: PostgreSQL does not support dropping an individual enum value in place, so
``downgrade()`` restores the previous default REJECT_THANK_YOU template while leaving
the ``SUBMISSION_FORM`` label on ``consent_source``.
"""

from alembic import op

revision = "talent_pool_submission"
down_revision = "application_screening"
branch_labels = None
depends_on = None

NEW_REJECT_BODY = (
    "Xin chào {full_name},\n"
    "Cảm ơn bạn đã quan tâm và ứng tuyển vào vị trí {job_title}.\n"
    "Rất tiếc hồ sơ của bạn chưa phù hợp ở đợt tuyển dụng lần này. "
    "Chúng tôi mong được đồng hành cùng bạn ở những cơ hội phù hợp trong tương lai."
)

OLD_REJECT_BODY = (
    "Xin chào {full_name},\n"
    "Cảm ơn bạn đã quan tâm đến vị trí {job_title}.\n"
    "Chúng tôi mong được gặp bạn trong đợt tuyển dụng phù hợp tiếp theo.\n"
    "Đồng ý lưu hồ sơ tại {consent_url} trước {response_deadline} (giờ Việt Nam)."
)


def upgrade() -> None:
    op.execute("ALTER TYPE consent_source ADD VALUE IF NOT EXISTS 'SUBMISSION_FORM'")
    op.execute(
        f"""
        UPDATE email_templates
        SET body = '{NEW_REJECT_BODY}',
            required_vars = ARRAY['full_name', 'job_title'],
            updated_at = now()
        WHERE code = 'REJECT_THANK_YOU'
          AND 'consent_url' = ANY(required_vars)
        """
    )


def downgrade() -> None:
    op.execute(
        f"""
        UPDATE email_templates
        SET body = '{OLD_REJECT_BODY}',
            required_vars = ARRAY['full_name', 'job_title', 'consent_url', 'response_deadline'],
            updated_at = now()
        WHERE code = 'REJECT_THANK_YOU'
          AND body = '{NEW_REJECT_BODY}'
        """
    )
