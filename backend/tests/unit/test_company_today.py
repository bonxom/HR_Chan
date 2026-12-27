from datetime import UTC, date, datetime

from app.core.clock import COMPANY_TZ, company_today
from app.modules.probation import task_service
from app.modules.recruitment import service as recruitment_service
from app.modules.settings import service as settings_service


def test_company_today_is_single_canonical_function() -> None:
    assert COMPANY_TZ.key == "Asia/Ho_Chi_Minh"
    assert settings_service.company_today is company_today
    assert task_service.company_today is company_today
    assert recruitment_service.company_today is company_today
    assert company_today(datetime(2026, 12, 26, 18, 0, tzinfo=UTC)) == date(2026, 12, 27)
