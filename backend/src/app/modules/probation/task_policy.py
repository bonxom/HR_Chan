"""Pure working-day, holiday, deadline and conclusion-state rules for probation tasks."""

from datetime import date, datetime, time, timedelta

from app.core.interview_scheduler import COMPANY_TZ
from app.modules.probation.models import ProbationStatus

CONCLUSION_WINDOW_WORKING_DAYS = 5  # BR60


def display_time(value: datetime) -> str:
    return value.astimezone(COMPANY_TZ).strftime("%d/%m/%Y %H:%M")


def end_of_probation(end_date) -> datetime:
    """Last moment a task may be due: end of ``end_date`` in company time (BR57)."""
    return datetime.combine(end_date, time.max, tzinfo=COMPANY_TZ)


def is_working_day(day: date, holidays) -> bool:
    return day.weekday() < 5 and day not in holidays


def working_days_before(day: date, count: int, holidays) -> date:
    """The working day ``count`` working days before ``day`` (weekends, holidays skipped)."""
    counted = 0
    while counted < count:
        day -= timedelta(days=1)
        if is_working_day(day, holidays):
            counted += 1
    return day


def next_working_day(day: date, holidays) -> date:
    day += timedelta(days=1)
    while not is_working_day(day, holidays):
        day += timedelta(days=1)
    return day


def conclusion_opens_on(end_date: date, holidays) -> date:
    """BR60: the working day ``CONCLUSION_WINDOW_WORKING_DAYS`` working days before the end."""
    return working_days_before(end_date, CONCLUSION_WINDOW_WORKING_DAYS, holidays)


def conclusion_state(probation, counts, today, holidays):
    opens_on = conclusion_opens_on(probation.end_date, holidays)
    if probation.status != ProbationStatus.ONGOING:
        reason = "Đợt thử việc đã kết luận"
    elif today < opens_on:
        reason = f"Chỉ kết luận được từ ngày {opens_on.strftime('%d/%m/%Y')}"
    elif counts["pending_review"]:
        reason = f"Còn {counts['pending_review']} bài nộp chưa được đánh giá"
    else:
        reason = None
    return {"opens_on": opens_on, "can_conclude": reason is None, "blocked_reason": reason}
