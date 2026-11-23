from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import (
    AttendanceCorrectionRequest,
    AttendancePolicy,
    AttendanceRecord,
    AuditLog,
    Department,
    LoginEvent,
    LivenessChallenge,
    LocationVerification,
    Organization,
    RecognitionAttempt,
    Role,
    RoleDefinition,
    Site,
    User,
)
from app.services.retention import purge_expired_records


def test_retention_purges_old_records_and_scrubs_expired_location() -> None:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine)
    now = datetime(2026, 1, 1, tzinfo=timezone.utc)

    with sessions() as db:
        db.add(
            RoleDefinition(
                name=Role.EMPLOYEE.value,
                display_name="Employee",
            )
        )
        organization = Organization(name="Retention test organization")
        db.add(organization)
        db.flush()
        department = Department(organization_id=organization.id, name="Test")
        db.add(department)
        site = Site(
            organization_id=organization.id,
            name="Test site",
            latitude=40,
            longitude=-70,
            radius_meters=100,
        )
        db.add(site)
        db.flush()
        person = User(
            organization_id=organization.id,
            department_id=department.id,
            email="retention@example.com",
            full_name="Retention User",
            password_hash="unused",
            face_embedding=b"encrypted-template",
            face_consent_at=now - timedelta(days=10),
        )
        db.add(person)
        db.add(AttendancePolicy(organization_id=organization.id))
        db.flush()

        old_attendance = AttendanceRecord(
            organization_id=organization.id,
            user_id=person.id,
            site_id=site.id,
            work_date=(now - timedelta(days=365 * 4)).date().isoformat(),
            checked_in_at=now - timedelta(days=365 * 4),
            latitude=40.1,
            longitude=-70.1,
            gps_accuracy_meters=8,
            check_in_distance_meters=10,
            face_distance=0.1,
        )
        recent_attendance = AttendanceRecord(
            organization_id=organization.id,
            user_id=person.id,
            site_id=site.id,
            work_date=(now - timedelta(days=31)).date().isoformat(),
            checked_in_at=now - timedelta(days=31),
            latitude=40.1,
            longitude=-70.1,
            gps_accuracy_meters=8,
            check_in_distance_meters=10,
            face_distance=0.1,
        )
        fresh_attendance = AttendanceRecord(
            organization_id=organization.id,
            user_id=person.id,
            site_id=site.id,
            work_date=(now - timedelta(days=5)).date().isoformat(),
            checked_in_at=now - timedelta(days=5),
            latitude=40.1,
            longitude=-70.1,
            gps_accuracy_meters=8,
            check_in_distance_meters=10,
            face_distance=0.1,
        )
        db.add_all([old_attendance, recent_attendance, fresh_attendance])
        db.flush()
        db.add_all(
            [
                LocationVerification(
                    attendance=record,
                    user=person,
                    site=site,
                    action="check_in",
                    latitude=40.1,
                    longitude=-70.1,
                    accuracy_meters=8,
                    distance_meters=10,
                    verified=True,
                    created_at=record.checked_in_at,
                )
                for record in (old_attendance, recent_attendance, fresh_attendance)
            ]
        )
        db.add(AttendanceCorrectionRequest(
            organization_id=organization.id,
            user_id=person.id,
            attendance_id=old_attendance.id,
            reason="Old correction",
        ))

        db.add_all([
            AuditLog(
                organization_id=organization.id,
                actor_id=person.id,
                action="test",
                target_type="test",
                target_id="1",
                created_at=now - timedelta(days=91),
            ),
            LoginEvent(
                user_id=person.id,
                email=person.email,
                ip_address="127.0.0.1",
                created_at=now - timedelta(days=91),
            ),
            RecognitionAttempt(
                user_id=person.id,
                operation="verification",
                success=False,
                reason="test",
                created_at=now - timedelta(days=91),
            ),
            LivenessChallenge(
                id="old-challenge",
                user_id=person.id,
                actions_json="[]",
                expires_at=now - timedelta(days=91),
                created_at=now - timedelta(days=91),
            ),
        ])
        db.commit()
        old_attendance_id = old_attendance.id
        recent_attendance_id = recent_attendance.id
        fresh_attendance_id = fresh_attendance.id
        location_verification_ids = {
            record.id: record.location_verifications[0].id
            for record in (old_attendance, recent_attendance, fresh_attendance)
        }

        deleted_counts = purge_expired_records(db, now=now)
        db.commit()

        assert db.get(AttendanceRecord, old_attendance_id) is None
        scrubbed = db.get(AttendanceRecord, recent_attendance_id)
        assert scrubbed is not None
        assert scrubbed.latitude is None
        assert scrubbed.gps_accuracy_meters is None
        assert scrubbed.check_in_distance_meters is None
        assert scrubbed.face_distance is None
        fresh = db.get(AttendanceRecord, fresh_attendance_id)
        assert fresh is not None
        assert fresh.latitude == 40.1
        assert db.get(LocationVerification, location_verification_ids[old_attendance_id]) is None
        assert db.get(LocationVerification, location_verification_ids[recent_attendance_id]) is None
        assert db.get(LocationVerification, location_verification_ids[fresh_attendance_id]) is not None
        assert person.face_embedding == b"encrypted-template"
        assert person.face_profile.encrypted_embedding == b"encrypted-template"
        assert db.scalar(select(AttendanceCorrectionRequest.id)) is None
        assert db.scalar(select(AuditLog.id)) is None
        assert db.scalar(select(LoginEvent.id)) is None
        assert db.scalar(select(RecognitionAttempt.id)) is None
        assert db.scalar(select(LivenessChallenge.id)) is None

    assert deleted_counts["attendance_records"] == 1
    assert deleted_counts["attendance_corrections"] == 1
    assert deleted_counts["location_verifications_deleted"] == 2
    assert deleted_counts["location_records_scrubbed"] == 1
    assert deleted_counts["audit_logs"] == 1
    assert deleted_counts["login_events"] == 1
    assert deleted_counts["recognition_attempts"] == 1
    assert deleted_counts["liveness_challenges"] == 1
    engine.dispose()
