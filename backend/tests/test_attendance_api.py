import asyncio
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_session_tokens, hash_password
from app.db import Base, get_db
from app.main import app
from app.models import (
    AttendancePolicy,
    AttendanceRecord,
    LocationVerification,
    Organization,
    Role,
    RoleDefinition,
    Site,
    User,
)


@pytest.fixture
def attendance_client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    test_sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    Base.metadata.create_all(engine)

    def override_db():
        db = test_sessions()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_db
    with test_sessions() as db:
        db.add(
            RoleDefinition(
                name=Role.EMPLOYEE.value,
                display_name="Employee",
            )
        )
        organization = Organization(name="Test organization")
        db.add(organization)
        db.flush()
        user = User(
            organization_id=organization.id,
            email="person@example.com",
            full_name="Test Person",
            password_hash=hash_password("test-password-with-enough-length"),
            role=Role.EMPLOYEE.value,
        )
        site = Site(
            organization_id=organization.id,
            name="Test site",
            latitude=37.422,
            longitude=-122.084,
            radius_meters=150,
        )
        policy = AttendancePolicy(
            organization_id=organization.id,
            require_face=False,
            require_location=False,
        )
        db.add_all([user, site, policy])
        db.commit()
        tokens = create_session_tokens(db, user.id)
        db.commit()
        token = tokens["access_token"]
        site_id = site.id

    async def send(data, headers, path="/api/attendance/check-in"):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            return await client.post(path, headers=headers, data=data)

    try:
        yield send, {"Authorization": f"Bearer {token}"}, site_id, test_sessions
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_policy_can_record_checkin_without_optional_verification(attendance_client) -> None:
    send, headers, site_id, _ = attendance_client

    response = asyncio.run(send({"site_id": str(site_id)}, headers))

    assert response.status_code == 201
    assert response.json()["face_verified"] is False
    assert response.json()["location_verified"] is False

    duplicate = asyncio.run(send({"site_id": str(site_id)}, headers))
    assert duplicate.status_code == 409


def test_personal_dashboard_uses_only_the_authenticated_users_records(attendance_client) -> None:
    send, headers, site_id, _ = attendance_client
    check_in = asyncio.run(send({"site_id": str(site_id)}, headers))
    assert check_in.status_code == 201

    async def get_dashboard():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            return await client.get("/api/attendance/my-dashboard", headers=headers)

    response = asyncio.run(get_dashboard())

    assert response.status_code == 200
    payload = response.json()
    assert payload["attendance_days"] == 1
    assert len(payload["records"]) == 1
    assert payload["records"][0]["id"] == check_in.json()["id"]
    assert payload["range_start"] <= payload["range_end"] == payload["today"]


@pytest.mark.parametrize(
    ("export_format", "content_type", "signature"),
    [
        ("xlsx", "spreadsheetml", b"PK"),
        ("csv", "text/csv", b"\xef\xbb\xbf"),
        ("pdf", "application/pdf", b"%PDF"),
    ],
)
def test_personal_attendance_exports_support_all_formats(
    attendance_client,
    export_format: str,
    content_type: str,
    signature: bytes,
) -> None:
    send, headers, site_id, _ = attendance_client
    assert asyncio.run(send({"site_id": str(site_id)}, headers)).status_code == 201

    async def export():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            return await client.get(
                "/api/attendance/my-export",
                headers=headers,
                params={"format": export_format},
            )

    response = asyncio.run(export())

    assert response.status_code == 200
    assert content_type in response.headers["content-type"]
    assert response.content.startswith(signature)
    assert response.headers["cache-control"] == "no-store"


def test_policy_requires_location_and_rejects_outside_geofence(attendance_client) -> None:
    send, headers, site_id, test_sessions = attendance_client
    with test_sessions() as db:
        policy = db.scalar(select(AttendancePolicy))
        policy.require_location = True
        db.commit()

    missing_location = asyncio.run(send({"site_id": str(site_id)}, headers))
    assert missing_location.status_code == 422

    outside_geofence = asyncio.run(
        send(
            {
                "site_id": str(site_id),
                "latitude": "37.5",
                "longitude": "-122.084",
                "accuracy_meters": "10",
            },
            headers,
        )
    )
    assert outside_geofence.status_code == 403
    with test_sessions() as db:
        assert db.scalar(select(AttendanceRecord.id)) is None


@pytest.mark.parametrize("accuracy", ["NaN", "inf", "-inf"])
def test_location_verification_rejects_non_finite_gps_values(attendance_client, accuracy: str) -> None:
    send, headers, site_id, test_sessions = attendance_client
    with test_sessions() as db:
        policy = db.scalar(select(AttendancePolicy))
        policy.require_location = True
        db.commit()

    response = asyncio.run(
        send(
            {
                "site_id": str(site_id),
                "latitude": "37.422",
                "longitude": "-122.084",
                "accuracy_meters": accuracy,
            },
            headers,
        )
    )

    assert response.status_code == 422
    with test_sessions() as db:
        assert db.scalar(select(AttendanceRecord.id)) is None


@pytest.mark.parametrize(
    ("candidate", "threshold", "liveness_status", "expected_status", "expected_match"),
    [
        ([0.8, 0.6], 0.3, None, 201, True),
        ([0.8, 0.6], 0.1, None, 403, False),
        ([0.0, 1.0], 0.3, None, 403, False),
        ([0.8, 0.6], 0.3, "failed", 403, False),
        ([0.8, 0.6], 0.3, "inconclusive", 422, False),
    ],
)
def test_attendance_face_verification_computes_similarity_on_backend(
    attendance_client,
    monkeypatch,
    candidate: list[float],
    threshold: float,
    liveness_status: str | None,
    expected_status: int,
    expected_match: bool,
) -> None:
    import numpy as np
    from cryptography.fernet import Fernet

    from app.core.config import settings
    from app.models import FaceProfile, RecognitionAttempt
    from app.routers import attendance as attendance_router
    from app.services import face as face_service

    send, headers, site_id, test_sessions = attendance_client
    monkeypatch.setattr(settings, "face_encryption_key", Fernet.generate_key().decode("ascii"))
    monkeypatch.setattr(
        face_service,
        "_read_image",
        lambda _data: np.zeros((160, 160, 3), dtype=np.uint8),
    )
    monkeypatch.setattr(face_service, "_real_single_face", lambda _image: None)
    monkeypatch.setattr(
        face_service,
        "_embedding",
        lambda _image: np.asarray([1.0, 0.0], dtype=np.float32),
    )
    encrypted_profile = face_service.create_encrypted_embedding(b"enrollment frame")
    with test_sessions() as db:
        user = db.scalar(select(User))
        policy = db.scalar(select(AttendancePolicy))
        assert user is not None
        assert policy is not None
        user.face_embedding = encrypted_profile
        user.face_consent_at = datetime.now(timezone.utc)
        policy.require_face = True
        policy.face_distance_threshold = threshold
        db.commit()
        assert db.get(FaceProfile, user.id) is not None

    monkeypatch.setattr(
        face_service,
        "_embedding",
        lambda _image: np.asarray(candidate, dtype=np.float32),
    )
    if liveness_status:
        def reject_liveness(_frames, _actions):
            raise face_service.LivenessVerificationError(
                liveness_status,
                "test liveness outcome",
            )

        monkeypatch.setattr(attendance_router, "verify_liveness_challenge", reject_liveness)
    else:
        monkeypatch.setattr(
            attendance_router,
            "verify_liveness_challenge",
            lambda _frames, _actions: None,
        )
    challenge = asyncio.run(
        send({}, headers, "/api/attendance/liveness/challenge")
    )
    assert challenge.status_code == 200
    files = [("frames", ("frame.jpg", b"captured frame", "image/jpeg")) for _ in range(8)]

    async def submit_checkin():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            return await client.post(
                "/api/attendance/check-in",
                headers=headers,
                data={
                    "site_id": str(site_id),
                    "challenge_id": challenge.json()["challenge_id"],
                },
                files=files,
            )

    response = asyncio.run(submit_checkin())
    assert response.status_code == expected_status, response.text
    if expected_match:
        assert response.json()["face_verified"] is True
        assert response.json()["face_distance"] == pytest.approx(0.2)
    else:
        if liveness_status:
            assert response.json()["detail"] == "test liveness outcome"
            expected_reason = f"liveness_{liveness_status}"
        else:
            assert response.json()["detail"] == "Face verification did not match the enrolled profile"
            expected_reason = "face_mismatch"
        with test_sessions() as db:
            attempt = db.scalar(
                select(RecognitionAttempt).where(RecognitionAttempt.reason == expected_reason)
            )
            assert attempt is not None
            assert db.scalar(select(AttendanceRecord.id)) is None


def test_check_in_and_check_out_store_server_verified_location_results(attendance_client) -> None:
    send, headers, site_id, test_sessions = attendance_client
    with test_sessions() as db:
        policy = db.scalar(select(AttendancePolicy))
        policy.require_location = True
        db.commit()

    inaccurate = asyncio.run(
        send(
            {
                "site_id": str(site_id),
                "latitude": "37.422",
                "longitude": "-122.084",
                "accuracy_meters": "101",
            },
            headers,
        )
    )
    assert inaccurate.status_code == 422
    with test_sessions() as db:
        assert db.scalar(select(AttendanceRecord.id)) is None

    check_in = asyncio.run(
        send(
            {
                "site_id": str(site_id),
                "latitude": "37.422",
                "longitude": "-122.084",
                "accuracy_meters": "5",
            },
            headers,
        )
    )
    assert check_in.status_code == 201
    assert check_in.json()["location_verified"] is True
    assert check_in.json()["check_in_distance_meters"] == 0
    assert check_in.json()["gps_accuracy_meters"] == 5
    with test_sessions() as db:
        site = db.get(Site, site_id)
        assert site is not None
        assert site.geofence is not None
        assert (site.geofence.latitude, site.geofence.longitude, site.geofence.radius_meters) == (
            37.422,
            -122.084,
            150,
        )

    check_out = asyncio.run(
        send(
            {
                "latitude": "37.422",
                "longitude": "-122.084",
                "accuracy_meters": "4",
            },
            headers,
            "/api/attendance/check-out",
        )
    )
    assert check_out.status_code == 200, check_out.text
    assert check_out.json()["check_out_location_verified"] is True
    assert check_out.json()["check_out_distance_meters"] == 0
    assert check_out.json()["check_out_gps_accuracy_meters"] == 4
    with test_sessions() as db:
        verifications = db.scalars(
            select(LocationVerification).order_by(LocationVerification.action)
        ).all()
    assert [verification.action for verification in verifications] == ["check_in", "check_out"]
    assert all(verification.verified for verification in verifications)

    duplicate_check_out = asyncio.run(
        send(
            {
                "latitude": "37.422",
                "longitude": "-122.084",
                "accuracy_meters": "4",
            },
            headers,
            "/api/attendance/check-out",
        )
    )
    assert duplicate_check_out.status_code == 409


def test_check_in_and_check_out_require_face_liveness_and_geofenced_location(
    attendance_client,
    monkeypatch,
) -> None:
    import numpy as np
    from cryptography.fernet import Fernet

    from app.core.config import settings
    from app.models import FaceProfile
    from app.routers import attendance as attendance_router
    from app.services import face as face_service

    send, headers, site_id, test_sessions = attendance_client
    monkeypatch.setattr(settings, "face_encryption_key", Fernet.generate_key().decode("ascii"))
    monkeypatch.setattr(face_service, "_read_image", lambda _data: np.zeros((160, 160, 3), dtype=np.uint8))
    monkeypatch.setattr(face_service, "_real_single_face", lambda _image: None)
    monkeypatch.setattr(
        face_service,
        "_embedding",
        lambda _image: np.asarray([1.0, 0.0], dtype=np.float32),
    )
    with test_sessions() as db:
        user = db.scalar(select(User))
        policy = db.scalar(select(AttendancePolicy))
        assert user is not None
        assert policy is not None
        user.face_embedding = face_service.create_encrypted_embedding(b"enrollment frame")
        user.face_consent_at = datetime.now(timezone.utc)
        policy.require_face = True
        policy.require_location = True
        db.commit()
        assert db.get(FaceProfile, user.id) is not None

    monkeypatch.setattr(attendance_router, "verify_liveness_challenge", lambda _frames, _actions: None)

    async def submit_with_challenge(path: str, data: dict[str, str]):
        challenge = await send({}, headers, "/api/attendance/liveness/challenge")
        assert challenge.status_code == 200
        request_data = {
            **data,
            "challenge_id": challenge.json()["challenge_id"],
        }
        files = [("frames", ("frame.jpg", b"captured frame", "image/jpeg")) for _ in range(8)]
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            return await client.post(path, headers=headers, data=request_data, files=files)

    gps = {
        "latitude": "37.422",
        "longitude": "-122.084",
        "accuracy_meters": "5",
    }
    check_in = asyncio.run(
        submit_with_challenge(
            "/api/attendance/check-in",
            {"site_id": str(site_id), **gps},
        )
    )
    assert check_in.status_code == 201, check_in.text
    assert check_in.json()["face_verified"] is True
    assert check_in.json()["location_verified"] is True
    assert check_in.json()["face_distance"] == pytest.approx(0)
    assert check_in.json()["check_in_distance_meters"] == 0

    check_out = asyncio.run(submit_with_challenge("/api/attendance/check-out", gps))
    assert check_out.status_code == 200, check_out.text
    assert check_out.json()["face_verified"] is True
    assert check_out.json()["check_out_location_verified"] is True
    assert check_out.json()["check_out_distance_meters"] == 0

    async def get_history():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            return await client.get("/api/attendance/records", headers=headers)

    history = asyncio.run(get_history())
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["day_status"] in {"full_day", "half_day"}


def test_admin_can_configure_schedule_and_holidays(attendance_client) -> None:
    _, headers, _, test_sessions = attendance_client
    with test_sessions() as db:
        user = db.scalar(select(User))
        user.role = Role.ADMIN.value
        db.commit()

    async def request(method, path, **kwargs):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            return await client.request(method, path, headers=headers, **kwargs)

    policy_payload = {
        "require_face": False,
        "require_location": True,
        "face_distance_threshold": 0.3,
        "max_gps_accuracy_meters": 75,
        "timezone": "Asia/Kolkata",
        "office_start_time": "09:00",
        "office_closing_time": "17:00",
        "grace_period_minutes": 15,
        "minimum_working_hours": 8,
    }
    saved_policy = asyncio.run(request("PUT", "/api/admin/policy", json=policy_payload))
    assert saved_policy.status_code == 200
    assert saved_policy.json()["timezone"] == "Asia/Kolkata"
    assert saved_policy.json()["grace_period_minutes"] == 15

    invalid_policy = {**policy_payload, "timezone": "Not/A_Timezone"}
    assert asyncio.run(request("PUT", "/api/admin/policy", json=invalid_policy)).status_code == 422

    holiday_payload = {"holiday_date": "2099-12-25", "name": "Winter holiday"}
    holiday = asyncio.run(request("POST", "/api/admin/holidays", json=holiday_payload))
    assert holiday.status_code == 201
    assert holiday.json()["holiday_date"] == "2099-12-25"
    assert asyncio.run(request("POST", "/api/admin/holidays", json=holiday_payload)).status_code == 409

    listed = asyncio.run(request("GET", "/api/admin/holidays"))
    assert [item["id"] for item in listed.json()] == [holiday.json()["id"]]
    removed = asyncio.run(request("DELETE", f"/api/admin/holidays/{holiday.json()['id']}"))
    assert removed.status_code == 204

    today = datetime.now(timezone.utc).astimezone(ZoneInfo("Asia/Kolkata")).date()
    current_holiday = asyncio.run(
        request(
            "POST",
            "/api/admin/holidays",
            json={"holiday_date": today.isoformat(), "name": "Organization holiday"},
        )
    )
    assert current_holiday.status_code == 201
    monthly = asyncio.run(request("GET", "/api/attendance/monthly"))
    assert monthly.status_code == 200
    expected_workdays = sum(
        (date(today.year, today.month, day).weekday() < 5 and day != today.day)
        for day in range(1, today.day + 1)
    )
    assert monthly.json()["today"] == today.isoformat()
    assert monthly.json()["timezone"] == "Asia/Kolkata"
    assert monthly.json()["working_days_so_far"] == expected_workdays
    assert monthly.json()["absent_days"] == expected_workdays


def test_monthly_attendance_rate_uses_completed_workdays(attendance_client, monkeypatch) -> None:
    from app.routers import attendance as attendance_router

    _, headers, site_id, test_sessions = attendance_client
    today = date(2026, 11, 23)
    monkeypatch.setattr(attendance_router, "organization_today", lambda _policy: today)
    with test_sessions() as db:
        user = db.scalar(select(User))
        assert user is not None
        work_dates = (today - timedelta(days=3), today)
        db.add_all(
            [
                AttendanceRecord(
                    organization_id=user.organization_id,
                    user_id=user.id,
                    site_id=site_id,
                    work_date=work_date.isoformat(),
                    checked_in_at=datetime(
                        work_date.year,
                        work_date.month,
                        work_date.day,
                        9,
                        tzinfo=timezone.utc,
                    ),
                    checked_out_at=datetime(
                        work_date.year,
                        work_date.month,
                        work_date.day,
                        17,
                        tzinfo=timezone.utc,
                    ),
                )
                for work_date in work_dates
            ]
        )
        db.commit()

    async def get_monthly():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            return await client.get("/api/attendance/monthly", headers=headers)

    response = asyncio.run(get_monthly())
    assert response.status_code == 200
    expected_completed_days = sum(
        date(2026, 11, day).weekday() < 5
        for day in range(1, today.day)
    )
    assert response.json()["working_days_so_far"] == expected_completed_days
    assert response.json()["full_days"] == 2
    assert response.json()["attendance_percentage"] == round(100 / expected_completed_days, 1)
