import asyncio
from datetime import date, datetime, timedelta, timezone

import httpx
import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_session_tokens, hash_password, token_hash
from app.db import Base, get_db
from app.main import app
from app.models import (
    AuthSession,
    AttendanceRecord,
    AuditLog,
    Department,
    LoginEvent,
    Organization,
    RegistrationInvite,
    Role,
    RoleDefinition,
    Site,
    StudentProfile,
    StudentRegistrationRequest,
    User,
)


@pytest.fixture
def auth_client():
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
        db.add_all(
            [
                RoleDefinition(name=role.value, display_name=label)
                for role, label in (
                    (Role.ADMIN, "Administrator"),
                    (Role.MANAGER, "Manager"),
                    (Role.EMPLOYEE, "Employee"),
                    (Role.STUDENT, "Student"),
                )
            ]
        )
        organization = Organization(name="Auth test organization")
        db.add(organization)
        db.flush()
        department = Department(organization_id=organization.id, name="Engineering")
        other_department = Department(organization_id=organization.id, name="Operations")
        db.add_all([department, other_department])
        db.flush()
        admin = User(
            organization_id=organization.id,
            email="admin@example.com",
            full_name="Test Admin",
            password_hash=hash_password("admin-test-password"),
            role=Role.ADMIN.value,
        )
        manager = User(
            organization_id=organization.id,
            department_id=department.id,
            email="manager@example.com",
            full_name="Test Manager",
            password_hash=hash_password("manager-test-password"),
            role=Role.MANAGER.value,
        )
        first_member = User(
            organization_id=organization.id,
            department_id=department.id,
            email="first@example.com",
            full_name="First Member",
            password_hash=hash_password("member-test-password"),
            role=Role.EMPLOYEE.value,
        )
        other_member = User(
            organization_id=organization.id,
            department_id=other_department.id,
            email="other@example.com",
            full_name="Other Member",
            password_hash=hash_password("member-test-password"),
            role=Role.EMPLOYEE.value,
        )
        db.add_all([admin, manager, first_member, other_member])
        db.flush()
        department.manager_id = manager.id
        admin_tokens = create_session_tokens(db, admin.id)
        manager_tokens = create_session_tokens(db, manager.id)
        invite_raw = "test-invitation-token-that-is-long-enough"
        invite = RegistrationInvite(
            organization_id=organization.id,
            department_id=department.id,
            email="new@example.com",
            role=Role.STUDENT.value,
            student_number="STU-NEW",
            token_hash=token_hash(invite_raw),
            expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        )
        db.add(invite)
        db.commit()

    async def request(method, path, *, headers=None, json=None, data=None, files=None, params=None):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
        ) as client:
            return await client.request(
                method,
                path,
                headers=headers,
                json=json,
                data=data,
                files=files,
                params=params,
            )

    try:
        yield {
            "request": request,
            "admin": {"Authorization": f"Bearer {admin_tokens['access_token']}"},
            "manager": {"Authorization": f"Bearer {manager_tokens['access_token']}"},
            "admin_refresh": admin_tokens["refresh_token"],
            "manager_refresh": manager_tokens["refresh_token"],
            "invite": invite_raw,
            "sessions": test_sessions,
        }
    finally:
        app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()


def test_refresh_rotates_and_logout_revokes_session(auth_client) -> None:
    request = auth_client["request"]
    response = asyncio.run(
        request("POST", "/api/auth/refresh", json={"refresh_token": auth_client["admin_refresh"]})
    )
    assert response.status_code == 200
    rotated = response.json()

    reused = asyncio.run(
        request("POST", "/api/auth/refresh", json={"refresh_token": auth_client["admin_refresh"]})
    )
    assert reused.status_code == 401

    headers = {"Authorization": f"Bearer {rotated['access_token']}"}
    assert asyncio.run(request("GET", "/api/auth/me", headers=headers)).status_code == 200
    assert asyncio.run(request("POST", "/api/auth/logout", headers=headers)).status_code == 204
    assert asyncio.run(request("GET", "/api/auth/me", headers=headers)).status_code == 401


def test_versioned_api_routes_are_available_in_openapi(auth_client) -> None:
    request = auth_client["request"]
    versioned_me = asyncio.run(
        request("GET", "/api/v1/auth/me", headers=auth_client["admin"])
    )
    legacy_me = asyncio.run(
        request("GET", "/api/auth/me", headers=auth_client["admin"])
    )
    schema = asyncio.run(request("GET", "/openapi.json"))

    assert versioned_me.status_code == 200
    assert legacy_me.status_code == 200
    assert schema.status_code == 200
    assert "/api/v1/auth/login" in schema.json()["paths"]
    assert "/api/v1/attendance/check-in" in schema.json()["paths"]


def test_student_invitation_requires_approval_and_never_issues_tokens(auth_client) -> None:
    request = auth_client["request"]
    payload = {
        "invitation_token": auth_client["invite"],
        "email": "new@example.com",
        "full_name": "New Student",
        "student_number": "STU-NEW",
        "phone_number": "555-0101",
        "course": "Computer Science",
        "class_division": "B",
        "academic_year": "2025-2026",
        "password": "student-password-long-enough",
    }
    legacy_register = asyncio.run(
        request(
            "POST",
            "/api/auth/register",
            json={
                "invitation_token": payload["invitation_token"],
                "full_name": payload["full_name"],
                "password": payload["password"],
            },
        )
    )
    assert legacy_register.status_code == 409
    assert legacy_register.json()["detail"]["code"] == "STUDENT_REGISTRATION_REQUIRED"

    preview = asyncio.run(
        request(
            "POST",
            "/api/auth/student-registration/preview",
            json={"invitation_token": auth_client["invite"]},
        )
    )
    assert preview.status_code == 200
    assert preview.json()["email"] == "new@example.com"
    assert preview.json()["student_number"] == "STU-NEW"

    response = asyncio.run(
        request("POST", "/api/auth/student-registration", json=payload)
    )
    assert response.status_code == 202
    assert response.json()["status"] == "pending"

    pending_login = asyncio.run(
        request(
            "POST",
            "/api/auth/login",
            json={"email": payload["email"], "password": payload["password"]},
        )
    )
    assert pending_login.status_code == 403
    assert pending_login.json()["detail"]["code"] == "REGISTRATION_PENDING"

    duplicate = asyncio.run(
        request("POST", "/api/auth/student-registration", json=payload)
    )
    assert duplicate.status_code == 400
    with auth_client["sessions"]() as db:
        student = db.scalar(select(User).where(User.email == "new@example.com"))
        assert student.role == Role.STUDENT.value
        assert student.department_id is not None
        assert not student.is_active
        assert student.student_profile.course == "Computer Science"
        registration = db.scalar(
            select(StudentRegistrationRequest).where(
                StudentRegistrationRequest.user_id == student.id
            )
        )
        assert registration.status == "pending"


def test_admin_invitation_generation_validation_and_single_use_student_registration(auth_client) -> None:
    request = auth_client["request"]
    with auth_client["sessions"]() as db:
        department_id = db.scalar(select(Department.id).where(Department.name == "Engineering"))
        organization = db.scalar(select(Organization).where(Organization.name == "Auth test organization"))
        student = User(
            organization_id=organization.id,
            department_id=department_id,
            email="existing.student@example.com",
            full_name="Existing Student",
            password_hash=hash_password("existing-student-password"),
            role=Role.STUDENT.value,
            student_number="STU-EXISTING",
            is_active=True,
        )
        db.add(student)
        db.flush()
        student_tokens = create_session_tokens(db, student.id)
        db.commit()
        student_headers = {"Authorization": f"Bearer {student_tokens['access_token']}"}

    invite_payload = {
        "email": "managed.student@example.com",
        "role": "student",
        "department_id": department_id,
        "student_number": "STU-MANAGED",
        "expires_in_days": 3,
    }
    unauthorized = asyncio.run(
        request("POST", "/api/admin/invitations", json=invite_payload)
    )
    assert unauthorized.status_code == 401
    manager_denied = asyncio.run(
        request(
            "POST",
            "/api/admin/invitations",
            headers=auth_client["manager"],
            json=invite_payload,
        )
    )
    assert manager_denied.status_code == 403
    student_denied = asyncio.run(
        request(
            "POST",
            "/api/admin/invitations",
            headers=student_headers,
            json=invite_payload,
        )
    )
    assert student_denied.status_code == 403
    student_list_denied = asyncio.run(
        request("GET", "/api/admin/invitations", headers=student_headers)
    )
    assert student_list_denied.status_code == 403

    created = asyncio.run(
        request(
            "POST",
            "/api/admin/invitations",
            headers=auth_client["admin"],
            json=invite_payload,
        )
    )
    assert created.status_code == 201
    invitation = created.json()
    assert invitation["role"] == "student"
    assert invitation["expires_in_days"] == 3
    assert invitation["invitation_token"]
    with auth_client["sessions"]() as db:
        stored_invite = db.scalar(
            select(RegistrationInvite).where(
                RegistrationInvite.email == invite_payload["email"]
            )
        )
        assert stored_invite.organization_id == organization.id
        assert stored_invite.token_hash == token_hash(invitation["invitation_token"])
        assert stored_invite.token_hash != invitation["invitation_token"]
        invite_expiry = stored_invite.expires_at
        if invite_expiry.tzinfo is None:
            invite_expiry = invite_expiry.replace(tzinfo=timezone.utc)
        assert invite_expiry > datetime.now(timezone.utc) + timedelta(days=2)

    active_list = asyncio.run(
        request("GET", "/api/admin/invitations?status=active", headers=auth_client["admin"])
    )
    listed_invitation = next(item for item in active_list.json() if item["id"] == invitation["id"])
    assert listed_invitation["status"] == "active"
    assert "invitation_token" not in listed_invitation

    token_payload = {"invitation_token": invitation["invitation_token"]}
    validated = asyncio.run(request("POST", "/api/auth/invitations/validate", json=token_payload))
    assert validated.status_code == 200
    assert validated.json()["role"] == "student"
    assert validated.json()["email"] == invite_payload["email"]
    assert validated.json()["organization_name"] == organization.name

    registration_payload = {
        **token_payload,
        "email": invite_payload["email"],
        "student_number": invite_payload["student_number"],
        "full_name": "Managed Student",
        "phone_number": "555-0123",
        "course": "Computer Science",
        "class_division": "A",
        "academic_year": "2026-2027",
        "password": "managed-student-password",
    }
    mismatched = {
        **registration_payload,
        "student_number": "STU-WRONG",
    }
    assert asyncio.run(
        request("POST", "/api/auth/student-registration", json=mismatched)
    ).status_code == 422
    assert asyncio.run(request("POST", "/api/auth/invitations/validate", json=token_payload)).status_code == 200

    submitted = asyncio.run(
        request("POST", "/api/auth/student-registration", json=registration_payload)
    )
    assert submitted.status_code == 202
    assert submitted.json()["status"] == "pending"
    used_token = asyncio.run(
        request("POST", "/api/auth/invitations/validate", json=token_payload)
    )
    assert used_token.status_code == 400
    used_list = asyncio.run(
        request("GET", "/api/admin/invitations?status=used", headers=auth_client["admin"])
    )
    assert any(item["id"] == invitation["id"] and item["status"] == "used" for item in used_list.json())

    with auth_client["sessions"]() as db:
        stored_invite = db.get(RegistrationInvite, invitation["id"])
        registered_student = db.scalar(
            select(User).where(User.email == invite_payload["email"])
        )
        assert stored_invite.used_at is not None
        assert registered_student is not None
        assert registered_student.role == Role.STUDENT.value
        assert not registered_student.is_active


def test_revoked_and_expired_invitations_cannot_validate_or_register(auth_client) -> None:
    request = auth_client["request"]
    token_payloads = []
    invite_ids = []
    for suffix in ("revoked", "expired"):
        created = asyncio.run(
            request(
                "POST",
                "/api/admin/invitations",
                headers=auth_client["admin"],
                json={
                    "email": f"{suffix}.invite@example.com",
                    "role": "student",
                    "student_number": f"STU-{suffix.upper()}",
                    "expires_in_days": 2,
                },
            )
        )
        assert created.status_code == 201
        token_payloads.append({"invitation_token": created.json()["invitation_token"]})
        invite_ids.append(created.json()["id"])

    revoked = asyncio.run(
        request(
            "POST",
            f"/api/admin/invitations/{invite_ids[0]}/revoke",
            headers=auth_client["admin"],
        )
    )
    assert revoked.status_code == 200
    assert revoked.json()["status"] == "revoked"
    with auth_client["sessions"]() as db:
        expired_invite = db.get(RegistrationInvite, invite_ids[1])
        expired_invite.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()

    for payload in token_payloads:
        validation = asyncio.run(
            request("POST", "/api/auth/invitations/validate", json=payload)
        )
        registration = asyncio.run(
            request("POST", "/api/auth/student-registration/preview", json=payload)
        )
        assert validation.status_code == 400
        assert registration.status_code == 400

    expired_list = asyncio.run(
        request("GET", "/api/admin/invitations?status=expired", headers=auth_client["admin"])
    )
    revoked_list = asyncio.run(
        request("GET", "/api/admin/invitations?status=revoked", headers=auth_client["admin"])
    )
    assert any(item["id"] == invite_ids[1] for item in expired_list.json())
    assert any(item["id"] == invite_ids[0] for item in revoked_list.json())


def test_admin_approval_activates_student_and_allows_self_service_profile_updates(auth_client) -> None:
    request = auth_client["request"]
    registration_payload = {
        "invitation_token": auth_client["invite"],
        "email": "new@example.com",
        "full_name": "New Student",
        "student_number": "STU-NEW",
        "phone_number": "555-0101",
        "course": "Computer Science",
        "class_division": "B",
        "academic_year": "2025-2026",
        "password": "student-password-long-enough",
    }
    submitted = asyncio.run(
        request("POST", "/api/auth/student-registration", json=registration_payload)
    )
    assert submitted.status_code == 202

    pending = asyncio.run(
        request(
            "GET",
            "/api/admin/student-registrations",
            headers=auth_client["admin"],
        )
    )
    assert pending.status_code == 200
    assert len(pending.json()) == 1
    registration_id = pending.json()[0]["id"]
    with auth_client["sessions"]() as db:
        student_id = db.scalar(select(User.id).where(User.email == "new@example.com"))
    activation_bypass = asyncio.run(
        request(
            "PATCH",
            f"/api/admin/users/{student_id}/activation",
            headers=auth_client["admin"],
            json={"is_active": True},
        )
    )
    assert activation_bypass.status_code == 409

    manager_list = asyncio.run(
        request(
            "GET",
            "/api/admin/student-registrations",
            headers=auth_client["manager"],
        )
    )
    assert manager_list.status_code == 403
    manager_review = asyncio.run(
        request(
            "POST",
            f"/api/admin/student-registrations/{registration_id}/review",
            headers=auth_client["manager"],
            json={"approve": True},
        )
    )
    assert manager_review.status_code == 403

    approved = asyncio.run(
        request(
            "POST",
            f"/api/admin/student-registrations/{registration_id}/review",
            headers=auth_client["admin"],
            json={"approve": True},
        )
    )
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    login = asyncio.run(
        request(
            "POST",
            "/api/auth/login",
            json={
                "email": registration_payload["email"],
                "password": registration_payload["password"],
            },
        )
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    profile = asyncio.run(request("GET", "/api/auth/me", headers=headers))
    assert profile.status_code == 200
    assert profile.json()["account_status"] == "active"
    assert profile.json()["department_name"] == "Engineering"
    assert profile.json()["course"] == "Computer Science"

    updated = asyncio.run(
        request(
            "PUT",
            "/api/auth/profile",
            headers=headers,
            json={
                "full_name": "Updated Student",
                "phone_number": "555-0102",
                "course": "Applied Computing",
                "class_division": "C",
                "academic_year": "2026-2027",
                "role": "admin",
                "student_number": "STU-ESCALATE",
            },
        )
    )
    assert updated.status_code == 200
    assert updated.json()["role"] == "student"
    assert updated.json()["student_number"] == "STU-NEW"
    assert updated.json()["course"] == "Applied Computing"
    assert updated.json()["class_division"] == "C"

    already_reviewed = asyncio.run(
        request(
            "POST",
            f"/api/admin/student-registrations/{registration_id}/review",
            headers=auth_client["admin"],
            json={"approve": False},
        )
    )
    assert already_reviewed.status_code == 409


def test_rejected_student_application_cannot_sign_in(auth_client) -> None:
    request = auth_client["request"]
    invitation = asyncio.run(
        request(
            "POST",
            "/api/admin/invites",
            headers=auth_client["admin"],
            json={
                "email": "rejected@example.com",
                "role": "student",
                "student_number": "STU-REJECT",
            },
        )
    )
    assert invitation.status_code == 201
    registration_payload = {
        "invitation_token": invitation.json()["invitation_token"],
        "email": "rejected@example.com",
        "full_name": "Rejected Student",
        "student_number": "STU-REJECT",
        "phone_number": "555-0103",
        "course": "Mathematics",
        "class_division": "A",
        "academic_year": "2025-2026",
        "password": "student-password-long-enough",
    }
    assert asyncio.run(
        request("POST", "/api/auth/student-registration", json=registration_payload)
    ).status_code == 202
    pending = asyncio.run(
        request("GET", "/api/admin/student-registrations", headers=auth_client["admin"])
    )
    registration_id = next(
        row["id"] for row in pending.json() if row["email"] == "rejected@example.com"
    )
    rejected = asyncio.run(
        request(
            "POST",
            f"/api/admin/student-registrations/{registration_id}/review",
            headers=auth_client["admin"],
            json={"approve": False, "reason": "Enrollment details need correction."},
        )
    )
    assert rejected.status_code == 200
    assert rejected.json()["status"] == "rejected"

    login = asyncio.run(
        request(
            "POST",
            "/api/auth/login",
            json={
                "email": registration_payload["email"],
                "password": registration_payload["password"],
            },
        )
    )
    assert login.status_code == 403
    assert login.json()["detail"]["code"] == "REGISTRATION_REJECTED"


def test_login_issues_both_tokens_and_records_success_and_failure(auth_client) -> None:
    request = auth_client["request"]
    login = asyncio.run(
        request(
            "POST",
            "/api/auth/login",
            json={"email": "ADMIN@example.com", "password": "admin-test-password"},
        )
    )
    assert login.status_code == 200
    tokens = login.json()
    assert tokens["access_token"]
    assert tokens["refresh_token"]
    assert tokens["token_type"] == "bearer"

    profile = asyncio.run(
        request(
            "GET",
            "/api/auth/me",
            headers={"Authorization": f"Bearer {tokens['access_token']}"},
        )
    )
    assert profile.status_code == 200
    assert profile.json()["email"] == "admin@example.com"

    rejected = asyncio.run(
        request(
            "POST",
            "/api/auth/login",
            json={"email": "admin@example.com", "password": "incorrect-password"},
        )
    )
    assert rejected.status_code == 401
    with auth_client["sessions"]() as db:
        events = db.scalars(
            select(LoginEvent).where(LoginEvent.email == "admin@example.com", LoginEvent.event_type == "login")
        ).all()
        assert [event.success for event in events].count(True) == 1
        assert [event.success for event in events].count(False) == 1


def test_profile_validation_password_change_and_session_revocation(auth_client) -> None:
    request = auth_client["request"]
    with auth_client["sessions"]() as db:
        admin = db.scalar(select(User).where(User.email == "admin@example.com"))
        other_tokens = create_session_tokens(db, admin.id)
        db.commit()
        other_session_id = db.scalar(
            select(AuthSession.id).where(
                AuthSession.user_id == admin.id,
                AuthSession.refresh_token_hash == token_hash(other_tokens["refresh_token"]),
            )
        )

    blank_name = asyncio.run(
        request(
            "PUT",
            "/api/auth/profile",
            headers=auth_client["admin"],
            json={"full_name": "   "},
        )
    )
    assert blank_name.status_code == 422

    updated = asyncio.run(
        request(
            "PUT",
            "/api/auth/profile",
            headers=auth_client["admin"],
            json={"full_name": "  Updated Admin  "},
        )
    )
    assert updated.status_code == 200
    assert updated.json()["full_name"] == "Updated Admin"

    changed = asyncio.run(
        request(
            "PUT",
            "/api/auth/password",
            headers=auth_client["admin"],
            json={
                "current_password": "admin-test-password",
                "new_password": "new-admin-password-long",
            },
        )
    )
    assert changed.status_code == 204
    assert asyncio.run(
        request(
            "GET",
            "/api/auth/me",
            headers={"Authorization": f"Bearer {other_tokens['access_token']}"},
        )
    ).status_code == 401
    assert asyncio.run(
        request("GET", "/api/auth/me", headers=auth_client["admin"])
    ).status_code == 200

    sessions = asyncio.run(request("GET", "/api/auth/sessions", headers=auth_client["admin"]))
    assert sessions.status_code == 200
    assert all(session["id"] != other_session_id for session in sessions.json())
    login = asyncio.run(
        request(
            "POST",
            "/api/auth/login",
            json={"email": "admin@example.com", "password": "new-admin-password-long"},
        )
    )
    assert login.status_code == 200


def test_login_rate_limit_uses_configured_failure_threshold(auth_client, monkeypatch) -> None:
    from app.core.config import settings

    monkeypatch.setattr(settings, "login_rate_limit", 2)
    request = auth_client["request"]
    payload = {"email": "admin@example.com", "password": "not-the-right-password"}
    assert asyncio.run(request("POST", "/api/auth/login", json=payload)).status_code == 401
    assert asyncio.run(request("POST", "/api/auth/login", json=payload)).status_code == 401
    assert asyncio.run(request("POST", "/api/auth/login", json=payload)).status_code == 429


def test_settings_never_use_the_example_jwt_secret_in_production() -> None:
    from cryptography.fernet import Fernet
    from pydantic import ValidationError

    from app.core.config import Settings

    placeholder = "replace-with-at-least-32-random-characters"
    development = Settings(secret_key=placeholder)
    assert development.secret_key != placeholder
    with pytest.raises(ValidationError):
        Settings(
            environment="production",
            secret_key=placeholder,
            face_encryption_key=Fernet.generate_key().decode(),
        )


def test_seed_requires_a_non_placeholder_bootstrap_password(monkeypatch) -> None:
    from app.core.config import settings
    from scripts.seed import main

    monkeypatch.setattr(settings, "bootstrap_admin_password", "replace-with-a-password")
    with pytest.raises(RuntimeError, match="BOOTSTRAP_ADMIN_PASSWORD"):
        main()


def test_manager_user_listing_is_limited_to_assigned_department(auth_client) -> None:
    response = asyncio.run(
        auth_client["request"]("GET", "/api/admin/users", headers=auth_client["manager"])
    )
    assert response.status_code == 200
    emails = {user["email"] for user in response.json()}
    assert "first@example.com" in emails
    assert "other@example.com" not in emails
    assert "admin@example.com" not in emails

    forbidden = asyncio.run(
        auth_client["request"](
            "POST",
            "/api/admin/sites",
            headers=auth_client["manager"],
            json={"name": "Unauthorized", "latitude": 1, "longitude": 1, "radius_meters": 100},
        )
    )
    assert forbidden.status_code == 403


def test_employee_cannot_access_management_apis(auth_client) -> None:
    with auth_client["sessions"]() as db:
        employee = db.scalar(select(User).where(User.email == "first@example.com"))
        tokens = create_session_tokens(db, employee.id)
        db.commit()
    headers = {"Authorization": f"Bearer {tokens['access_token']}"}

    users = asyncio.run(auth_client["request"]("GET", "/api/admin/users", headers=headers))
    site_creation = asyncio.run(
        auth_client["request"](
            "POST",
            "/api/admin/sites",
            headers=headers,
            json={"name": "Unauthorized", "latitude": 1, "longitude": 1, "radius_meters": 100},
        )
    )
    assert users.status_code == 403
    assert site_creation.status_code == 403


def test_admin_can_manage_student_profiles_and_directory_filters(auth_client) -> None:
    request = auth_client["request"]
    student_payload = {
        "email": "new.student@example.com",
        "full_name": "New Student",
        "password": "student-password-long",
        "role": "student",
        "student_number": "STU-100",
    }
    created = asyncio.run(
        request("POST", "/api/admin/users", headers=auth_client["admin"], json=student_payload)
    )
    assert created.status_code == 201
    student = created.json()
    assert student["role"] == "student"
    assert student["student_number"] == "STU-100"

    duplicate_identifier = asyncio.run(
        request(
            "POST",
            "/api/admin/users",
            headers=auth_client["admin"],
            json={
                **student_payload,
                "email": "another.student@example.com",
                "full_name": "Another Student",
            },
        )
    )
    assert duplicate_identifier.status_code == 409

    updated = asyncio.run(
        request(
            "PUT",
            f"/api/admin/users/{student['id']}",
            headers=auth_client["admin"],
            json={
                "email": student_payload["email"],
                "full_name": "Updated Student",
                "role": "student",
                "student_number": "STU-101",
            },
        )
    )
    assert updated.status_code == 200
    assert updated.json()["student_number"] == "STU-101"

    deactivated = asyncio.run(
        request(
            "PATCH",
            f"/api/admin/users/{student['id']}/activation",
            headers=auth_client["admin"],
            json={"is_active": False},
        )
    )
    assert deactivated.status_code == 200

    filtered = asyncio.run(
        request(
            "GET",
            "/api/admin/users/directory",
            headers=auth_client["admin"],
            params={"role": "student", "active": False, "search": "STU-101"},
        )
    )
    assert filtered.status_code == 200
    assert filtered.json()["total"] == 1
    assert filtered.json()["items"][0]["id"] == student["id"]

    first_page = asyncio.run(
        request(
            "GET",
            "/api/admin/users/directory",
            headers=auth_client["admin"],
            params={"role": "employee", "limit": 1, "offset": 0},
        )
    )
    second_page = asyncio.run(
        request(
            "GET",
            "/api/admin/users/directory",
            headers=auth_client["admin"],
            params={"role": "employee", "limit": 1, "offset": 1},
        )
    )
    assert first_page.json()["total"] == 2
    assert len(first_page.json()["items"]) == len(second_page.json()["items"]) == 1
    assert first_page.json()["items"][0]["id"] != second_page.json()["items"][0]["id"]


def test_department_course_search_uses_live_organization_data(auth_client) -> None:
    request = auth_client["request"]
    with auth_client["sessions"]() as db:
        department = db.scalar(select(Department).where(Department.name == "Engineering"))
        organization = db.scalar(select(Organization).where(Organization.name == "Auth test organization"))
        student = User(
            organization_id=organization.id,
            department_id=department.id,
            email="course.search@example.com",
            full_name="Course Search Student",
            password_hash=hash_password("student-search-password"),
            role=Role.STUDENT.value,
            student_number="STU-SEARCH",
            is_active=True,
            student_profile=StudentProfile(course="Applied Biology"),
        )
        db.add(student)
        db.flush()
        student_tokens = create_session_tokens(db, student.id)
        db.commit()
        student_headers = {"Authorization": f"Bearer {student_tokens['access_token']}"}

    department_results = asyncio.run(
        request(
            "GET",
            "/api/admin/department-course-options",
            headers=auth_client["admin"],
            params={"search": "engin"},
        )
    )
    assert department_results.status_code == 200
    assert department_results.json()["departments"] == [{"id": department.id, "name": "Engineering"}]

    course_results = asyncio.run(
        request(
            "GET",
            "/api/admin/department-course-options",
            headers=student_headers,
            params={"search": "biology"},
        )
    )
    assert course_results.status_code == 200
    assert course_results.json()["courses"] == ["Applied Biology"]

    registration_results = asyncio.run(
        request(
            "POST",
            "/api/auth/student-registration/course-options",
            json={"invitation_token": auth_client["invite"]},
            params={"search": "BIOLOGY"},
        )
    )
    assert registration_results.status_code == 200
    assert registration_results.json() == ["Applied Biology"]

    directory_results = asyncio.run(
        request(
            "GET",
            "/api/admin/users/directory",
            headers=auth_client["admin"],
            params={"role": "student", "course": "applied biology"},
        )
    )
    assert directory_results.status_code == 200
    assert directory_results.json()["total"] == 1
    assert directory_results.json()["items"][0]["student_number"] == "STU-SEARCH"

    unauthorized = asyncio.run(
        request(
            "GET",
            "/api/admin/department-course-options",
            params={"search": "biology"},
        )
    )
    assert unauthorized.status_code == 401


def test_student_course_search_matches_complete_names_and_single_characters(auth_client) -> None:
    request = auth_client["request"]
    profile_courses = [
        "B.Sc Data Science",
        "B.Sc Computer Science",
        "B.Sc Applied Science",
        "B.Sc IT",
        "Finance and Banking",
    ]
    with auth_client["sessions"]() as db:
        organization = db.scalar(select(Organization).where(Organization.name == "Auth test organization"))
        engineering = db.scalar(select(Department).where(Department.name == "Engineering"))
        db.add(Department(organization_id=organization.id, name="B.Com Accounting and Finance"))
        for index, course in enumerate(profile_courses):
            db.add(
                User(
                    organization_id=organization.id,
                    department_id=engineering.id,
                    email=f"course-{index}@example.com",
                    full_name=f"Course Student {index}",
                    password_hash=hash_password("course-search-test-password"),
                    role=Role.STUDENT.value,
                    student_number=f"STU-COURSE-{index}",
                    is_active=index != 3,
                    student_profile=StudentProfile(course=course),
                )
            )
        db.commit()

    source_names = set(profile_courses) | {
        "B.Com Accounting and Finance",
        "Engineering",
        "Operations",
    }
    searches = [
        "A",
        "a",
        "Acc",
        "accounting",
        "Data",
        "Computer",
        "Science",
        "B.Com",
        "IT",
        "Finance",
        "  accounting  ",
        "Random text that does not exist",
    ]
    results_by_search = {}
    for search in searches:
        response = asyncio.run(
            request(
                "POST",
                "/api/auth/student-registration/course-options",
                json={"invitation_token": auth_client["invite"]},
                params={"search": search},
            )
        )
        assert response.status_code == 200
        results = response.json()
        normalized_search = search.strip().casefold()
        expected = {
            name for name in source_names
            if normalized_search and normalized_search in name.casefold()
        }
        assert set(results) == expected
        assert all(normalized_search in name.casefold() for name in results)
        results_by_search[search] = set(results)

    assert results_by_search["A"] == results_by_search["a"]
    assert results_by_search["Acc"] == {"B.Com Accounting and Finance"}
    assert results_by_search["accounting"] == {"B.Com Accounting and Finance"}
    assert results_by_search["Data"] == {"B.Sc Data Science"}
    assert results_by_search["Computer"] == {"B.Sc Computer Science"}
    assert results_by_search["Science"] == {
        "B.Sc Data Science",
        "B.Sc Computer Science",
        "B.Sc Applied Science",
    }
    assert results_by_search["B.Com"] == {"B.Com Accounting and Finance"}
    assert results_by_search["IT"] == {"B.Sc IT"}
    assert results_by_search["Finance"] == {
        "B.Com Accounting and Finance",
        "Finance and Banking",
    }
    assert results_by_search["Random text that does not exist"] == set()


def test_department_search_returns_all_partial_matches(auth_client) -> None:
    request = auth_client["request"]
    with auth_client["sessions"]() as db:
        organization = db.scalar(select(Organization).where(Organization.name == "Auth test organization"))
        db.add_all(
            Department(organization_id=organization.id, name=f"Accounting Program {index}")
            for index in range(12)
        )
        db.commit()

    response = asyncio.run(
        request(
            "GET",
            "/api/admin/department-course-options",
            headers=auth_client["admin"],
            params={"search": "  ACCOUNTING  "},
        )
    )
    assert response.status_code == 200
    names = [department["name"] for department in response.json()["departments"]]
    assert len(names) == 12
    assert all("accounting" in name.casefold() for name in names)


def test_student_soft_delete_is_admin_only_and_preserves_attendance(auth_client) -> None:
    request = auth_client["request"]
    with auth_client["sessions"]() as db:
        department = db.scalar(select(Department).where(Department.name == "Engineering"))
        organization = db.scalar(select(Organization).where(Organization.name == "Auth test organization"))
        student = User(
            organization_id=organization.id,
            department_id=department.id,
            email="student.delete@example.com",
            full_name="Student To Deactivate",
            password_hash=hash_password("student-delete-password"),
            role=Role.STUDENT.value,
            student_number="STU-DELETE",
            is_active=True,
            student_profile=StudentProfile(course="Physics"),
        )
        site = Site(organization_id=organization.id, name="Main Campus")
        db.add_all([student, site])
        db.flush()
        student.face_embedding = b"encrypted-test-template"
        attendance = AttendanceRecord(
            organization_id=organization.id,
            user_id=student.id,
            site_id=site.id,
            work_date="2026-03-14",
        )
        db.add(attendance)
        db.flush()
        attendance_id = attendance.id
        student_id = student.id
        student_tokens = create_session_tokens(db, student.id)
        employee = db.scalar(select(User).where(User.email == "first@example.com"))
        employee_tokens = create_session_tokens(db, employee.id)
        db.commit()

    student_headers = {"Authorization": f"Bearer {student_tokens['access_token']}"}
    employee_headers = {"Authorization": f"Bearer {employee_tokens['access_token']}"}
    for headers in (None, auth_client["manager"], employee_headers, student_headers):
        response = asyncio.run(
            request("DELETE", f"/api/admin/students/{student_id}", headers=headers)
        )
        assert response.status_code in (401, 403)

    deleted = asyncio.run(
        request(
            "DELETE",
            f"/api/admin/students/{student_id}",
            headers=auth_client["admin"],
        )
    )
    assert deleted.status_code == 200
    assert deleted.json() == {
        "id": student_id,
        "is_active": False,
        "face_enrolled": False,
    }

    with auth_client["sessions"]() as db:
        retained_student = db.get(User, student_id)
        assert retained_student is not None
        assert retained_student.is_active is False
        assert retained_student.face_profile is None
        assert db.get(AttendanceRecord, attendance_id) is not None
        student_sessions = list(db.scalars(select(AuthSession).where(AuthSession.user_id == student_id)))
        assert student_sessions and all(session.revoked_at is not None for session in student_sessions)
        audit = db.scalar(
            select(AuditLog).where(
                AuditLog.action == "student.soft_deleted",
                AuditLog.target_id == str(student_id),
            )
        )
        assert audit is not None


def test_admin_can_update_and_safely_delete_departments(auth_client) -> None:
    request = auth_client["request"]
    created = asyncio.run(
        request(
            "POST",
            "/api/admin/departments",
            headers=auth_client["admin"],
            json={"name": "  Research  "},
        )
    )
    assert created.status_code == 201
    department_id = created.json()["id"]
    assert created.json()["name"] == "Research"

    conflict = asyncio.run(
        request(
            "PATCH",
            f"/api/admin/departments/{department_id}",
            headers=auth_client["admin"],
            json={"name": "Engineering"},
        )
    )
    assert conflict.status_code == 409

    renamed = asyncio.run(
        request(
            "PATCH",
            f"/api/admin/departments/{department_id}",
            headers=auth_client["admin"],
            json={"name": "Research and Development"},
        )
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Research and Development"

    deleted = asyncio.run(
        request(
            "DELETE",
            f"/api/admin/departments/{department_id}",
            headers=auth_client["admin"],
        )
    )
    assert deleted.status_code == 204
    assert asyncio.run(
        request(
            "DELETE",
            "/api/admin/departments/1",
            headers=auth_client["admin"],
        )
    ).status_code == 409


def test_core_orm_relationships_connect_users_departments_and_sessions(auth_client) -> None:
    with auth_client["sessions"]() as db:
        employee = db.scalar(select(User).where(User.email == "first@example.com"))
        department = db.scalar(select(Department).where(Department.name == "Engineering"))
        manager = db.scalar(select(User).where(User.email == "manager@example.com"))

        assert employee.organization.name == "Auth test organization"
        assert employee.role_definition.name == Role.EMPLOYEE.value
        assert employee.department == department
        assert employee in department.users
        assert department.manager == manager
        assert department in manager.managed_departments
        assert manager.auth_sessions
        assert all(session.user_id == manager.id for session in manager.auth_sessions)
        assert department.created_at is not None
        assert department.updated_at is not None


def test_database_constraints_reject_unknown_roles_and_mismatched_identifiers(auth_client) -> None:
    with auth_client["sessions"]() as db:
        organization_id = db.scalar(select(Organization.id))
        db.add(
            User(
                organization_id=organization_id,
                email="invalid.role@example.com",
                full_name="Invalid Role",
                password_hash=hash_password("test-password"),
                role="superuser",
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()

        db.add(
            User(
                organization_id=organization_id,
                email="invalid.identifier@example.com",
                full_name="Invalid Identifier",
                password_hash=hash_password("test-password"),
                role=Role.EMPLOYEE.value,
                student_number="STU-INVALID",
            )
        )
        with pytest.raises(IntegrityError):
            db.flush()
        db.rollback()


def test_people_directory_returns_empty_page_for_no_matching_members(auth_client) -> None:
    response = asyncio.run(
        auth_client["request"](
            "GET",
            "/api/admin/users/directory",
            headers=auth_client["admin"],
            params={"role": "student"},
        )
    )

    assert response.status_code == 200
    assert response.json()["total"] == 0
    assert response.json()["items"] == []


def test_directory_search_update_and_history_respect_manager_scope(auth_client) -> None:
    request = auth_client["request"]
    sessions = auth_client["sessions"]
    with sessions() as db:
        first = db.scalar(select(User).where(User.email == "first@example.com"))
        other = db.scalar(select(User).where(User.email == "other@example.com"))
        first_id, other_id, department_id = first.id, other.id, first.department_id

    directory = asyncio.run(
        request(
            "GET",
            "/api/admin/users/directory",
            headers=auth_client["manager"],
            params={"search": "first", "limit": 1},
        )
    )
    assert directory.status_code == 200
    assert directory.json()["total"] == 1
    assert directory.json()["items"][0]["email"] == "first@example.com"

    updated = asyncio.run(
        request(
            "PUT",
            f"/api/admin/users/{first_id}",
            headers=auth_client["manager"],
            json={
                "email": "first@example.com",
                "full_name": "Updated Member",
                "role": "employee",
                "department_id": department_id,
                "employee_number": "EMP-42",
                "student_number": None,
            },
        )
    )
    assert updated.status_code == 200
    assert updated.json()["employee_number"] == "EMP-42"

    forbidden = asyncio.run(
        request(
            "GET",
            f"/api/admin/users/{other_id}/attendance",
            headers=auth_client["manager"],
        )
    )
    assert forbidden.status_code == 403


def test_csv_import_creates_single_use_invite_with_identifier(auth_client) -> None:
    request = auth_client["request"]
    with auth_client["sessions"]() as db:
        department_id = db.scalar(select(Department.id).where(Department.name == "Engineering"))
    content = (
        "email,full_name,role,department_id,employee_number\n"
        f"bulk@example.com,Bulk Member,employee,{department_id},EMP-BULK\n"
    )
    imported = asyncio.run(
        request(
            "POST",
            "/api/admin/users/import",
            headers=auth_client["admin"],
            files={"upload": ("users.csv", content.encode(), "text/csv")},
        )
    )
    assert imported.status_code == 201
    invitation = imported.json()["invitations"][0]
    assert invitation["email"] == "bulk@example.com"

    registered = asyncio.run(
        request(
            "POST",
            "/api/auth/register",
            json={
                "invitation_token": invitation["invitation_token"],
                "full_name": "Bulk Member",
                "password": "bulk-member-password",
            },
        )
    )
    assert registered.status_code == 201
    member_headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    profile = asyncio.run(request("GET", "/api/auth/me", headers=member_headers))
    assert profile.status_code == 200
    assert profile.json()["employee_number"] == "EMP-BULK"
    with auth_client["sessions"]() as db:
        member = db.scalar(select(User).where(User.email == "bulk@example.com"))
        assert member.employee_number == "EMP-BULK"
        assert member.department_id == department_id


def test_department_sites_enforce_attendance_scope_and_feed_dashboard(auth_client) -> None:
    from app.models import AttendancePolicy

    request = auth_client["request"]
    sessions = auth_client["sessions"]
    with sessions() as db:
        organization_id = db.scalar(select(Organization.id))
        engineering_id = db.scalar(select(Department.id).where(Department.name == "Engineering"))
        operations_id = db.scalar(select(Department.id).where(Department.name == "Operations"))
        member = db.scalar(select(User).where(User.email == "first@example.com"))
        member_tokens = create_session_tokens(db, member.id)
        db.add(
            AttendancePolicy(
                organization_id=organization_id,
                require_face=False,
                require_location=False,
            )
        )
        db.commit()
        member_headers = {"Authorization": f"Bearer {member_tokens['access_token']}"}

    engineering_site = asyncio.run(
        request(
            "POST",
            "/api/admin/sites",
            headers=auth_client["admin"],
            json={
                "name": "Engineering site",
                "latitude": 37.422,
                "longitude": -122.084,
                "radius_meters": 150,
                "department_ids": [engineering_id],
            },
        )
    )
    operations_site = asyncio.run(
        request(
            "POST",
            "/api/admin/sites",
            headers=auth_client["admin"],
            json={
                "name": "Operations site",
                "latitude": 37.422,
                "longitude": -122.084,
                "radius_meters": 150,
                "department_ids": [operations_id],
            },
        )
    )
    assert engineering_site.status_code == operations_site.status_code == 201

    visible_sites = asyncio.run(
        request("GET", "/api/admin/sites", headers=auth_client["manager"])
    )
    assert {site["name"] for site in visible_sites.json()} == {"Engineering site"}

    denied = asyncio.run(
        request(
            "POST",
            "/api/attendance/check-in",
            headers=member_headers,
            data={"site_id": operations_site.json()["id"]},
        )
    )
    assert denied.status_code == 403

    checked_in = asyncio.run(
        request(
            "POST",
            "/api/attendance/check-in",
            headers=member_headers,
            data={"site_id": engineering_site.json()["id"]},
        )
    )
    assert checked_in.status_code == 201

    edited = asyncio.run(
        request(
            "PATCH",
            f"/api/admin/sites/{engineering_site.json()['id']}",
            headers=auth_client["admin"],
            json={"name": "North Engineering", "radius_meters": 175},
        )
    )
    assert edited.status_code == 200
    assert edited.json()["radius_meters"] == 175

    reassigned = asyncio.run(
        request(
            "PATCH",
            f"/api/admin/sites/{engineering_site.json()['id']}",
            headers=auth_client["admin"],
            json={"department_ids": [operations_id]},
        )
    )
    assert reassigned.status_code == 200
    scoped_out = asyncio.run(
        request(
            "POST",
            "/api/attendance/check-in",
            headers=member_headers,
            data={"site_id": engineering_site.json()["id"]},
        )
    )
    assert scoped_out.status_code == 403

    dashboard = asyncio.run(
        request("GET", "/api/attendance/dashboard", headers=auth_client["manager"])
    )
    assert dashboard.status_code == 200
    assert dashboard.json()["total_users"] == 2
    assert dashboard.json()["employee_count"] == 1
    assert dashboard.json()["present_today"] == 1

    correction = asyncio.run(
        request(
            "POST",
            "/api/attendance/corrections",
            headers=member_headers,
            json={
                "attendance_id": checked_in.json()["id"],
                "reason": "Correct the recorded check-in time",
                "requested_check_in": checked_in.json()["checked_in_at"],
            },
        )
    )
    assert correction.status_code == 201
    correction_list = asyncio.run(
        request("GET", "/api/attendance/corrections", headers=auth_client["manager"])
    )
    assert correction_list.status_code == 200
    assert correction_list.json()[0]["full_name"] == "First Member"
    reviewed = asyncio.run(
        request(
            "POST",
            f"/api/attendance/corrections/{correction.json()['id']}/review",
            headers=auth_client["manager"],
            json={"approve": True},
        )
    )
    assert reviewed.status_code == 200
    assert reviewed.json()["status"] == "approved"
    yesterday = (date.fromisoformat(dashboard.json()["today"]) - timedelta(days=1)).isoformat()
    historical_range = asyncio.run(
        request(
            "GET",
            "/api/attendance/dashboard",
            headers=auth_client["manager"],
            params={"start_date": yesterday, "end_date": yesterday},
        )
    )
    assert historical_range.status_code == 200
    assert historical_range.json()["present_today"] == 1

    history = asyncio.run(
        request("GET", "/api/admin/location-verifications", headers=auth_client["admin"])
    )
    assert history.status_code == 200
    assert history.json()[0]["action"] == "check_in"

    daily = asyncio.run(
        request(
            "GET",
            "/api/attendance/reports",
            headers=auth_client["manager"],
            params={"report_type": "daily", "format": "csv"},
        )
    )
    assert daily.status_code == 200
    assert "period_start" in daily.text
    assert daily.headers["cache-control"] == "no-store"
    assert daily.headers["x-content-type-options"] == "nosniff"

    for file_format, expected_type in (
        ("xlsx", "spreadsheetml"),
        ("csv", "text/csv"),
        ("pdf", "application/pdf"),
    ):
        report = asyncio.run(
            request(
                "GET",
                "/api/attendance/reports",
                headers=auth_client["manager"],
                params={"report_type": "employee", "format": file_format},
            )
        )
        assert report.status_code == 200
        assert expected_type in report.headers["content-type"]
        if file_format == "xlsx":
            assert report.content.startswith(b"PK")
        elif file_format == "pdf":
            assert report.content.startswith(b"%PDF")

    for file_format, expected_type, signature in (
        ("xlsx", "spreadsheetml", b"PK"),
        ("csv", "text/csv", b"\xef\xbb\xbf"),
        ("pdf", "application/pdf", b"%PDF"),
    ):
        export = asyncio.run(
            request(
                "GET",
                "/api/attendance/export",
                headers=auth_client["manager"],
                params={"format": file_format},
            )
        )
        assert export.status_code == 200
        assert expected_type in export.headers["content-type"]
        assert export.content.startswith(signature)

    forbidden_location_report = asyncio.run(
        request(
            "GET",
            "/api/attendance/reports",
            headers=auth_client["manager"],
            params={"report_type": "location_verification", "format": "csv"},
        )
    )
    assert forbidden_location_report.status_code == 403


def test_report_exports_are_rate_limited(auth_client) -> None:
    from app.models import AttendancePolicy

    sessions = auth_client["sessions"]
    with sessions() as db:
        manager = db.scalar(select(User).where(User.email == "manager@example.com"))
        db.add(AttendancePolicy(organization_id=manager.organization_id))
        for _ in range(20):
            db.add(AuditLog(
                organization_id=manager.organization_id,
                actor_id=manager.id,
                action="attendance_report.exported",
                target_type="attendance_report",
                target_id="daily",
                details="",
            ))
        db.commit()

    limited = asyncio.run(
        auth_client["request"](
            "GET",
            "/api/attendance/reports",
            headers=auth_client["manager"],
            params={"report_type": "daily", "format": "csv"},
        )
    )
    assert limited.status_code == 429


def test_password_reset_revokes_existing_sessions(auth_client, monkeypatch) -> None:
    from app.core.config import settings
    from app.routers import auth as auth_router

    delivered = {}
    monkeypatch.setattr(settings, "smtp_host", "mail.example.test")
    monkeypatch.setattr(settings, "smtp_from_email", "no-reply@example.test")
    monkeypatch.setattr(
        auth_router,
        "send_password_reset_email",
        lambda email, token: delivered.update({"email": email, "token": token}),
    )
    request = auth_client["request"]
    response = asyncio.run(
        request(
            "POST",
            "/api/auth/password-reset/request",
            json={"email": "admin@example.com"},
        )
    )
    assert response.status_code == 202
    assert delivered["email"] == "admin@example.com"

    confirmed = asyncio.run(
        request(
            "POST",
            "/api/auth/password-reset/confirm",
            json={"token": delivered["token"], "new_password": "updated-admin-password"},
        )
    )
    assert confirmed.status_code == 204
    assert asyncio.run(
        request("GET", "/api/auth/me", headers=auth_client["admin"])
    ).status_code == 401
    login = asyncio.run(
        request(
            "POST",
            "/api/auth/login",
            json={"email": "admin@example.com", "password": "updated-admin-password"},
        )
    )
    assert login.status_code == 200


def test_account_deactivation_revokes_user_sessions(auth_client) -> None:
    request = auth_client["request"]
    sessions = auth_client["sessions"]
    with sessions() as db:
        manager = db.scalar(select(User).where(User.email == "manager@example.com"))
        manager_id = manager.id
    manager_headers = auth_client["manager"]
    assert asyncio.run(request("GET", "/api/auth/me", headers=manager_headers)).status_code == 200

    response = asyncio.run(
        request(
            "PATCH",
            f"/api/admin/users/{manager_id}/activation",
            headers=auth_client["admin"],
            json={"is_active": False},
        )
    )
    assert response.status_code == 200
    assert asyncio.run(request("GET", "/api/auth/me", headers=manager_headers)).status_code == 401


def test_face_enrollment_requires_consent_and_rejects_duplicate_profiles(
    auth_client, monkeypatch
) -> None:
    import cv2
    import numpy as np

    from app.models import FaceProfile, RecognitionAttempt
    from app.routers import attendance as attendance_router

    monkeypatch.setattr(
        attendance_router,
        "verify_liveness_challenge",
        lambda _frames, _actions, **_kwargs: None,
    )
    monkeypatch.setattr(
        attendance_router,
        "create_encrypted_embedding",
        lambda _image, **_kwargs: b"encrypted-profile",
    )
    monkeypatch.setattr(attendance_router, "encrypted_embedding_distance", lambda _first, _second: 0.1)
    ok, image = cv2.imencode(".jpg", np.full((160, 160, 3), 127, dtype=np.uint8))
    assert ok
    files = [("frames", ("frame.jpg", image.tobytes(), "image/jpeg")) for _ in range(8)]
    request = auth_client["request"]

    challenge = asyncio.run(
        request("POST", "/api/attendance/liveness/challenge", headers=auth_client["admin"])
    ).json()
    no_consent = asyncio.run(
        request(
            "POST",
            "/api/attendance/enroll",
            headers=auth_client["admin"],
            data={"challenge_id": challenge["challenge_id"], "consent": "false"},
            files=files,
        )
    )
    assert no_consent.status_code == 422
    assert no_consent.json()["detail"]["code"] == "BIOMETRIC_CONSENT_REQUIRED"
    enrollment = asyncio.run(
        request(
            "POST",
            "/api/attendance/enroll",
            headers=auth_client["admin"],
            data={"challenge_id": challenge["challenge_id"], "consent": "true"},
            files=files,
        )
    )
    assert enrollment.status_code == 200
    assert enrollment.json()["face_enrolled"] is True
    with auth_client["sessions"]() as db:
        admin = db.scalar(select(User).where(User.email == "admin@example.com"))
        assert admin is not None
        profile = db.get(FaceProfile, admin.id)
        assert profile is not None
        assert profile.encrypted_embedding == b"encrypted-profile"
        assert profile.consent_at is not None
    me = asyncio.run(request("GET", "/api/auth/me", headers=auth_client["admin"]))
    assert me.status_code == 200
    assert me.json()["face_enrolled"] is True
    assert "face_profile" not in me.json()
    assert "face_embedding" not in me.json()

    manager_challenge = asyncio.run(
        request("POST", "/api/attendance/liveness/challenge", headers=auth_client["manager"])
    ).json()
    duplicate = asyncio.run(
        request(
            "POST",
            "/api/attendance/enroll",
            headers=auth_client["manager"],
            data={"challenge_id": manager_challenge["challenge_id"], "consent": "true"},
            files=files,
        )
    )
    assert duplicate.status_code == 409
    assert duplicate.json()["detail"]["code"] == "FACE_PROFILE_ALREADY_IN_USE"
    manager_me = asyncio.run(
        request("GET", "/api/auth/me", headers=auth_client["manager"])
    )
    assert manager_me.status_code == 200
    assert manager_me.json()["face_enrolled"] is False
    with auth_client["sessions"]() as db:
        rejected = db.scalar(
            select(RecognitionAttempt).where(
                RecognitionAttempt.user_id.is_not(None),
                RecognitionAttempt.reason == "duplicate_profile",
            )
        )
        assert rejected is not None
    removed = asyncio.run(
        request("DELETE", "/api/attendance/face-profile", headers=auth_client["admin"])
    )
    assert removed.status_code == 204
    with auth_client["sessions"]() as db:
        admin = db.scalar(select(User).where(User.email == "admin@example.com"))
        assert admin is not None
        assert db.get(FaceProfile, admin.id) is None


def test_liveness_challenge_is_user_bound_expires_and_cannot_be_replayed(auth_client) -> None:
    from fastapi import HTTPException

    from app.models import LivenessChallenge
    from app.routers.attendance import _consume_challenge

    response = asyncio.run(
        auth_client["request"](
            "POST",
            "/api/attendance/liveness/challenge",
            headers=auth_client["admin"],
        )
    )
    assert response.status_code == 200
    challenge_id = response.json()["challenge_id"]

    with auth_client["sessions"]() as db:
        admin = db.scalar(select(User).where(User.email == "admin@example.com"))
        manager = db.scalar(select(User).where(User.email == "manager@example.com"))
        challenge = db.get(LivenessChallenge, challenge_id)
        assert admin is not None and manager is not None and challenge is not None
        with pytest.raises(HTTPException) as wrong_user:
            _consume_challenge(db, manager.id, challenge_id)
        assert wrong_user.value.status_code == 422

        challenge.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        db.commit()
        with pytest.raises(HTTPException) as expired:
            _consume_challenge(db, admin.id, challenge_id)
        assert expired.value.status_code == 422

        challenge.expires_at = datetime.now(timezone.utc) + timedelta(minutes=1)
        db.commit()
        actions = _consume_challenge(db, admin.id, challenge_id)
        assert set(actions) == {"blink", "turn_head"}
        with pytest.raises(HTTPException) as replayed:
            _consume_challenge(db, admin.id, challenge_id)
        assert replayed.value.status_code == 422
