"""Optional HR message in the INTERVIEW_RESCHEDULED email.

Only the unedited default template is changed (an edited template keeps its text and
simply does not show the message). Downgrade restores the old default the same way.
"""

import sqlalchemy as sa

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

OLD_BODY = (
    "Xin chào {full_name},\nLịch phỏng vấn vị trí {job_title} đã được đổi sang"
    " {interview_time}.\nTham gia qua {meet_link}\nXác nhận lịch mới tại {confirm_url}\n"
    "Vui lòng phản hồi trước {response_deadline} (giờ Việt Nam). Link cũ không còn dùng được."
)
NEW_BODY = (
    "Xin chào {full_name},\nLịch phỏng vấn vị trí {job_title} đã được đổi sang"
    " {interview_time}.\n{hr_message}Tham gia qua {meet_link}\n"
    "Xác nhận lịch mới tại {confirm_url}\n"
    "Vui lòng phản hồi trước {response_deadline} (giờ Việt Nam). Link cũ không còn dùng được."
)
OLD_VARS = [
    "full_name",
    "job_title",
    "interview_time",
    "meet_link",
    "confirm_url",
    "response_deadline",
]
NEW_VARS = [
    "full_name",
    "job_title",
    "interview_time",
    "hr_message",
    "meet_link",
    "confirm_url",
    "response_deadline",
]

UPDATE = sa.text(
    "UPDATE email_templates SET body = :body, required_vars = :vars, updated_at = now()"
    " WHERE code = 'INTERVIEW_RESCHEDULED' AND body = :current"
).bindparams(sa.bindparam("vars", type_=sa.ARRAY(sa.Text)))


def upgrade():
    op.get_bind().execute(UPDATE, {"body": NEW_BODY, "vars": NEW_VARS, "current": OLD_BODY})


def downgrade():
    op.get_bind().execute(UPDATE, {"body": OLD_BODY, "vars": OLD_VARS, "current": NEW_BODY})
