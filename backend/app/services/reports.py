from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.dependencies import managed_department_ids
from app.models import (
    AttendanceHoliday,
    AttendancePolicy,
    AttendanceRecord,
    Department,
    Role,
    Site,
    User,
)
from app.services.attendance import attendance_metrics, is_working_day, organization_today

MAX_REPORT_ROWS = 50_000

DETAIL_COLUMNS = [
    "work_date",
    "full_name",
    "email",
    "role",
    "employee_number",
    "student_number",
    "department",
    "site",
    "checked_in_at",
    "checked_out_at",
    "day_status",
    "late_minutes",
    "early_departure_minutes",
    "worked_minutes",
    "worked_hours",
    "face_verified",
    "location_verified",
    "check_in_distance_meters",
    "check_out_location_verified",
    "check_out_distance_meters",
]
PERIOD_COLUMNS = [
    "period",
    "period_start",
    "period_end",
    "check_ins",
    "present_users",
    "absent_users",
    "late_arrivals",
    "full_days",
    "half_days",
    "incomplete_days",
    "worked_hours",
    "attendance_percentage",
]
PERSON_COLUMNS = [
    "full_name",
    "email",
    "role",
    "employee_number",
    "student_number",
    "department",
    "attendance_days",
    "absent_days",
    "late_days",
    "full_days",
    "half_days",
    "incomplete_days",
    "worked_hours",
    "attendance_percentage",
]
ABSENCE_COLUMNS = [
    "work_date",
    "full_name",
    "email",
    "role",
    "employee_number",
    "student_number",
    "department",
    "status",
]
LOCATION_COLUMNS = [
    "work_date",
    "full_name",
    "email",
    "site",
    "action",
    "timestamp",
    "latitude",
    "longitude",
    "accuracy_meters",
    "distance_meters",
    "verified",
]


class ReportTooLargeError(ValueError):
    pass


def _local_date(value: datetime, zone: ZoneInfo) -> date:
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(zone).date()


def _local_time(value: datetime | None, zone: ZoneInfo) -> str:
    if value is None:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(zone).isoformat()


def _person_fields(person: User, department_name: str | None) -> dict[str, Any]:
    return {
        "user_id": person.id,
        "full_name": person.full_name,
        "email": person.email,
        "role": person.role,
        "employee_number": person.employee_number or "",
        "student_number": person.student_number or "",
        "department_id": person.department_id,
        "department": department_name or "Unassigned",
    }


def _aggregate_person(
    person: User,
    department_name: str | None,
    records: list[dict[str, Any]],
    expected_dates: list[date],
    absence_dates: list[date],
) -> dict[str, Any]:
    present_dates = {date.fromisoformat(row["work_date"]) for row in records}
    full_days = sum(row["day_status"] == "full_day" for row in records)
    half_days = sum(row["day_status"] == "half_day" for row in records)
    incomplete_days = sum(row["day_status"] == "incomplete" for row in records)
    worked_minutes = sum(row["worked_minutes"] or 0 for row in records)
    attendance_units = full_days + half_days * 0.5
    expected_count = len(expected_dates)
    return {
        **_person_fields(person, department_name),
        "attendance_days": len(present_dates),
        "absent_days": sum(day not in present_dates for day in absence_dates),
        "late_days": sum(row["late_minutes"] > 0 for row in records),
        "full_days": full_days,
        "half_days": half_days,
        "incomplete_days": incomplete_days,
        "worked_hours": round(worked_minutes / 60, 2),
        "attendance_percentage": round(attendance_units * 100 / expected_count, 1)
        if expected_count else 0,
    }


def _period_key(day: date, report_type: str) -> str:
    if report_type == "daily":
        return day.isoformat()
    if report_type == "weekly":
        return (day - timedelta(days=day.weekday())).isoformat()
    return day.strftime("%Y-%m")


def build_report(
    db: Session,
    actor: User,
    policy: AttendancePolicy,
    report_type: str,
    start_date: date,
    end_date: date,
    user_id: int | None = None,
    department_id: int | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    today = organization_today(policy)
    zone = ZoneInfo(policy.timezone)
    is_person_report = report_type in {"employee", "student"}
    roles = (
        (Role.EMPLOYEE.value,)
        if report_type == "employee"
        else (Role.STUDENT.value,)
        if report_type == "student"
        else (Role.EMPLOYEE.value, Role.STUDENT.value)
    )

    users_query = select(User).where(
        User.organization_id == actor.organization_id,
        User.role.in_(roles),
    )
    department_scope = managed_department_ids(db, actor) if actor.role == Role.MANAGER.value else []
    if actor.role == Role.MANAGER.value:
        users_query = users_query.where(
            User.department_id.in_(department_scope) if department_scope else False
        )
    if department_id is not None:
        users_query = users_query.where(User.department_id == department_id)
    if user_id is not None:
        users_query = users_query.where(User.id == user_id)
    people = list(db.scalars(users_query.order_by(User.full_name, User.id)))
    if user_id is not None and not people:
        raise LookupError("User not found in your report scope")
    if is_person_report and user_id is not None and people[0].role != report_type:
        raise ValueError(f"{report_type} reports can only include {report_type} accounts")
    active_people = [person for person in people if person.is_active]
    active_user_ids = {person.id for person in active_people}

    department_query = select(Department).where(Department.organization_id == actor.organization_id)
    if actor.role == Role.MANAGER.value:
        department_query = department_query.where(
            Department.id.in_(department_scope) if department_scope else False
        )
    if department_id is not None:
        department_query = department_query.where(Department.id == department_id)
    department_names = {item.id: item.name for item in db.scalars(department_query)}

    holiday_dates = set(db.scalars(
        select(AttendanceHoliday.holiday_date).where(
            AttendanceHoliday.organization_id == actor.organization_id,
            AttendanceHoliday.holiday_date >= start_date,
            AttendanceHoliday.holiday_date <= end_date,
        )
    ))
    period_dates = [
        start_date + timedelta(days=offset)
        for offset in range((end_date - start_date).days + 1)
    ]
    scheduled_dates = [day for day in period_dates if is_working_day(day, holiday_dates)]
    local_now = datetime.now(timezone.utc).astimezone(zone)
    absence_dates = [
        day for day in scheduled_dates
        if day < today or (day == today and local_now.time().replace(tzinfo=None) >= policy.office_closing_time)
    ]

    record_query = (
        select(AttendanceRecord, User, Department.name, Site.name)
        .join(User, User.id == AttendanceRecord.user_id)
        .outerjoin(Department, Department.id == User.department_id)
        .join(Site, Site.id == AttendanceRecord.site_id)
        .where(
            AttendanceRecord.organization_id == actor.organization_id,
            AttendanceRecord.work_date >= start_date.isoformat(),
            AttendanceRecord.work_date <= end_date.isoformat(),
            User.role.in_(roles),
        )
    )
    if actor.role == Role.MANAGER.value:
        record_query = record_query.where(
            User.department_id.in_(department_scope) if department_scope else False
        )
    if department_id is not None:
        record_query = record_query.where(User.department_id == department_id)
    if user_id is not None:
        record_query = record_query.where(User.id == user_id)
    record_rows = list(db.execute(
        record_query.order_by(AttendanceRecord.work_date, User.full_name, AttendanceRecord.id)
        .limit(MAX_REPORT_ROWS + 1)
    ))
    if len(record_rows) > MAX_REPORT_ROWS:
        raise ReportTooLargeError("Report exceeds 50,000 attendance rows; narrow the date range or department")

    records: list[dict[str, Any]] = []
    records_by_user: dict[int, list[dict[str, Any]]] = defaultdict(list)
    records_by_day: dict[date, list[dict[str, Any]]] = defaultdict(list)
    for record, person, department_name, site_name in record_rows:
        metrics = attendance_metrics(record, policy)
        worked_minutes = metrics["worked_minutes"]
        row = {
            **_person_fields(person, department_name),
            "site": site_name,
            "work_date": record.work_date,
            "checked_in_at": _local_time(record.checked_in_at, zone),
            "checked_out_at": _local_time(record.checked_out_at, zone),
            **metrics,
            "worked_hours": round(worked_minutes / 60, 2) if worked_minutes is not None else "",
            "face_verified": record.face_verified,
            "location_verified": record.location_verified,
            "check_in_distance_meters": record.check_in_distance_meters,
            "check_out_location_verified": record.check_out_location_verified,
            "check_out_distance_meters": record.check_out_distance_meters,
        }
        records.append(row)
        records_by_user[person.id].append(row)
        records_by_day[date.fromisoformat(record.work_date)].append(row)
    present_user_ids_by_day = {
        day: {row["user_id"] for row in day_rows}
        for day, day_rows in records_by_day.items()
    }

    if report_type in {"late", "working_hours"}:
        if report_type == "late":
            return [row for row in records if row["late_minutes"] > 0], DETAIL_COLUMNS
        return [
            _aggregate_person(
                person,
                department_names.get(person.department_id),
                records_by_user.get(person.id, []),
                [day for day in scheduled_dates if _local_date(person.created_at, zone) <= day],
                [day for day in absence_dates if _local_date(person.created_at, zone) <= day]
                if person.is_active else [],
            )
            for person in people
        ], PERSON_COLUMNS

    if report_type == "location_verification":
        locations: list[dict[str, Any]] = []
        for record, person, department_name, site_name in record_rows:
            for action, timestamp, latitude, longitude, accuracy, distance, verified in (
                (
                    "check_in",
                    record.checked_in_at,
                    record.latitude,
                    record.longitude,
                    record.gps_accuracy_meters,
                    record.check_in_distance_meters,
                    record.location_verified,
                ),
                (
                    "check_out",
                    record.checked_out_at,
                    record.check_out_latitude,
                    record.check_out_longitude,
                    record.check_out_gps_accuracy_meters,
                    record.check_out_distance_meters,
                    record.check_out_location_verified,
                ),
            ):
                if timestamp is not None:
                    locations.append({
                        "work_date": record.work_date,
                        "full_name": person.full_name,
                        "email": person.email,
                        "site": site_name,
                        "action": action,
                        "timestamp": _local_time(timestamp, zone),
                        "latitude": latitude,
                        "longitude": longitude,
                        "accuracy_meters": accuracy,
                        "distance_meters": distance,
                        "verified": verified,
                    })
        if len(locations) > MAX_REPORT_ROWS:
            raise ReportTooLargeError("Report exceeds 50,000 location checks; narrow the date range")
        return locations, LOCATION_COLUMNS

    if report_type == "absence":
        present = {
            (row["user_id"], date.fromisoformat(row["work_date"]))
            for row in records
        }
        absences: list[dict[str, Any]] = []
        for person in active_people:
            joined = _local_date(person.created_at, zone)
            for day in absence_dates:
                if day >= joined and (person.id, day) not in present:
                    absences.append({
                        **_person_fields(person, department_names.get(person.department_id)),
                        "work_date": day.isoformat(),
                        "status": "absent",
                    })
                    if len(absences) > MAX_REPORT_ROWS:
                        raise ReportTooLargeError("Absence report exceeds 50,000 rows; narrow the date range or department")
        return absences, ABSENCE_COLUMNS

    if is_person_report or report_type == "working_hours":
        return [
            _aggregate_person(
                person,
                department_names.get(person.department_id),
                records_by_user.get(person.id, []),
                [day for day in scheduled_dates if _local_date(person.created_at, zone) <= day],
                [day for day in absence_dates if _local_date(person.created_at, zone) <= day]
                if person.is_active else [],
            )
            for person in people
        ], PERSON_COLUMNS

    if report_type == "department":
        groups: dict[int | None, list[User]] = defaultdict(list)
        for person in active_people:
            groups[person.department_id].append(person)
        if None in {person.department_id for person in active_people}:
            department_names[None] = "Unassigned"
        output: list[dict[str, Any]] = []
        for key in sorted(groups, key=lambda value: department_names.get(value, "Unassigned").lower()):
            grouped_people = groups[key]
            grouped_ids = {person.id for person in grouped_people}
            grouped_records = [row for row in records if row["user_id"] in grouped_ids]
            scheduled_user_days = sum(
                day >= _local_date(person.created_at, zone)
                for person in grouped_people
                for day in scheduled_dates
            )
            confirmed_absences = sum(
                day >= _local_date(person.created_at, zone)
                and person.id not in present_user_ids_by_day.get(day, set())
                for person in grouped_people
                for day in absence_dates
            )
            units = sum(
                1.0 if row["day_status"] == "full_day" else
                0.5 if row["day_status"] == "half_day" else 0.0
                for row in grouped_records
            )
            output.append({
                "department": department_names.get(key, "Unassigned"),
                "users": len(grouped_people),
                "check_ins": len(grouped_records),
                "absent_user_days": confirmed_absences,
                "late_arrivals": sum(row["late_minutes"] > 0 for row in grouped_records),
                "worked_hours": round(sum(row["worked_minutes"] or 0 for row in grouped_records) / 60, 2),
                "attendance_percentage": round(units * 100 / scheduled_user_days, 1)
                if scheduled_user_days else 0,
            })
        return output, [
            "department", "users", "check_ins", "absent_user_days", "late_arrivals",
            "worked_hours", "attendance_percentage",
        ]

    grouped_dates: dict[str, list[date]] = defaultdict(list)
    for day in period_dates:
        grouped_dates[_period_key(day, report_type)].append(day)
    period_rows: list[dict[str, Any]] = []
    for period in sorted(grouped_dates):
        days = grouped_dates[period]
        dates = set(days)
        grouped_records = [
            row for row in records
            if date.fromisoformat(row["work_date"]) in dates and row["user_id"] in active_user_ids
        ]
        scheduled_user_days = sum(
            day >= _local_date(person.created_at, zone)
            for person in active_people
            for day in days
            if is_working_day(day, holiday_dates)
        )
        absent_user_days = sum(
            day >= _local_date(person.created_at, zone)
            and person.id not in present_user_ids_by_day.get(day, set())
            for person in active_people
            for day in days
            if day in absence_dates
        )
        units = sum(
            1.0 if row["day_status"] == "full_day" else
            0.5 if row["day_status"] == "half_day" else 0.0
            for row in grouped_records
        )
        period_rows.append({
            "period": period,
            "period_start": min(days).isoformat(),
            "period_end": max(days).isoformat(),
            "check_ins": len(grouped_records),
            "present_users": len({row["user_id"] for row in grouped_records}),
            "absent_users": absent_user_days,
            "late_arrivals": sum(row["late_minutes"] > 0 for row in grouped_records),
            "full_days": sum(row["day_status"] == "full_day" for row in grouped_records),
            "half_days": sum(row["day_status"] == "half_day" for row in grouped_records),
            "incomplete_days": sum(row["day_status"] == "incomplete" for row in grouped_records),
            "worked_hours": round(sum(row["worked_minutes"] or 0 for row in grouped_records) / 60, 2),
            "attendance_percentage": round(units * 100 / scheduled_user_days, 1)
            if scheduled_user_days else 0,
        })
    return period_rows, PERIOD_COLUMNS
