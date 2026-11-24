from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.core.config import settings


def test_phase3_migration_backfills_timestamps_and_round_trips(tmp_path, monkeypatch) -> None:
    database_url = f"sqlite:///{(tmp_path / 'phase3-migration.db').as_posix()}"
    monkeypatch.setattr(settings, "database_url", database_url)
    alembic_config = Config(str(Path(__file__).parents[1] / "alembic.ini"))

    command.upgrade(alembic_config, "0005_retention_index")
    engine = create_engine(database_url)
    try:
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO organizations (id, name, created_at) VALUES (1, 'Migration Org', '2026-01-01 09:00:00')")
            )
            connection.execute(
                text(
                    "INSERT INTO users "
                    "(id, organization_id, email, full_name, password_hash, role, is_active, "
                    "face_embedding, face_consent_at, created_at) "
                    "VALUES (1, 1, 'employee@example.com', 'Employee', 'hash', 'employee', 1, "
                    ":embedding, '2026-01-02 09:00:00', '2026-01-02 09:00:00')"
                ),
                {"embedding": b"encrypted-template"},
            )
            connection.execute(
                text(
                    "INSERT INTO departments (id, organization_id, name, manager_id) "
                    "VALUES (1, 1, 'Operations', NULL)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO sites "
                    "(id, organization_id, name, latitude, longitude, radius_meters, is_active) "
                    "VALUES (1, 1, 'Main', 1.0, 1.0, 150.0, 1)"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO attendance_records "
                    "(id, organization_id, user_id, site_id, work_date, checked_in_at, "
                    "latitude, longitude, gps_accuracy_meters, check_in_distance_meters, "
                    "face_verified, location_verified) "
                    "VALUES (1, 1, 1, 1, '2026-01-02', '2026-01-02 09:00:00', "
                    "1.0, 1.0, 5.0, 0.0, 0, 1)"
                )
            )

        command.upgrade(alembic_config, "head")
        with engine.connect() as connection:
            invitation_columns = {
                column["name"] for column in inspect(engine).get_columns("registration_invites")
            }
            invitation_indexes = {
                index["name"] for index in inspect(engine).get_indexes("registration_invites")
            }
            department = connection.execute(
                text("SELECT created_at, updated_at FROM departments WHERE id = 1")
            ).one()
            site = connection.execute(
                text("SELECT created_at, updated_at FROM sites WHERE id = 1")
            ).one()
            attendance = connection.execute(
                text(
                    "SELECT checked_in_at, created_at, updated_at, record_source "
                    "FROM attendance_records WHERE id = 1"
                )
            ).one()
            face_profile = connection.execute(
                text("SELECT encrypted_embedding, consent_at FROM face_profiles WHERE user_id = 1")
            ).one()
            geofence = connection.execute(
                text("SELECT latitude, longitude, radius_meters FROM geofences WHERE site_id = 1")
            ).one()
            location_verification = connection.execute(
                text(
                    "SELECT action, latitude, longitude, accuracy_meters, distance_meters "
                    "FROM location_verifications WHERE attendance_id = 1"
                )
            ).one()
        with engine.begin() as connection:
            connection.execute(
                text(
                    "INSERT INTO student_profiles "
                    "(user_id, phone_number, course, class_division, academic_year, created_at, updated_at) "
                    "VALUES (1, '555-0199', 'Computer Science', 'A', '2025-2026', "
                    "'2026-01-03 09:00:00', '2026-01-03 09:00:00')"
                )
            )
            connection.execute(
                text(
                    "INSERT INTO student_registration_requests "
                    "(id, user_id, organization_id, status, submitted_at, reviewed_at, reviewer_id, review_reason) "
                    "VALUES (1, 1, 1, 'pending', '2026-01-03 09:00:00', NULL, NULL, NULL)"
                )
            )
        with engine.connect() as connection:
            student_profile = connection.execute(
                text("SELECT course, class_division FROM student_profiles WHERE user_id = 1")
            ).one()
            registration = connection.execute(
                text(
                    "SELECT status, reviewer_id FROM student_registration_requests WHERE user_id = 1"
                )
            ).one()
        assert department.created_at == department.updated_at
        assert site.created_at == site.updated_at
        assert attendance.checked_in_at == attendance.created_at == attendance.updated_at
        assert attendance.record_source == "standard"
        assert {
            "request_type",
            "requested_work_date",
            "requested_site_id",
        }.issubset({column["name"] for column in inspect(engine).get_columns("attendance_correction_requests")})
        assert "revoked_at" in invitation_columns
        assert "ix_registration_invites_org_created" in invitation_indexes
        assert face_profile.encrypted_embedding == b"encrypted-template"
        assert face_profile.consent_at == "2026-01-02 09:00:00"
        assert (geofence.latitude, geofence.longitude, geofence.radius_meters) == (1.0, 1.0, 150.0)
        assert location_verification.action == "check_in"
        assert (location_verification.accuracy_meters, location_verification.distance_meters) == (5.0, 0.0)
        assert (student_profile.course, student_profile.class_division) == ("Computer Science", "A")
        assert (registration.status, registration.reviewer_id) == ("pending", None)

        command.downgrade(alembic_config, "0005_retention_index")
        assert "updated_at" not in {column["name"] for column in inspect(engine).get_columns("users")}
        assert "created_at" not in {column["name"] for column in inspect(engine).get_columns("sites")}
        with engine.connect() as connection:
            restored_face = connection.execute(
                text("SELECT face_embedding, face_consent_at FROM users WHERE id = 1")
            ).one()
            restored_site = connection.execute(
                text("SELECT latitude, longitude, radius_meters FROM sites WHERE id = 1")
            ).one()
        assert restored_face.face_embedding == b"encrypted-template"
        assert restored_site.latitude == restored_site.longitude == 1.0
        assert restored_site.radius_meters == 150.0
        command.upgrade(alembic_config, "head")
        assert "updated_at" in {column["name"] for column in inspect(engine).get_columns("users")}
    finally:
        engine.dispose()
