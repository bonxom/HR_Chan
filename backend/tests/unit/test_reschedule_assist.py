"""Reschedule assistant: candidate windows and slot ranking (pure functions)."""

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.modules.interviews.reschedule_assist import (
    normalize_windows,
    rank_slots,
    window_out,
)

TZ = ZoneInfo("Asia/Ho_Chi_Minh")
TODAY = date(2026, 12, 2)  # Wednesday


def raw(day, start=None, end=None, kind="available"):
    return {"date": day, "start": start, "end": end, "kind": kind}


def test_normalize_keeps_valid_windows_and_full_days():
    windows = normalize_windows(
        [
            raw("2026-12-03", "13:00", "17:30"),
            raw("2026-12-04", kind="unavailable"),
            raw("2026-12-01", "08:00", "12:00"),  # past
            raw("2027-01-30", "08:00", "12:00"),  # beyond horizon
            raw("2026-12-05", "15:00", "14:00"),  # start >= end
            raw("2026-12-05", "25:00", "26:00"),  # invalid time
            raw("not-a-date", "08:00", "09:00"),
            raw("2026-12-07", "09:00", "10:00", kind="maybe"),
            "garbage",
        ],
        TODAY,
    )
    assert [(w.day, w.start, w.end, w.kind) for w in windows] == [
        (date(2026, 12, 3), time(13), time(17, 30), "available"),
        (date(2026, 12, 4), None, None, "unavailable"),
    ]
    assert window_out(windows[0]) == {
        "date": "2026-12-03",
        "start": "13:00",
        "end": "17:30",
        "kind": "available",
    }
    assert window_out(windows[1])["start"] is None


def test_normalize_rejects_non_list():
    assert normalize_windows("x", TODAY) == []


def slot(day, hour, minute=0):
    start = datetime(2026, 12, day, hour, minute, tzinfo=TZ)
    return {"start_at": start, "end_at": start + timedelta(hours=1)}


FREE = [
    slot(3, 8),
    slot(3, 9),
    slot(3, 14),
    slot(3, 15),
    slot(4, 9),
    slot(4, 14),
    slot(7, 10),
]


def test_slots_inside_available_windows_rank_first_and_busy_ones_are_removed():
    windows = normalize_windows(
        [
            raw("2026-12-03", "13:00", "17:30"),
            raw("2026-12-04", "13:00", "17:30"),
            raw("2026-12-03", "08:00", "12:00", "unavailable"),
        ],
        TODAY,
    )
    ranked = rank_slots(FREE, windows)
    assert [r["start_at"] for r in ranked] == [
        slot(3, 14)["start_at"],
        slot(3, 15)["start_at"],
        slot(4, 14)["start_at"],
    ]
    assert all(r["match"] == "preferred" for r in ranked)
    assert "chiều" in ranked[0]["reason"] and "03/12" in ranked[0]["reason"]


def test_preferred_then_fallback_fill_and_never_busy():
    windows = normalize_windows(
        [raw("2026-12-04", "13:00", "17:30"), raw("2026-12-03", kind="unavailable")],
        TODAY,
    )
    ranked = rank_slots(FREE, windows)
    assert [r["match"] for r in ranked] == ["preferred", "fallback", "fallback"]
    assert ranked[0]["start_at"] == slot(4, 14)["start_at"]
    assert all(r["start_at"].day != 3 for r in ranked)


def test_no_available_windows_gives_earliest_neutral_slots():
    windows = normalize_windows([raw("2026-12-03", "08:00", "10:00", "unavailable")], TODAY)
    ranked = rank_slots(FREE, windows)
    assert [r["start_at"] for r in ranked] == [
        slot(3, 14)["start_at"],
        slot(3, 15)["start_at"],
        slot(4, 9)["start_at"],
    ]
    assert {r["match"] for r in ranked} == {"neutral"}


def test_no_match_at_all_returns_fallback_with_reason():
    windows = normalize_windows([raw("2026-12-10", "13:00", "17:30")], TODAY)
    ranked = rank_slots(FREE[:2], windows)
    assert [r["match"] for r in ranked] == ["fallback", "fallback"]
    assert "Không còn giờ trống" in ranked[0]["reason"]


def test_limit_and_empty_inputs():
    assert rank_slots([], []) == []
    assert len(rank_slots(FREE, [], limit=2)) == 2


@pytest.mark.parametrize("busy_day", ["2026-12-03", "2026-12-04", "2026-12-07"])
def test_full_day_busy_removes_every_slot_that_day(busy_day):
    windows = normalize_windows([raw(busy_day, kind="unavailable")], TODAY)
    ranked = rank_slots(FREE, windows, limit=10)
    assert all(r["start_at"].date().isoformat() != busy_day for r in ranked)
