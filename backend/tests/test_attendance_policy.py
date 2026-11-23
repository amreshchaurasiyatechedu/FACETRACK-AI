from datetime import date, datetime, time, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from app.models import AttendancePolicy
from app.services.attendance import attendance_metrics, is_working_day, organization_today


def _policy() -> AttendancePolicy:
    return AttendancePolicy(
        timezone="Asia/Kolkata",
        office_start_time=time(9),
        office_closing_time=time(17),
        grace_period_minutes=15,
        minimum_working_hours=8,
    )


def _utc_in_organization_time(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc)


def test_attendance_metrics_use_org_timezone_and_schedule() -> None:
    day = date(2026, 11, 23)
    record = SimpleNamespace(
        work_date=day.isoformat(),
        checked_in_at=_utc_in_organization_time(day, 9, 20),
        checked_out_at=_utc_in_organization_time(day, 16),
    )

    metrics = attendance_metrics(record, _policy())

    assert metrics == {
        "day_status": "half_day",
        "late_minutes": 5,
        "early_departure_minutes": 60,
        "worked_minutes": 400,
    }


def test_attendance_metrics_classify_full_day_at_minimum_hours() -> None:
    day = date(2026, 11, 23)
    record = SimpleNamespace(
        work_date=day.isoformat(),
        checked_in_at=_utc_in_organization_time(day, 9),
        checked_out_at=_utc_in_organization_time(day, 17),
    )

    metrics = attendance_metrics(record, _policy())

    assert metrics["day_status"] == "full_day"
    assert metrics["late_minutes"] == 0
    assert metrics["early_departure_minutes"] == 0
    assert metrics["worked_minutes"] == 480


def test_attendance_metrics_flag_subminute_late_and_early_events() -> None:
    day = date(2026, 11, 23)
    record = SimpleNamespace(
        work_date=day.isoformat(),
        checked_in_at=_utc_in_organization_time(day, 9, 15).replace(second=1),
        checked_out_at=_utc_in_organization_time(day, 16, 59).replace(second=59),
    )

    metrics = attendance_metrics(record, _policy())

    assert metrics["late_minutes"] == 1
    assert metrics["early_departure_minutes"] == 1


def test_organization_date_and_holidays_are_timezone_aware() -> None:
    policy = _policy()
    holiday = date(2026, 11, 24)

    assert organization_today(policy, datetime(2026, 11, 23, 19, tzinfo=timezone.utc)) == holiday
    assert is_working_day(date(2026, 11, 23), set())
    assert not is_working_day(holiday, {holiday})
    assert not is_working_day(date(2026, 11, 28), set())
