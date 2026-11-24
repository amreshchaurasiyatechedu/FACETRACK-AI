from datetime import date, datetime, time
from typing import Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class RegisterRequest(BaseModel):
    invitation_token: str = Field(min_length=20, max_length=200)
    full_name: str = Field(min_length=1, max_length=160)
    password: str = Field(min_length=12, max_length=128)


class StudentRegistrationPreviewRequest(BaseModel):
    invitation_token: str = Field(min_length=20, max_length=200)


class StudentRegistrationPreviewResponse(BaseModel):
    email: EmailStr
    student_number: str
    organization_name: str
    department_name: str | None = None


class InvitationValidationResponse(BaseModel):
    email: EmailStr
    role: Literal["admin", "manager", "employee", "student"]
    student_number: str | None = None
    organization_name: str
    department_name: str | None = None
    expires_at: datetime


class StudentRegistrationSubmission(BaseModel):
    invitation_token: str = Field(min_length=20, max_length=200)
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=160)
    student_number: str = Field(min_length=1, max_length=64)
    phone_number: str = Field(min_length=1, max_length=32)
    course: str = Field(min_length=1, max_length=120)
    class_division: str = Field(min_length=1, max_length=80)
    academic_year: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=12, max_length=128)

    @field_validator(
        "full_name",
        "student_number",
        "phone_number",
        "course",
        "class_division",
        "academic_year",
    )
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field must not be blank")
        return normalized


class StudentRegistrationAccepted(BaseModel):
    status: Literal["pending"]
    message: str


class StudentRegistrationReview(BaseModel):
    approve: bool
    reason: str | None = Field(default=None, max_length=500)

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str | None) -> str | None:
        normalized = value.strip() if value is not None else None
        return normalized or None


class StudentRegistrationReviewItem(BaseModel):
    id: int
    email: EmailStr
    full_name: str
    student_number: str
    department_name: str | None = None
    phone_number: str | None = None
    course: str | None = None
    class_division: str | None = None
    academic_year: str | None = None
    status: Literal["pending", "approved", "rejected"]
    submitted_at: datetime


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class PasswordResetRequest(BaseModel):
    email: EmailStr


class PasswordResetConfirm(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=12, max_length=128)


class ProfileUpdate(BaseModel):
    full_name: str = Field(min_length=1, max_length=160)
    phone_number: str | None = Field(default=None, max_length=32)
    course: str | None = Field(default=None, max_length=120)
    class_division: str | None = Field(default=None, max_length=80)
    academic_year: str | None = Field(default=None, max_length=32)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("full_name must not be blank")
        return value

    @field_validator("phone_number", "course", "class_division", "academic_year")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return value.strip() or None


class PasswordChange(BaseModel):
    current_password: str = Field(min_length=8, max_length=128)
    new_password: str = Field(min_length=12, max_length=128)


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=160)
    password: str = Field(min_length=12, max_length=128)
    role: Literal["admin", "manager", "employee", "student"] = "employee"
    department_id: int | None = None
    employee_number: str | None = Field(default=None, min_length=1, max_length=64)
    student_number: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("full_name must not be blank")
        return value

    @field_validator("employee_number", "student_number")
    @classmethod
    def normalize_identifier(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def validate_role_identifier(self) -> "UserCreate":
        _validate_role_identifier(self.role, self.employee_number, self.student_number)
        return self


class UserUpdate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=160)
    role: Literal["admin", "manager", "employee", "student"]
    department_id: int | None = None
    employee_number: str | None = Field(default=None, min_length=1, max_length=64)
    student_number: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("full_name")
    @classmethod
    def normalize_full_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("full_name must not be blank")
        return value

    @field_validator("employee_number", "student_number")
    @classmethod
    def normalize_identifier(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def validate_role_identifier(self) -> "UserUpdate":
        _validate_role_identifier(self.role, self.employee_number, self.student_number)
        return self


class InviteCreate(BaseModel):
    email: EmailStr
    role: Literal["admin", "manager", "employee", "student"] = "employee"
    department_id: int | None = None
    employee_number: str | None = Field(default=None, min_length=1, max_length=64)
    student_number: str | None = Field(default=None, min_length=1, max_length=64)
    expires_in_days: int = Field(default=7, ge=1, le=90)

    @field_validator("employee_number", "student_number")
    @classmethod
    def normalize_identifier(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    @model_validator(mode="after")
    def validate_role_identifier(self) -> "InviteCreate":
        _validate_role_identifier(self.role, self.employee_number, self.student_number)
        if self.role == "student" and self.student_number is None:
            raise ValueError("student invitations require a student number")
        return self


def _validate_role_identifier(role: str, employee_number: str | None, student_number: str | None) -> None:
    if role == "employee" and student_number is not None:
        raise ValueError("employee accounts cannot have a student number")
    if role == "student" and employee_number is not None:
        raise ValueError("student accounts cannot have an employee number")
    if role in {"admin", "manager"} and (employee_number is not None or student_number is not None):
        raise ValueError("employee and student numbers are only valid for their matching roles")


class DepartmentCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value


class DepartmentUpdate(DepartmentCreate):
    pass


class DepartmentResponse(BaseModel):
    id: int
    name: str
    manager_id: int | None = None


class DepartmentAssign(BaseModel):
    manager_id: int | None = None


class AccountActivation(BaseModel):
    is_active: bool


class CorrectionCreate(BaseModel):
    attendance_id: int
    reason: str = Field(min_length=5, max_length=1000)
    requested_check_in: datetime | None = None
    requested_check_out: datetime | None = None


class ManualAttendanceExceptionCreate(BaseModel):
    requested_work_date: date
    requested_site_id: int = Field(gt=0)
    requested_check_in: datetime
    reason: str = Field(min_length=5, max_length=1000)


class CorrectionReview(BaseModel):
    approve: bool


class UserResponse(BaseModel):
    id: int
    email: EmailStr
    full_name: str
    role: str
    employee_number: str | None = None
    student_number: str | None = None
    is_active: bool
    face_enrolled: bool = False
    department_id: int | None = None
    department_name: str | None = None
    phone_number: str | None = None
    course: str | None = None
    class_division: str | None = None
    academic_year: str | None = None
    registration_status: str = "not_required"
    account_status: str = "active"
    model_config = ConfigDict(from_attributes=True)


class UserDirectoryPage(BaseModel):
    items: list[UserResponse]
    total: int
    offset: int
    limit: int


class SiteCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    radius_meters: float = Field(gt=0, le=5000, allow_inf_nan=False)
    department_ids: list[int] = Field(default_factory=list, max_length=100)


class SiteResponse(SiteCreate):
    id: int
    is_active: bool
    model_config = ConfigDict(from_attributes=True)


class SiteUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    latitude: float | None = Field(default=None, ge=-90, le=90, allow_inf_nan=False)
    longitude: float | None = Field(default=None, ge=-180, le=180, allow_inf_nan=False)
    radius_meters: float | None = Field(default=None, gt=0, le=5000, allow_inf_nan=False)
    department_ids: list[int] | None = Field(default=None, max_length=100)
    is_active: bool | None = None


class PolicyUpdate(BaseModel):
    require_face: bool
    require_location: bool
    face_distance_threshold: float = Field(gt=0, le=1)
    max_gps_accuracy_meters: float = Field(gt=0, le=1000, allow_inf_nan=False)
    timezone: str = Field(min_length=1, max_length=64)
    office_start_time: time
    office_closing_time: time
    grace_period_minutes: int = Field(ge=0, le=180)
    minimum_working_hours: float = Field(gt=0, le=24)

    @field_validator("timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as exc:
            raise ValueError("timezone must be a valid IANA time-zone name") from exc
        return value

    @model_validator(mode="after")
    def validate_schedule(self) -> "PolicyUpdate":
        if self.office_closing_time <= self.office_start_time:
            raise ValueError("office_closing_time must be after office_start_time")
        if self.minimum_working_hours > (
            datetime.combine(date.min, self.office_closing_time)
            - datetime.combine(date.min, self.office_start_time)
        ).total_seconds() / 3600:
            raise ValueError("minimum_working_hours cannot exceed the scheduled shift length")
        return self


class PolicyResponse(PolicyUpdate):
    model_config = ConfigDict(from_attributes=True)


class HolidayCreate(BaseModel):
    holiday_date: date
    name: str = Field(min_length=1, max_length=120)


class HolidayResponse(HolidayCreate):
    id: int
    model_config = ConfigDict(from_attributes=True)


class AttendanceResponse(BaseModel):
    id: int
    user_id: int
    site_id: int
    work_date: str
    checked_in_at: datetime
    checked_out_at: datetime | None = None
    record_source: str = "standard"
    latitude: float | None = None
    longitude: float | None = None
    gps_accuracy_meters: float | None = None
    face_verified: bool
    location_verified: bool
    face_distance: float | None
    check_in_distance_meters: float | None = None
    check_out_latitude: float | None = None
    check_out_longitude: float | None = None
    check_out_gps_accuracy_meters: float | None = None
    check_out_distance_meters: float | None = None
    check_out_location_verified: bool = False
    day_status: str = "incomplete"
    late_minutes: int = 0
    early_departure_minutes: int = 0
    worked_minutes: int | None = None
    full_name: str | None = None
    email: EmailStr | None = None
    site_name: str | None = None
    model_config = ConfigDict(from_attributes=True)
