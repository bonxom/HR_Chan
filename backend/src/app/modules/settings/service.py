"""Admin edits system parameters and company holidays.

Ranges come from ``min_value``/``max_value`` in the database. A save is all-or-nothing:
rows are locked in key order, then each caller-supplied ``expected_updated_at`` must still
match, so two administrators cannot silently overwrite each other. Nothing is cached, so
the next operation on any server uses the new value (BR45, NFR31).
"""

import uuid
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from sqlalchemy import extract, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import clock
from app.core.adapters import field_errors
from app.core.exceptions import AppError
from app.core.interview_scheduler import ACTIVE, COMPANY_TZ
from app.modules.accounts.models import Account
from app.modules.audit.models import AuditOutcome
from app.modules.audit.schemas import AuditAction, AuditEventInput
from app.modules.audit.service import record_event
from app.modules.interviews.models import Interview
from app.modules.settings import repository as keys
from app.modules.settings.models import Holiday, SystemSetting
from app.modules.settings.schemas import HolidayIn, SettingChangeIn, WorkingHours

EDITABLE_KEYS = (
    keys.WORKING_HOURS,
    keys.INTERVIEW_DURATION_MINUTES,
    keys.INTERVIEW_GAP_DAYS,
    keys.MAX_RESCHEDULE_REQUESTS,
    keys.RESPONSE_DEADLINE_DAYS,
    keys.HR_REVIEW_DAYS,
    keys.OTP_TTL_MINUTES,
    keys.SUBMISSION_TTL_HOURS,
    keys.TALENT_POOL_MONTHS,
    keys.SESSION_IDLE_MINUTES,
    keys.AUTO_INVITE_THRESHOLD,
    keys.JOB_SUGGESTION_LIMIT,
)
# Hai tham số được kiểm tra cùng nhau nên luôn khóa cả hai khi một trong hai đổi.
LINKED_KEYS = frozenset({keys.WORKING_HOURS, keys.INTERVIEW_DURATION_MINUTES})
DECIMALS = {keys.AUTO_INVITE_THRESHOLD: 2}
DEFAULT_WORKING_HOURS = {"start": "08:00", "end": "17:30"}
HOLIDAY_NAME_MAX = 150


def company_today() -> date:
    return clock.utcnow().astimezone(COMPANY_TZ).date()


def _number(value: Decimal | None) -> int | float | None:
    if value is None:
        return None
    return int(value) if value == value.to_integral_value() else float(value)


def _plain(row: SystemSetting):
    """JSON-ready current value (a number, or the working-hours object)."""
    if row.key == keys.WORKING_HOURS:
        return {"start": row.value_json["start"], "end": row.value_json["end"]}
    return _number(row.value)


def _missing_configuration() -> AppError:
    return AppError(
        "Thiếu tham số cấu hình hệ thống. Cần chạy migration mới nhất.",
        status_code=503,
        code="configuration_error",
    )


async def list_settings(session: AsyncSession) -> list[dict]:
    rows = (
        await session.execute(
            select(SystemSetting, Account.full_name)
            .outerjoin(Account, Account.id == SystemSetting.updated_by)
            .where(SystemSetting.key.in_(EDITABLE_KEYS))
            .execution_options(populate_existing=True)
        )
    ).all()
    found = {row.key: (row, name) for row, name in rows}
    if len(found) != len(EDITABLE_KEYS):
        raise _missing_configuration()
    items = []
    for key in EDITABLE_KEYS:
        row, name = found[key]
        is_hours = key == keys.WORKING_HOURS
        items.append(
            {
                "key": key,
                "value": _plain(row),
                "default": DEFAULT_WORKING_HOURS if is_hours else _number(row.default_value),
                "min": _number(row.min_value),
                "max": _number(row.max_value),
                "decimals": DECIMALS.get(key, 0),
                "unit": row.unit,
                "updated_at": row.updated_at,
                "updated_by": name,
            }
        )
    return items


def _number_error(row: SystemSetting, value) -> str | None:
    if isinstance(value, WorkingHours):
        return "Giá trị phải là số."
    number = Decimal(str(value))
    places = DECIMALS.get(row.key, 0)
    if number != round(number, places):
        return f"Chỉ nhập tối đa {places} chữ số thập phân." if places else "Phải là số nguyên."
    if not row.min_value <= number <= row.max_value:
        return f"Giá trị phải từ {_number(row.min_value)} đến {_number(row.max_value)}."
    return None


def _minutes(value: str) -> int:
    moment = time.fromisoformat(value)
    return moment.hour * 60 + moment.minute


def _hours_error(hours: dict, duration: Decimal) -> str | None:
    length = _minutes(hours["end"]) - _minutes(hours["start"])
    if length <= 0:
        return "Giờ bắt đầu phải trước giờ kết thúc."
    if length < duration:
        return f"Giờ làm việc phải đủ cho một buổi phỏng vấn {_number(duration)} phút."
    return None


def _validate(rows: dict[str, SystemSetting], wanted: dict) -> dict[str, str]:
    errors: dict[str, str] = {}
    for key, value in wanted.items():
        if key != keys.WORKING_HOURS:
            problem = _number_error(rows[key], value)
        else:
            problem = None if isinstance(value, WorkingHours) else "Giờ làm việc không hợp lệ."
        if problem:
            errors[key] = problem
    if errors or not LINKED_KEYS & wanted.keys():
        return errors
    hours = wanted.get(keys.WORKING_HOURS)
    hours = hours.model_dump() if hours is not None else _plain(rows[keys.WORKING_HOURS])
    duration = wanted.get(keys.INTERVIEW_DURATION_MINUTES)
    duration = (
        Decimal(str(duration))
        if duration is not None
        else rows[keys.INTERVIEW_DURATION_MINUTES].value
    )
    problem = _hours_error(hours, duration)
    if problem:
        # Gắn lỗi vào ô Admin vừa đổi.
        key = keys.WORKING_HOURS
        errors[key if key in wanted else keys.INTERVIEW_DURATION_MINUTES] = problem
    return errors


async def _save(session: AsyncSession, actor_id: uuid.UUID, changes: list[SettingChangeIn]) -> None:
    wanted = {change.key: change.value for change in changes}
    if len(wanted) != len(changes):
        raise field_errors({"changes": "Mỗi tham số chỉ được gửi một lần."})
    unknown = wanted.keys() - set(EDITABLE_KEYS)
    if unknown:
        raise field_errors({"changes": "Có tham số không sửa được."})

    locked = set(wanted) | (LINKED_KEYS if LINKED_KEYS & wanted.keys() else set())
    # Khóa theo thứ tự khóa chính để hai lượt lưu không chờ vòng nhau.
    found = await session.scalars(
        select(SystemSetting)
        .where(SystemSetting.key.in_(locked))
        .order_by(SystemSetting.key)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    rows = {row.key: row for row in found}
    if rows.keys() != locked:
        raise _missing_configuration()
    if any(rows[change.key].updated_at != change.expected_updated_at for change in changes):
        raise AppError(
            "Cấu hình vừa được người khác thay đổi. Vui lòng tải lại trước khi lưu.",
            status_code=409,
            code="stale_settings",
        )
    errors = _validate(rows, wanted)
    if errors:
        raise field_errors(errors)

    now = clock.utcnow()
    audit: dict[str, dict] = {}
    for key in sorted(wanted):
        row, value = rows[key], wanted[key]
        before = _plain(row)
        if key == keys.WORKING_HOURS:
            after = value.model_dump()
        else:
            after = _number(Decimal(str(value)))
        if after == before:
            continue
        if key == keys.WORKING_HOURS:
            row.value_json = after
        else:
            row.value = Decimal(str(value))
        row.updated_by = actor_id
        row.updated_at = now
        audit[key] = {"before": before, "after": after}
    if audit:
        await record_event(
            session,
            AuditEventInput(
                action=AuditAction.SETTINGS_UPDATED,
                outcome=AuditOutcome.SUCCESS,
                actor_id=actor_id,
                target_type="system_settings",
                metadata={"changes": audit},
            ),
        )


async def save_settings(
    session: AsyncSession, *, actor_id: uuid.UUID, changes: list[SettingChangeIn]
) -> list[dict]:
    try:
        await _save(session, actor_id, changes)
        await session.commit()
    except Exception:
        await session.rollback()
        raise
    return await list_settings(session)


# ---- ngày nghỉ --------------------------------------------------------------------------


async def list_holidays(session: AsyncSession, year: int) -> list[dict]:
    rows = await session.scalars(
        select(Holiday)
        .where(extract("year", Holiday.holiday_date) == year)
        .order_by(Holiday.holiday_date)
    )
    return [{"date": row.holiday_date, "name": row.name} for row in rows]


async def _affected_interviews(session: AsyncSession, day: date) -> list[datetime]:
    start = datetime.combine(day, time.min, COMPANY_TZ)
    rows = await session.scalars(
        select(Interview.start_at)
        .where(
            Interview.status.in_(ACTIVE),
            Interview.start_at >= start,
            Interview.start_at < start + timedelta(days=1),
            Interview.start_at > clock.utcnow(),
        )
        .order_by(Interview.start_at)
    )
    return list(rows)


async def _audit_holiday(session, actor_id, action, day: date, *, before, after) -> None:
    await record_event(
        session,
        AuditEventInput(
            action=action,
            outcome=AuditOutcome.SUCCESS,
            actor_id=actor_id,
            target_type="holiday",
            target_id=day.isoformat(),
            metadata={"changes": {"name": {"before": before, "after": after}}},
        ),
    )


async def create_holiday(session: AsyncSession, *, actor_id: uuid.UUID, payload: HolidayIn) -> dict:
    """Save the holiday and report booked interviews; those interviews are left unchanged."""
    errors: dict[str, str] = {}
    name = " ".join(payload.name.split())
    if not 1 <= len(name) <= HOLIDAY_NAME_MAX:
        errors["name"] = f"Tên ngày nghỉ dài 1–{HOLIDAY_NAME_MAX} ký tự."
    if payload.date < company_today():
        errors["date"] = "Không thêm được ngày đã qua."
    if errors:
        raise field_errors(errors)
    session.add(Holiday(holiday_date=payload.date, name=name))
    try:
        await session.flush()
    except IntegrityError:
        await session.rollback()
        raise AppError(
            "Ngày này đã có trong danh sách ngày nghỉ.", status_code=409, code="duplicate_holiday"
        ) from None
    await _audit_holiday(
        session, actor_id, AuditAction.HOLIDAY_CREATED, payload.date, before=None, after=name
    )
    affected = await _affected_interviews(session, payload.date)
    await session.commit()
    return {
        "date": payload.date,
        "name": name,
        "affected_interviews": {"count": len(affected), "start_times": affected},
    }


async def delete_holiday(session: AsyncSession, *, actor_id: uuid.UUID, day: date) -> None:
    row = await session.get(Holiday, day, with_for_update=True)
    if row is None:
        await session.rollback()
        raise AppError("Không tìm thấy ngày nghỉ.", status_code=404, code="holiday_not_found")
    name = row.name
    await session.delete(row)
    await _audit_holiday(
        session, actor_id, AuditAction.HOLIDAY_DELETED, day, before=name, after=None
    )
    await session.commit()
