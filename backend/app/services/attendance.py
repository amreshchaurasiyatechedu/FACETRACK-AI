from datetime import date, datetime, time, timedelta, timezone
from math import ceil
from zoneinfo import ZoneInfo

from app.models import AttendancePolicy, AttendanceRecord


def _as_utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def organization_today(policy: AttendancePolicy, instant: datetime | None = None) -> date:
    now = _as_utc(instant or datetime.now(timezone.utc))
    return now.astimezone(ZoneInfo(policy.timezone)).date()


def scheduled_datetime(work_date: date, schedule_time: time, policy: AttendancePolicy) -> datetime:
    return datetime.combine(work_date, schedule_time, tzinfo=ZoneInfo(policy.timezone))


def attendance_metrics(record: AttendanceRecord, policy: AttendancePolicy) -> dict[str, int | str | None]:
    work_date = date.fromisoformat(record.work_date)
    zone = ZoneInfo(policy.timezone)
    checked_in = _as_utc(record.checked_in_at)
    late_deadline = scheduled_datetime(
        work_date,
        policy.office_start_time,
        policy,
    ) + timedelta(minutes=policy.grace_period_minutes)
    late_minutes = max(0, ceil((checked_in.astimezone(zone) - late_deadline).total_seconds() / 60))

    checked_out = _as_utc(record.checked_out_at) if record.checked_out_at else None
    worked_minutes = (
        max(0, int((checked_out - checked_in).total_seconds() // 60))
        if checked_out is not None
        else None
    )
    early_departure_minutes = 0
    if checked_out is not None:
        closing = scheduled_datetime(work_date, policy.office_closing_time, policy)
        early_departure_minutes = max(
            0,
            ceil((closing - checked_out.astimezone(zone)).total_seconds() / 60),
        )

    if worked_minutes is None:
        day_status = "incomplete"
    elif worked_minutes >= policy.minimum_working_hours * 60:
        day_status = "full_day"
    else:
        day_status = "half_day"

    return {
        "day_status": day_status,
        "late_minutes": late_minutes,
        "early_departure_minutes": early_departure_minutes,
        "worked_minutes": worked_minutes,
    }


def is_working_day(day: date, holidays: set[date]) -> bool:
    return day.weekday() < 5 and day not in holidays
