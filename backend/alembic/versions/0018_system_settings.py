"""System configuration (UC5.12-UC5.16): parameters that were fixed or lived in .env.

Only adds rows; a value that already exists is never overwritten.
"""

from alembic import op

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        INSERT INTO system_settings(key,value,default_value,min_value,max_value,unit,description)
        VALUES
            ('interview_duration_minutes',60,60,15,180,'phút','Thời lượng buổi phỏng vấn'),
            ('interview_gap_days',1,1,1,5,'ngày làm việc',
             'Khoảng cách từ hạn phản hồi đến buổi phỏng vấn'),
            ('otp_ttl_minutes',5,5,1,15,'phút','Hiệu lực mã OTP'),
            ('submission_ttl_hours',24,24,1,72,'giờ','Thời gian giữ CV tạm chưa nộp'),
            ('session_idle_minutes',30,30,5,120,'phút','Thời gian phiên không thao tác'),
            ('job_suggestion_limit',5,5,1,10,'việc làm','Số việc làm gợi ý tối đa')
        ON CONFLICT (key) DO NOTHING
    """)


def downgrade():
    op.execute("""
        DELETE FROM system_settings WHERE key IN (
            'interview_duration_minutes', 'interview_gap_days', 'otp_ttl_minutes',
            'submission_ttl_hours', 'session_idle_minutes', 'job_suggestion_limit'
        )
    """)
