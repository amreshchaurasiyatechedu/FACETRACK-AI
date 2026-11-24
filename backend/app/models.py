from datetime import date, datetime, time, timezone
from enum import Enum

from sqlalchemy import Boolean, CheckConstraint, Column, Date, DateTime, Float, ForeignKey, Index, Integer, LargeBinary, String, Table, Text, Time, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


site_department_assignments = Table(
    "site_department_assignments",
    Base.metadata,
    Column("site_id", ForeignKey("sites.id"), primary_key=True),
    Column("department_id", ForeignKey("departments.id"), primary_key=True),
)


class Role(str, Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    EMPLOYEE = "employee"
    STUDENT = "student"


class RoleDefinition(Base):
    __tablename__ = "roles"

    name: Mapped[str] = mapped_column(String(20), primary_key=True)
    display_name: Mapped[str] = mapped_column(String(40), unique=True)
    users: Mapped[list["User"]] = relationship(back_populates="role_definition")
    registration_invites: Mapped[list["RegistrationInvite"]] = relationship(
        back_populates="role_definition"
    )


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    users: Mapped[list["User"]] = relationship(back_populates="organization")
    departments: Mapped[list["Department"]] = relationship(back_populates="organization")
    sites: Mapped[list["Site"]] = relationship(back_populates="organization")
    attendance_policy: Mapped["AttendancePolicy | None"] = relationship(back_populates="organization")
    attendance_records: Mapped[list["AttendanceRecord"]] = relationship(back_populates="organization")
    attendance_holidays: Mapped[list["AttendanceHoliday"]] = relationship(back_populates="organization")
    correction_requests: Mapped[list["AttendanceCorrectionRequest"]] = relationship(back_populates="organization")
    audit_logs: Mapped[list["AuditLog"]] = relationship(back_populates="organization")
    registration_invites: Mapped[list["RegistrationInvite"]] = relationship(back_populates="organization")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (
        Index("uq_user_org_employee_number", "organization_id", "employee_number", unique=True),
        Index("uq_user_org_student_number", "organization_id", "student_number", unique=True),
        Index("ix_users_org_role_department", "organization_id", "role", "department_id"),
        Index("ix_users_org_active", "organization_id", "is_active"),
        CheckConstraint(
            "role IN ('admin', 'manager', 'employee', 'student')",
            name="ck_users_role",
        ),
        CheckConstraint(
            "(role = 'employee' AND student_number IS NULL) OR "
            "(role = 'student' AND employee_number IS NULL) OR "
            "(role IN ('admin', 'manager') AND employee_number IS NULL AND student_number IS NULL)",
            name="ck_users_role_identifier",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(160))
    password_hash: Mapped[str] = mapped_column(String(128))
    role: Mapped[str] = mapped_column(
        ForeignKey("roles.name", name="fk_users_role_roles"),
        default=Role.EMPLOYEE.value,
    )
    employee_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    student_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    organization: Mapped[Organization] = relationship(back_populates="users")
    role_definition: Mapped[RoleDefinition] = relationship(back_populates="users")
    department: Mapped["Department | None"] = relationship(back_populates="users", foreign_keys=[department_id])
    face_profile: Mapped["FaceProfile | None"] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        uselist=False,
    )
    student_profile: Mapped["StudentProfile | None"] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        uselist=False,
        lazy="selectin",
    )
    student_registration_request: Mapped["StudentRegistrationRequest | None"] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
        foreign_keys="StudentRegistrationRequest.user_id",
        uselist=False,
        lazy="selectin",
    )
    managed_departments: Mapped[list["Department"]] = relationship(
        back_populates="manager",
        foreign_keys="Department.manager_id",
    )
    auth_sessions: Mapped[list["AuthSession"]] = relationship(back_populates="user")
    login_events: Mapped[list["LoginEvent"]] = relationship(back_populates="user")
    password_reset_tokens: Mapped[list["PasswordResetToken"]] = relationship(back_populates="user")
    liveness_challenges: Mapped[list["LivenessChallenge"]] = relationship(back_populates="user")
    recognition_attempts: Mapped[list["RecognitionAttempt"]] = relationship(back_populates="user")
    attendance_records: Mapped[list["AttendanceRecord"]] = relationship(back_populates="user")
    attendance_correction_requests: Mapped[list["AttendanceCorrectionRequest"]] = relationship(
        back_populates="user",
        foreign_keys="AttendanceCorrectionRequest.user_id",
    )
    reviewed_correction_requests: Mapped[list["AttendanceCorrectionRequest"]] = relationship(
        back_populates="reviewer",
        foreign_keys="AttendanceCorrectionRequest.reviewer_id",
    )
    audit_logs: Mapped[list["AuditLog"]] = relationship(
        back_populates="actor",
        foreign_keys="AuditLog.actor_id",
    )
    location_verifications: Mapped[list["LocationVerification"]] = relationship(back_populates="user")
    notifications: Mapped[list["Notification"]] = relationship(back_populates="user")
    devices: Mapped[list["Device"]] = relationship(back_populates="user")

    @property
    def face_embedding(self) -> bytes | None:
        return self.face_profile.encrypted_embedding if self.face_profile is not None else None

    @face_embedding.setter
    def face_embedding(self, value: bytes | None) -> None:
        if value is None:
            self.face_profile = None
        elif self.face_profile is None:
            self.face_profile = FaceProfile(encrypted_embedding=value, consent_at=utcnow())
        else:
            self.face_profile.encrypted_embedding = value

    @property
    def face_consent_at(self) -> datetime | None:
        return self.face_profile.consent_at if self.face_profile is not None else None

    @face_consent_at.setter
    def face_consent_at(self, value: datetime | None) -> None:
        if self.face_profile is not None:
            self.face_profile.consent_at = value

    @property
    def phone_number(self) -> str | None:
        return self.student_profile.phone_number if self.student_profile else None

    @property
    def course(self) -> str | None:
        return self.student_profile.course if self.student_profile else None

    @property
    def class_division(self) -> str | None:
        return self.student_profile.class_division if self.student_profile else None

    @property
    def academic_year(self) -> str | None:
        return self.student_profile.academic_year if self.student_profile else None

    @property
    def registration_status(self) -> str:
        if self.student_registration_request is None:
            return "not_required"
        return self.student_registration_request.status

    @property
    def account_status(self) -> str:
        if self.is_active:
            return "active"
        if self.student_registration_request is not None:
            if self.student_registration_request.status == "pending":
                return "pending_approval"
            if self.student_registration_request.status == "rejected":
                return "rejected"
        return "inactive"


class FaceProfile(Base):
    __tablename__ = "face_profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    encrypted_embedding: Mapped[bytes] = mapped_column(LargeBinary)
    consent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    user: Mapped[User] = relationship(back_populates="face_profile")


class Department(Base):
    __tablename__ = "departments"
    __table_args__ = (UniqueConstraint("organization_id", "name", name="uq_department_org_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    manager_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", name="fk_department_manager_id", use_alter=True),
        nullable=True,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    organization: Mapped[Organization] = relationship(back_populates="departments")
    users: Mapped[list["User"]] = relationship(back_populates="department", foreign_keys="User.department_id")
    manager: Mapped["User | None"] = relationship(
        back_populates="managed_departments",
        foreign_keys=[manager_id],
    )
    sites: Mapped[list["Site"]] = relationship(
        secondary=site_department_assignments,
        back_populates="departments",
    )
    registration_invites: Mapped[list["RegistrationInvite"]] = relationship(back_populates="department")


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    __table_args__ = (
        Index("uq_auth_sessions_refresh_hash", "refresh_token_hash", unique=True),
        Index("ix_auth_sessions_user_active_expiry", "user_id", "revoked_at", "expires_at"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    refresh_token_hash: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    user: Mapped[User] = relationship(back_populates="auth_sessions")


class LoginEvent(Base):
    __tablename__ = "login_events"
    __table_args__ = (Index("ix_login_events_rate_window", "event_type", "success", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True, index=True)
    email: Mapped[str] = mapped_column(String(254), index=True)
    ip_address: Mapped[str] = mapped_column(String(64), index=True)
    user_agent: Mapped[str] = mapped_column(String(300), default="")
    event_type: Mapped[str] = mapped_column(String(32), default="login")
    success: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    user: Mapped[User | None] = relationship(back_populates="login_events")


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    user: Mapped[User] = relationship(back_populates="password_reset_tokens")


class RegistrationInvite(Base):
    __tablename__ = "registration_invites"
    __table_args__ = (
        Index("ix_registration_invites_org_email_expiry", "organization_id", "email", "expires_at", "used_at"),
        Index("ix_registration_invites_org_created", "organization_id", "created_at"),
        CheckConstraint(
            "role IN ('admin', 'manager', 'employee', 'student')",
            name="ck_registration_invites_role",
        ),
        CheckConstraint(
            "(role = 'employee' AND student_number IS NULL) OR "
            "(role = 'student' AND employee_number IS NULL) OR "
            "(role IN ('admin', 'manager') AND employee_number IS NULL AND student_number IS NULL)",
            name="ck_registration_invites_role_identifier",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    department_id: Mapped[int | None] = mapped_column(ForeignKey("departments.id"), nullable=True)
    email: Mapped[str] = mapped_column(String(254))
    role: Mapped[str] = mapped_column(
        ForeignKey("roles.name", name="fk_registration_invites_role_roles")
    )
    employee_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    student_number: Mapped[str | None] = mapped_column(String(64), nullable=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    organization: Mapped[Organization] = relationship(back_populates="registration_invites")
    department: Mapped[Department | None] = relationship(back_populates="registration_invites")
    role_definition: Mapped[RoleDefinition] = relationship(back_populates="registration_invites")


class StudentProfile(Base):
    __tablename__ = "student_profiles"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True)
    phone_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    course: Mapped[str | None] = mapped_column(String(120), nullable=True)
    class_division: Mapped[str | None] = mapped_column(String(80), nullable=True)
    academic_year: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
    user: Mapped[User] = relationship(back_populates="student_profile")


class StudentRegistrationRequest(Base):
    __tablename__ = "student_registration_requests"
    __table_args__ = (
        UniqueConstraint("user_id", name="uq_student_registration_user"),
        Index(
            "ix_student_registration_org_status_submitted",
            "organization_id",
            "status",
            "submitted_at",
        ),
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_student_registration_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    review_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    user: Mapped[User] = relationship(
        back_populates="student_registration_request",
        foreign_keys=[user_id],
    )
    reviewer: Mapped[User | None] = relationship(foreign_keys=[reviewer_id])


class LivenessChallenge(Base):
    __tablename__ = "liveness_challenges"

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    actions_json: Mapped[str] = mapped_column(Text)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    user: Mapped[User] = relationship(back_populates="liveness_challenges")


class RecognitionAttempt(Base):
    __tablename__ = "recognition_attempts"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    operation: Mapped[str] = mapped_column(String(24))
    success: Mapped[bool] = mapped_column(Boolean, default=False)
    reason: Mapped[str] = mapped_column(String(120), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    user: Mapped[User] = relationship(back_populates="recognition_attempts")


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(80))
    target_type: Mapped[str] = mapped_column(String(40))
    target_id: Mapped[str] = mapped_column(String(64))
    details: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    organization: Mapped[Organization] = relationship(back_populates="audit_logs")
    actor: Mapped[User | None] = relationship(back_populates="audit_logs", foreign_keys=[actor_id])


class AttendanceCorrectionRequest(Base):
    __tablename__ = "attendance_correction_requests"
    __table_args__ = (
        Index("ix_correction_org_status_created", "organization_id", "status", "created_at"),
        Index(
            "ix_manual_exception_user_date_status",
            "user_id",
            "request_type",
            "requested_work_date",
            "status",
        ),
        CheckConstraint("status IN ('pending', 'approved', 'rejected')", name="ck_correction_status"),
        CheckConstraint(
            "request_type IN ('correction', 'manual_exception')",
            name="ck_correction_request_type",
        ),
        CheckConstraint(
            "(request_type = 'correction' AND attendance_id IS NOT NULL) OR "
            "(request_type = 'manual_exception' AND requested_work_date IS NOT NULL "
            "AND requested_site_id IS NOT NULL AND requested_check_in IS NOT NULL)",
            name="ck_correction_request_shape",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    attendance_id: Mapped[int | None] = mapped_column(
        ForeignKey("attendance_records.id"), index=True, nullable=True
    )
    request_type: Mapped[str] = mapped_column(
        String(24), default="correction", server_default="correction"
    )
    reason: Mapped[str] = mapped_column(String(1000))
    requested_check_in: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    requested_check_out: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    requested_work_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    requested_site_id: Mapped[int | None] = mapped_column(
        ForeignKey("sites.id", name="fk_correction_requested_site"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(20), default="pending")
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    organization: Mapped[Organization] = relationship(back_populates="correction_requests")
    user: Mapped[User] = relationship(
        back_populates="attendance_correction_requests",
        foreign_keys=[user_id],
    )
    attendance: Mapped["AttendanceRecord"] = relationship(back_populates="correction_requests")
    reviewer: Mapped[User | None] = relationship(
        back_populates="reviewed_correction_requests",
        foreign_keys=[reviewer_id],
    )


class Site(Base):
    __tablename__ = "sites"

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    name: Mapped[str] = mapped_column(String(120))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    organization: Mapped[Organization] = relationship(back_populates="sites")
    geofence: Mapped["Geofence | None"] = relationship(
        back_populates="site",
        cascade="all, delete-orphan",
        uselist=False,
    )
    departments: Mapped[list["Department"]] = relationship(
        secondary=site_department_assignments,
        back_populates="sites",
    )
    attendance_records: Mapped[list["AttendanceRecord"]] = relationship(back_populates="site")
    location_verifications: Mapped[list["LocationVerification"]] = relationship(back_populates="site")

    @property
    def department_ids(self) -> list[int]:
        return [department.id for department in self.departments]

    def _ensure_geofence(self) -> "Geofence":
        if self.geofence is None:
            self.geofence = Geofence(latitude=0.0, longitude=0.0, radius_meters=150.0)
        return self.geofence

    def _required_geofence(self) -> "Geofence":
        if self.geofence is None:
            raise ValueError(f"Site {self.id!r} has no geofence")
        return self.geofence

    @property
    def latitude(self) -> float:
        return self._required_geofence().latitude

    @latitude.setter
    def latitude(self, value: float) -> None:
        self._ensure_geofence().latitude = value

    @property
    def longitude(self) -> float:
        return self._required_geofence().longitude

    @longitude.setter
    def longitude(self, value: float) -> None:
        self._ensure_geofence().longitude = value

    @property
    def radius_meters(self) -> float:
        return self._required_geofence().radius_meters

    @radius_meters.setter
    def radius_meters(self, value: float) -> None:
        self._ensure_geofence().radius_meters = value


class Geofence(Base):
    __tablename__ = "geofences"
    __table_args__ = (
        CheckConstraint("latitude >= -90 AND latitude <= 90", name="ck_geofences_latitude"),
        CheckConstraint("longitude >= -180 AND longitude <= 180", name="ck_geofences_longitude"),
        CheckConstraint("radius_meters > 0 AND radius_meters <= 5000", name="ck_geofences_radius"),
    )

    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"), primary_key=True)
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    radius_meters: Mapped[float] = mapped_column(Float, default=150)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    site: Mapped[Site] = relationship(back_populates="geofence")

class AttendancePolicy(Base):
    __tablename__ = "attendance_policies"
    __table_args__ = (
        CheckConstraint(
            "face_distance_threshold > 0 AND face_distance_threshold <= 1",
            name="ck_policy_face_threshold",
        ),
        CheckConstraint(
            "max_gps_accuracy_meters > 0",
            name="ck_policy_max_gps_accuracy",
        ),
        CheckConstraint(
            "grace_period_minutes >= 0",
            name="ck_policy_grace_period",
        ),
        CheckConstraint(
            "minimum_working_hours > 0 AND minimum_working_hours <= 24",
            name="ck_policy_minimum_working_hours",
        ),
        CheckConstraint(
            "office_closing_time > office_start_time",
            name="ck_policy_schedule_order",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), unique=True)
    require_face: Mapped[bool] = mapped_column(Boolean, default=True)
    require_location: Mapped[bool] = mapped_column(Boolean, default=True)
    face_distance_threshold: Mapped[float] = mapped_column(Float, default=0.30)
    max_gps_accuracy_meters: Mapped[float] = mapped_column(Float, default=100)
    timezone: Mapped[str] = mapped_column(String(64), default="UTC")
    office_start_time: Mapped[time] = mapped_column(Time, default=time(9, 0))
    office_closing_time: Mapped[time] = mapped_column(Time, default=time(17, 0))
    grace_period_minutes: Mapped[int] = mapped_column(Integer, default=10)
    minimum_working_hours: Mapped[float] = mapped_column(Float, default=8)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    organization: Mapped[Organization] = relationship(back_populates="attendance_policy")


class AttendanceHoliday(Base):
    __tablename__ = "attendance_holidays"
    __table_args__ = (
        UniqueConstraint("organization_id", "holiday_date", name="uq_attendance_holiday_org_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    holiday_date: Mapped[date] = mapped_column(Date)
    name: Mapped[str] = mapped_column(String(120))
    organization: Mapped[Organization] = relationship(back_populates="attendance_holidays")


class AttendanceRecord(Base):
    __tablename__ = "attendance_records"
    __table_args__ = (
        UniqueConstraint("user_id", "work_date", name="uq_attendance_user_work_date"),
        Index("ix_attendance_records_org_work_date", "organization_id", "work_date"),
        CheckConstraint(
            "record_source IN ('standard', 'manual_exception')",
            name="ck_attendance_record_source",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    organization_id: Mapped[int] = mapped_column(ForeignKey("organizations.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"))
    work_date: Mapped[str] = mapped_column(String(10), index=True)
    checked_in_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    checked_out_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    record_source: Mapped[str] = mapped_column(
        String(24), default="standard", server_default="standard"
    )
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    gps_accuracy_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    check_in_distance_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    face_distance: Mapped[float | None] = mapped_column(Float, nullable=True)
    face_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    location_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    check_out_latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    check_out_longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    check_out_gps_accuracy_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    check_out_distance_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    check_out_location_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    organization: Mapped[Organization] = relationship(back_populates="attendance_records")
    user: Mapped[User] = relationship(back_populates="attendance_records")
    site: Mapped[Site] = relationship(back_populates="attendance_records")
    correction_requests: Mapped[list[AttendanceCorrectionRequest]] = relationship(back_populates="attendance")
    location_verifications: Mapped[list["LocationVerification"]] = relationship(
        back_populates="attendance",
        cascade="all, delete-orphan",
    )


class LocationVerification(Base):
    __tablename__ = "location_verifications"
    __table_args__ = (
        UniqueConstraint("attendance_id", "action", name="uq_location_verification_attendance_action"),
        CheckConstraint("action IN ('check_in', 'check_out')", name="ck_location_verifications_action"),
        CheckConstraint(
            "latitude IS NULL OR (latitude >= -90 AND latitude <= 90)",
            name="ck_location_verifications_latitude",
        ),
        CheckConstraint(
            "longitude IS NULL OR (longitude >= -180 AND longitude <= 180)",
            name="ck_location_verifications_longitude",
        ),
        CheckConstraint(
            "accuracy_meters IS NULL OR accuracy_meters > 0",
            name="ck_location_verifications_accuracy",
        ),
        CheckConstraint(
            "distance_meters IS NULL OR distance_meters >= 0",
            name="ck_location_verifications_distance",
        ),
        CheckConstraint(
            "verified = 0 OR (latitude IS NOT NULL AND longitude IS NOT NULL "
            "AND accuracy_meters IS NOT NULL AND distance_meters IS NOT NULL)",
            name="ck_location_verifications_verified_data",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    attendance_id: Mapped[int] = mapped_column(ForeignKey("attendance_records.id"), index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    site_id: Mapped[int] = mapped_column(ForeignKey("sites.id"), index=True)
    action: Mapped[str] = mapped_column(String(16))
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    accuracy_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    distance_meters: Mapped[float | None] = mapped_column(Float, nullable=True)
    verified: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    attendance: Mapped[AttendanceRecord] = relationship(back_populates="location_verifications")
    user: Mapped[User] = relationship(back_populates="location_verifications")
    site: Mapped[Site] = relationship(back_populates="location_verifications")


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_user_read_created", "user_id", "read_at", "created_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    notification_type: Mapped[str] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(160))
    message: Mapped[str] = mapped_column(Text)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)
    user: Mapped[User] = relationship(back_populates="notifications")


class Device(Base):
    __tablename__ = "devices"
    __table_args__ = (
        UniqueConstraint("user_id", "device_identifier_hash", name="uq_devices_user_identifier_hash"),
        Index("ix_devices_user_revoked", "user_id", "revoked_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    device_identifier_hash: Mapped[str] = mapped_column(String(64))
    name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    user: Mapped[User] = relationship(back_populates="devices")
