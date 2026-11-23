from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.models import (
    AttendanceCorrectionRequest,
    AttendanceRecord,
    AuditLog,
    LoginEvent,
    LivenessChallenge,
    LocationVerification,
    RecognitionAttempt,
    utcnow,
)


ATTENDANCE_RETENTION_YEARS = 3
LOCATION_RETENTION_DAYS = 30
SECURITY_LOG_RETENTION_DAYS = 90


def _years_before(value: datetime, years: int) -> datetime:
    try:
        return value.replace(year=value.year - years)
    except ValueError:
        return value.replace(year=value.year - years, day=28)


def purge_expired_records(db: Session, *, now: datetime | None = None) -> dict[str, int]:
    current_time = now or utcnow()
    if current_time.tzinfo is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    else:
        current_time = current_time.astimezone(timezone.utc)

    attendance_cutoff = _years_before(current_time, ATTENDANCE_RETENTION_YEARS)
    location_cutoff = current_time - timedelta(days=LOCATION_RETENTION_DAYS)
    security_cutoff = current_time - timedelta(days=SECURITY_LOG_RETENTION_DAYS)
    expired_attendance = select(AttendanceRecord.id).where(
        AttendanceRecord.checked_in_at < attendance_cutoff
    )

    corrections_deleted = db.execute(
        delete(AttendanceCorrectionRequest).where(
            AttendanceCorrectionRequest.attendance_id.in_(expired_attendance)
        )
    ).rowcount or 0
    location_verifications_deleted = db.execute(
        delete(LocationVerification).where(
            LocationVerification.attendance_id.in_(expired_attendance)
        ).execution_options(synchronize_session=False)
    ).rowcount or 0
    attendance_deleted = db.execute(
        delete(AttendanceRecord).where(AttendanceRecord.checked_in_at < attendance_cutoff)
    ).rowcount or 0
    location_verifications_deleted += db.execute(
        delete(LocationVerification).where(
            LocationVerification.created_at < location_cutoff
        ).execution_options(synchronize_session=False)
    ).rowcount or 0
    location_records_scrubbed = db.execute(
        update(AttendanceRecord)
        .where(AttendanceRecord.checked_in_at < location_cutoff)
        .values(
            latitude=None,
            longitude=None,
            gps_accuracy_meters=None,
            check_in_distance_meters=None,
            check_out_latitude=None,
            check_out_longitude=None,
            check_out_gps_accuracy_meters=None,
            check_out_distance_meters=None,
            face_distance=None,
        )
    ).rowcount or 0

    security_counts: dict[str, int] = {}
    for model in (AuditLog, LoginEvent, RecognitionAttempt, LivenessChallenge):
        security_counts[model.__tablename__] = db.execute(
            delete(model).where(model.created_at < security_cutoff)
        ).rowcount or 0

    db.expire_all()
    return {
        "attendance_corrections": corrections_deleted,
        "attendance_records": attendance_deleted,
        "location_verifications_deleted": location_verifications_deleted,
        "location_records_scrubbed": location_records_scrubbed,
        **security_counts,
    }
