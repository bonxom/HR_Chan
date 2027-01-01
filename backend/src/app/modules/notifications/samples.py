"""Sample values for previewing and test-sending templates; fictional data only.

Keyed by variable name and shared by every template in ``seeds.TEMPLATE_SEEDS``; a test
checks that each template is covered.
"""

from types import MappingProxyType

_LINK = "https://example.com/lien-ket-mau"

SAMPLE_VALUES = MappingProxyType(
    {
        "action": "Hủy buổi phỏng vấn",
        "admin_url": _LINK,
        "application_id": "1024",
        "candidate_name": "Nguyễn Văn Mẫu",
        "change": "đổi sang 14:00 ngày 12/01/2027",
        "company_email": "trainee@example.com",
        "login_url": _LINK,
        "setup_url": _LINK,
        "comment": "Bài làm đầy đủ, trình bày rõ ràng.",
        "confirm_url": _LINK,
        "department": "Phòng Kỹ thuật & Dữ liệu",
        "due_at": "15/01/2027 17:30",
        "duration_days": "60",
        "end_date": "12/03/2027",
        "error_code": "smtp_timeout",
        "failed_template": "INTERVIEW_INVITE",
        "full_name": "Nguyễn Văn Mẫu",
        "handle_due_at": "13/01/2027 17:30",
        "hr_message": "Lịch được dời theo đề nghị của bạn.\n",
        "interview_id": "315",
        "interview_time": "12/01/2027 09:00",
        "job_title": "Lập trình viên Backend",
        "late_note": " (nộp muộn)",
        "location": "Hà Nội",
        "manager_name": "Trần Thị Quản Lý",
        "manager_url": _LINK,
        "meet_link": "https://meet.google.com/abc-defg-hij",
        "note": "Không có ghi chú",
        "otp_code": "123456",
        "overdue_count": "2",
        "overdue_list": "- Hồ sơ #1024\n- Hồ sơ #1031",
        "probation_count": "1",
        "probation_list": "- Nguyễn Văn Mẫu, kết thúc 12/03/2027",
        "response": "Đồng ý",
        "response_deadline": "08/01/2027 17:30",
        "response_subject": "Lời mời phỏng vấn",
        "response_time": "07/01/2027 10:15",
        "response_url": _LINK,
        "result": "Đạt",
        "set_password_url": _LINK,
        "start_date": "12/01/2027",
        "submitted_at": "14/01/2027 16:20",
        "task_count": "1",
        "task_list": "- Viết báo cáo tuần, hạn 15/01/2027 17:30",
        "task_title": "Viết báo cáo tuần",
        "task_url": _LINK,
        "trainee_name": "Nguyễn Văn Mẫu",
        "ttl_hours": "24",
        "ttl_minutes": "5",
    }
)
