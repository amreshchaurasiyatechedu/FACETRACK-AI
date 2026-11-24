import csv
import io
import logging
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_password, token_hash
from app.db import get_db
from app.dependencies import current_user, managed_department_ids, require_admin, require_manager
from app.models import (
    AttendancePolicy,
    AttendanceHoliday,
    AttendanceRecord,
    AuditLog,
    AuthSession,
    Department,
    LocationVerification,
    LoginEvent,
    Organization,
    RecognitionAttempt,
    RegistrationInvite,
    Role,
    Site,
    StudentProfile,
    StudentRegistrationRequest,
    site_department_assignments,
    User,
    utcnow,
)
from app.schemas import (
    AccountActivation,
    DepartmentAssign,
    DepartmentCreate,
    DepartmentResponse,
    DepartmentUpdate,
    InviteCreate,
    HolidayCreate,
    HolidayResponse,
    PolicyResponse,
    PolicyUpdate,
    SiteCreate,
    SiteResponse,
    SiteUpdate,
    StudentRegistrationReview,
    StudentRegistrationReviewItem,
    UserCreate,
    UserDirectoryPage,
    UserResponse,
    UserUpdate,
)
from app.services.attendance import attendance_metrics

router = APIRouter(prefix="/admin", tags=["organization management"])
logger = logging.getLogger(__name__)


def _audit(db: Session, actor: User, action: str, target_type: str, target_id: object, details: str = "") -> None:
    db.add(
        AuditLog(
            organization_id=actor.organization_id,
            actor_id=actor.id,
            action=action,
            target_type=target_type,
            target_id=str(target_id),
            details=details[:1000],
        )
    )


def _csv_cell(value: object) -> object:
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return f"'{value}"
    return value


def _set_site_departments(
    db: Session,
    site: Site,
    organization_id: int,
    department_ids: list[int],
) -> None:
    if len(department_ids) != len(set(department_ids)):
        raise HTTPException(status_code=422, detail="A department may only be assigned to a site once")
    departments = list(
        db.scalars(
            select(Department).where(
                Department.organization_id == organization_id,
                Department.id.in_(department_ids),
            )
        )
    ) if department_ids else []
    if len(departments) != len(department_ids):
        raise HTTPException(status_code=422, detail="Every assigned department must belong to your organization")
    site.departments = departments


def _directory_query(
    actor: User,
    db: Session,
    search: str | None,
    role: str | None,
    department_id: int | None,
    active: bool | None,
):
    query = select(User).where(User.organization_id == actor.organization_id)
    if search:
        term = f"%{search.strip()}%"
        query = query.where(or_(
            User.full_name.ilike(term),
            User.email.ilike(term),
            User.employee_number.ilike(term),
            User.student_number.ilike(term),
        ))
    if role:
        query = query.where(User.role == role)
    if department_id is not None:
        query = query.where(User.department_id == department_id)
    if active is not None:
        query = query.where(User.is_active.is_(active))
    if actor.role == Role.MANAGER.value:
        department_ids = managed_department_ids(db, actor)
        if not department_ids:
            query = query.where(False)
        else:
            query = query.where(User.department_id.in_(department_ids))
    return query


def _invite_conflict(
    db: Session,
    organization_id: int,
    email: str,
    employee_number: str | None,
    student_number: str | None,
) -> str | None:
    if db.scalar(select(User.id).where(User.email == email)):
        return "an account with this email already exists"
    now = utcnow()
    if db.scalar(select(RegistrationInvite.id).where(
        RegistrationInvite.organization_id == organization_id,
        RegistrationInvite.email == email,
        RegistrationInvite.used_at.is_(None),
        RegistrationInvite.revoked_at.is_(None),
        RegistrationInvite.expires_at > now,
    )):
        return "an active invitation already exists for this email"
    for field, identifier, label in (
        (User.employee_number, employee_number, "employee"),
        (User.student_number, student_number, "student"),
    ):
        if identifier is None:
            continue
        if db.scalar(select(User.id).where(
            User.organization_id == organization_id,
            field == identifier,
        )):
            return f"{label} number is already assigned to an account"
        invite_field = (
            RegistrationInvite.employee_number
            if label == "employee"
            else RegistrationInvite.student_number
        )
        if db.scalar(select(RegistrationInvite.id).where(
            RegistrationInvite.organization_id == organization_id,
            invite_field == identifier,
            RegistrationInvite.used_at.is_(None),
            RegistrationInvite.revoked_at.is_(None),
            RegistrationInvite.expires_at > now,
        )):
            return f"{label} number is already assigned to an active invitation"
    return None


def _student_registration_item(
    registration: StudentRegistrationRequest,
    user: User,
    department: Department | None,
    profile: StudentProfile | None,
) -> dict[str, object]:
    return {
        "id": registration.id,
        "email": user.email,
        "full_name": user.full_name,
        "student_number": user.student_number or "",
        "department_name": department.name if department is not None else None,
        "phone_number": profile.phone_number if profile is not None else None,
        "course": profile.course if profile is not None else None,
        "class_division": profile.class_division if profile is not None else None,
        "academic_year": profile.academic_year if profile is not None else None,
        "status": registration.status,
        "submitted_at": registration.submitted_at,
    }


@router.get(
    "/student-registrations",
    response_model=list[StudentRegistrationReviewItem],
)
def student_registrations(
    registration_status: Literal["pending", "approved", "rejected"] = Query(
        default="pending",
        alias="status",
    ),
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rows = db.execute(
        select(StudentRegistrationRequest, User, Department, StudentProfile)
        .join(User, User.id == StudentRegistrationRequest.user_id)
        .outerjoin(Department, Department.id == User.department_id)
        .outerjoin(StudentProfile, StudentProfile.user_id == User.id)
        .where(
            StudentRegistrationRequest.organization_id == actor.organization_id,
            StudentRegistrationRequest.status == registration_status,
        )
        .order_by(StudentRegistrationRequest.submitted_at, StudentRegistrationRequest.id)
    ).all()
    return [
        _student_registration_item(registration, user, department, profile)
        for registration, user, department, profile in rows
    ]


@router.post(
    "/student-registrations/{registration_id}/review",
    response_model=StudentRegistrationReviewItem,
)
def review_student_registration(
    registration_id: int,
    payload: StudentRegistrationReview,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    registration = db.scalar(
        select(StudentRegistrationRequest)
        .where(
            StudentRegistrationRequest.id == registration_id,
            StudentRegistrationRequest.organization_id == actor.organization_id,
        )
        .with_for_update()
    )
    if registration is None:
        raise HTTPException(status_code=404, detail="Student registration request not found")
    if registration.status != "pending":
        raise HTTPException(status_code=409, detail="This student registration request was already reviewed")

    registration.status = "approved" if payload.approve else "rejected"
    registration.reviewed_at = utcnow()
    registration.reviewer_id = actor.id
    registration.review_reason = payload.reason
    registration.user.is_active = payload.approve
    _audit(
        db,
        actor,
        f"student.registration_{registration.status}",
        "user",
        registration.user_id,
        f"status={registration.status}",
    )
    db.commit()
    profile = registration.user.student_profile
    return _student_registration_item(
        registration,
        registration.user,
        registration.user.department,
        profile,
    )


@router.get("/users", response_model=list[UserResponse])
def list_users(user: User = Depends(require_manager), db: Session = Depends(get_db)) -> list[User]:
    query = select(User).where(User.organization_id == user.organization_id)
    if user.role == Role.MANAGER.value:
        department_ids = managed_department_ids(db, user)
        if not department_ids:
            return []
        query = query.where(User.department_id.in_(department_ids))
    return list(db.scalars(query.order_by(User.full_name)))


@router.get("/users/directory", response_model=UserDirectoryPage)
def user_directory(
    search: str | None = Query(default=None, max_length=160),
    role: str | None = Query(default=None, pattern="^(admin|manager|employee|student)$"),
    department_id: int | None = None,
    course: str | None = Query(default=None, max_length=120),
    active: bool | None = None,
    sort_by: str = Query(default="full_name", pattern="^(full_name|email|role|created_at)$"),
    descending: bool = False,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    actor: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> UserDirectoryPage:
    request_started = time.perf_counter()
    query = _directory_query(actor, db, search, role, department_id, active)
    if course and course.strip():
        query = query.join(StudentProfile, StudentProfile.user_id == User.id).where(
            func.lower(StudentProfile.course) == course.strip().lower()
        )
    count_started = time.perf_counter()
    total = db.scalar(select(func.count()).select_from(query.order_by(None).subquery())) or 0
    count_query_ms = (time.perf_counter() - count_started) * 1000
    ordering = getattr(User, sort_by).desc() if descending else getattr(User, sort_by).asc()
    page_started = time.perf_counter()
    people = list(db.scalars(query.order_by(ordering, User.id).offset(offset).limit(limit)))
    page_query_ms = (time.perf_counter() - page_started) * 1000
    result = UserDirectoryPage(
        items=[UserResponse.model_validate(person) for person in people],
        total=total,
        offset=offset,
        limit=limit,
    )
    logger.info(
        "people_directory_loaded actor_role=%s total=%d page_count=%d "
        "count_query_ms=%.1f page_query_ms=%.1f total_ms=%.1f",
        actor.role,
        total,
        len(people),
        count_query_ms,
        page_query_ms,
        (time.perf_counter() - request_started) * 1000,
    )
    return result


@router.get("/users/export.csv")
def export_users(
    search: str | None = Query(default=None, max_length=160),
    role: str | None = Query(default=None, pattern="^(admin|manager|employee|student)$"),
    department_id: int | None = None,
    active: bool | None = None,
    actor: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    people = db.scalars(
        _directory_query(actor, db, search, role, department_id, active).order_by(User.full_name, User.id)
    )
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(["email", "full_name", "role", "department_id", "employee_number", "student_number", "is_active"])
    for person in people:
        writer.writerow([
            _csv_cell(person.email),
            _csv_cell(person.full_name),
            _csv_cell(person.role),
            _csv_cell(str(person.department_id) if person.department_id is not None else ""),
            _csv_cell(person.employee_number or ""),
            _csv_cell(person.student_number or ""),
            _csv_cell(str(person.is_active)),
        ])
    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="facetrack-users.csv"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/users/import", status_code=status.HTTP_201_CREATED)
async def import_user_invites(
    upload: UploadFile = File(...),
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    content = await upload.read(2_000_001)
    if len(content) > 2_000_000:
        raise HTTPException(status_code=413, detail="CSV file exceeds the 2 MB upload limit")
    try:
        text = content.decode("utf-8-sig")
        reader = csv.DictReader(io.StringIO(text))
        required = {"email", "role"}
        if not reader.fieldnames or not required.issubset({name.strip().lower() for name in reader.fieldnames}):
            raise HTTPException(status_code=422, detail="CSV headers must include email and role")
        rows = list(reader)
    except UnicodeDecodeError as exc:
        raise HTTPException(status_code=422, detail="CSV file must use UTF-8 encoding") from exc
    if not rows or len(rows) > 1000:
        raise HTTPException(status_code=422, detail="CSV must contain between 1 and 1000 invitations")

    fieldnames = {name.strip().lower() for name in (reader.fieldnames or [])}
    pending: list[tuple[RegistrationInvite, str]] = []
    errors: list[str] = []
    seen_emails: set[str] = set()
    seen_employee_numbers: set[str] = set()
    seen_student_numbers: set[str] = set()
    now = utcnow()
    for line, row in enumerate(rows, start=2):
        normalized = {(key or "").strip().lower(): (value or "").strip() for key, value in row.items()}
        email = normalized.get("email", "").lower()
        if not email or email in seen_emails:
            errors.append(f"Line {line}: email is missing or duplicated")
            continue
        seen_emails.add(email)
        try:
            role = normalized.get("role", "")
            if role not in {item.value for item in Role}:
                raise ValueError("role must be admin, manager, employee, or student")
            department_id = int(normalized["department_id"]) if normalized.get("department_id") else None
            employee_number = normalized.get("employee_number") or None
            student_number = normalized.get("student_number") or None
            if employee_number and employee_number in seen_employee_numbers:
                raise ValueError("employee number is duplicated in this CSV")
            if student_number and student_number in seen_student_numbers:
                raise ValueError("student number is duplicated in this CSV")
            if role == Role.EMPLOYEE.value and student_number:
                raise ValueError("employee invitations cannot include a student number")
            if role == Role.STUDENT.value and employee_number:
                raise ValueError("student invitations cannot include an employee number")
            if role in {Role.ADMIN.value, Role.MANAGER.value} and (employee_number or student_number):
                raise ValueError("admin and manager invitations cannot include employee/student numbers")
            if len(employee_number or "") > 64 or len(student_number or "") > 64:
                raise ValueError("employee/student numbers may not exceed 64 characters")
            if "full_name" not in fieldnames or not normalized.get("full_name"):
                raise ValueError("full_name is required")
            if len(normalized["full_name"]) > 160:
                raise ValueError("full_name may not exceed 160 characters")
            validated = InviteCreate.model_validate({
                "email": email,
                "role": role,
                "department_id": department_id,
                "employee_number": employee_number,
                "student_number": student_number,
            })
            email = str(validated.email).lower()
            if department_id is not None and not db.scalar(
                select(Department.id).where(
                    Department.id == department_id,
                    Department.organization_id == actor.organization_id,
                )
            ):
                raise ValueError("department_id is not in your organization")
            conflict = _invite_conflict(
                db,
                actor.organization_id,
                email,
                employee_number,
                student_number,
            )
            if conflict:
                raise ValueError(conflict)
            raw_token = secrets.token_urlsafe(32)
            pending.append((
                RegistrationInvite(
                    organization_id=actor.organization_id,
                    department_id=department_id,
                    email=email,
                    role=role,
                    employee_number=employee_number,
                    student_number=student_number,
                    token_hash=token_hash(raw_token),
                    expires_at=now + timedelta(days=validated.expires_in_days),
                ),
                raw_token,
            ))
            if employee_number:
                seen_employee_numbers.add(employee_number)
            if student_number:
                seen_student_numbers.add(student_number)
        except (ValueError, KeyError) as exc:
            errors.append(f"Line {line}: {exc}")
    if errors:
        raise HTTPException(status_code=422, detail={"message": "CSV contains invalid rows", "errors": errors[:100]})
    for invite, _ in pending:
        db.add(invite)
    try:
        db.flush()
        for invite, _ in pending:
            _audit(db, actor, "invite.created", "invite", invite.id, f"role={invite.role}; source=csv")
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="One or more invitations conflict with existing organization data") from exc
    return {
        "count": len(pending),
        "invitations": [
            {"email": invite.email, "invitation_token": raw_token, "expires_at": invite.expires_at}
            for invite, raw_token in pending
        ],
    }


@router.post("/users", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate, actor: User = Depends(require_manager), db: Session = Depends(get_db)
) -> User:
    if actor.role == Role.MANAGER.value and payload.role != Role.EMPLOYEE.value:
        raise HTTPException(status_code=403, detail="Managers may only create employee accounts")
    if actor.role == Role.MANAGER.value:
        department_ids = managed_department_ids(db, actor)
        if payload.department_id not in department_ids:
            raise HTTPException(status_code=403, detail="You may only manage employees in your assigned departments")
    if payload.department_id is not None:
        department = db.get(Department, payload.department_id)
        if department is None or department.organization_id != actor.organization_id:
            raise HTTPException(status_code=404, detail="Department not found in your organization")
    user = User(
        organization_id=actor.organization_id,
        department_id=payload.department_id,
        email=payload.email.lower(),
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role=payload.role,
        employee_number=payload.employee_number,
        student_number=payload.student_number,
    )
    db.add(user)
    try:
        db.flush()
        _audit(db, actor, "user.created", "user", user.id, f"role={user.role}")
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email or employee/student number is already in use") from exc
    db.refresh(user)
    return user


@router.post("/invites", status_code=status.HTTP_201_CREATED)
def create_invite(
    payload: InviteCreate,
    actor: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if actor.role == Role.MANAGER.value:
        if payload.role != Role.EMPLOYEE.value or payload.department_id not in managed_department_ids(db, actor):
            raise HTTPException(status_code=403, detail="Managers may invite employees only to assigned departments")
    if payload.department_id is not None:
        department = db.get(Department, payload.department_id)
        if department is None or department.organization_id != actor.organization_id:
            raise HTTPException(status_code=404, detail="Department not found in your organization")
    email = str(payload.email).lower()
    conflict = _invite_conflict(
        db,
        actor.organization_id,
        email,
        payload.employee_number,
        payload.student_number,
    )
    if conflict:
        raise HTTPException(status_code=409, detail=conflict)
    raw_token = secrets.token_urlsafe(32)
    invite = RegistrationInvite(
        organization_id=actor.organization_id,
        department_id=payload.department_id,
        email=email,
        role=payload.role,
        employee_number=payload.employee_number,
        student_number=payload.student_number,
        token_hash=token_hash(raw_token),
        expires_at=utcnow() + timedelta(days=payload.expires_in_days),
    )
    db.add(invite)
    try:
        db.flush()
        _audit(db, actor, "invite.created", "invite", invite.id, f"role={invite.role}")
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email or employee/student number is already assigned") from exc
    return {
        "invitation_token": raw_token,
        "email": email,
        "expires_at": invite.expires_at,
        "expires_in_days": payload.expires_in_days,
    }


def _invitation_status(invite: RegistrationInvite, now: datetime) -> str:
    if invite.used_at is not None:
        return "used"
    if invite.revoked_at is not None:
        return "revoked"
    expires_at = invite.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        return "expired"
    return "active"


@router.post("/invitations", status_code=status.HTTP_201_CREATED)
def create_managed_invitation(
    payload: InviteCreate,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if payload.department_id is not None:
        department = db.get(Department, payload.department_id)
        if department is None or department.organization_id != actor.organization_id:
            raise HTTPException(status_code=404, detail="Department not found in your organization")

    email = str(payload.email).lower()
    conflict = _invite_conflict(
        db,
        actor.organization_id,
        email,
        payload.employee_number,
        payload.student_number,
    )
    if conflict:
        raise HTTPException(status_code=409, detail=conflict)

    raw_token = secrets.token_urlsafe(32)
    now = utcnow()
    invite = RegistrationInvite(
        organization_id=actor.organization_id,
        department_id=payload.department_id,
        email=email,
        role=payload.role,
        employee_number=payload.employee_number,
        student_number=payload.student_number,
        token_hash=token_hash(raw_token),
        expires_at=now + timedelta(days=payload.expires_in_days),
    )
    db.add(invite)
    try:
        db.flush()
        _audit(
            db,
            actor,
            "invite.created",
            "invite",
            invite.id,
            f"role={invite.role}; expires_in_days={payload.expires_in_days}",
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email or employee/student number is already assigned") from exc
    return {
        "id": invite.id,
        "invitation_token": raw_token,
        "email": email,
        "role": invite.role,
        "expires_at": invite.expires_at,
        "expires_in_days": payload.expires_in_days,
    }


@router.get("/invitations")
def list_managed_invitations(
    status_filter: Literal["all", "active", "used", "expired", "revoked"] = Query(
        default="all", alias="status"
    ),
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    now = utcnow()
    query = (
        select(RegistrationInvite, Department.name)
        .outerjoin(Department, Department.id == RegistrationInvite.department_id)
        .where(RegistrationInvite.organization_id == actor.organization_id)
    )
    if status_filter == "active":
        query = query.where(
            RegistrationInvite.used_at.is_(None),
            RegistrationInvite.revoked_at.is_(None),
            RegistrationInvite.expires_at > now,
        )
    elif status_filter == "used":
        query = query.where(RegistrationInvite.used_at.is_not(None))
    elif status_filter == "expired":
        query = query.where(
            RegistrationInvite.used_at.is_(None),
            RegistrationInvite.revoked_at.is_(None),
            RegistrationInvite.expires_at <= now,
        )
    elif status_filter == "revoked":
        query = query.where(RegistrationInvite.revoked_at.is_not(None))

    return [
        {
            "id": invite.id,
            "email": invite.email,
            "role": invite.role,
            "department_id": invite.department_id,
            "department_name": department_name,
            "employee_number": invite.employee_number,
            "student_number": invite.student_number,
            "created_at": invite.created_at,
            "expires_at": invite.expires_at,
            "used_at": invite.used_at,
            "revoked_at": invite.revoked_at,
            "status": _invitation_status(invite, now),
        }
        for invite, department_name in db.execute(
            query.order_by(RegistrationInvite.created_at.desc()).limit(500)
        )
    ]


@router.post("/invitations/{invitation_id}/revoke")
def revoke_managed_invitation(
    invitation_id: int,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    invite = db.scalar(
        select(RegistrationInvite)
        .where(
            RegistrationInvite.id == invitation_id,
            RegistrationInvite.organization_id == actor.organization_id,
        )
        .with_for_update()
    )
    if invite is None:
        raise HTTPException(status_code=404, detail="Invitation not found")
    if invite.used_at is not None or invite.revoked_at is not None:
        raise HTTPException(status_code=409, detail="Invitation has already been used or revoked")

    invite.revoked_at = utcnow()
    _audit(db, actor, "invite.revoked", "invite", invite.id)
    db.commit()
    return {"id": invite.id, "status": _invitation_status(invite, utcnow())}


@router.get("/users/managers", response_model=list[UserResponse])
def list_managers(
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[User]:
    return list(
        db.scalars(
            select(User)
            .where(
                User.organization_id == actor.organization_id,
                User.role == Role.MANAGER.value,
                User.is_active.is_(True),
            )
            .order_by(User.full_name)
        )
    )


@router.put("/users/{user_id}", response_model=UserResponse)
def update_user(
    user_id: int,
    payload: UserUpdate,
    actor: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> User:
    target = db.scalar(
        select(User).where(User.id == user_id, User.organization_id == actor.organization_id)
    )
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    if (
        target.student_registration_request is not None
        and target.student_registration_request.status in {"pending", "rejected"}
    ):
        raise HTTPException(
            status_code=409,
            detail="Student applications must be approved before account details can be changed.",
        )
    if actor.role == Role.MANAGER.value:
        department_ids = managed_department_ids(db, actor)
        if target.department_id not in department_ids:
            raise HTTPException(status_code=403, detail="You may only manage employees in your assigned departments")
        if payload.role != Role.EMPLOYEE.value or payload.department_id not in department_ids:
            raise HTTPException(status_code=403, detail="Managers may only assign employees to managed departments")
    if target.id == actor.id and payload.role != Role.ADMIN.value:
        raise HTTPException(status_code=422, detail="You cannot remove your own administrator role")
    if payload.department_id is not None:
        department = db.scalar(
            select(Department).where(
                Department.id == payload.department_id,
                Department.organization_id == actor.organization_id,
            )
        )
        if department is None:
            raise HTTPException(status_code=404, detail="Department not found in your organization")
    target.email = str(payload.email).lower()
    target.full_name = payload.full_name.strip()
    target.role = payload.role
    target.department_id = payload.department_id
    target.employee_number = payload.employee_number
    target.student_number = payload.student_number
    try:
        _audit(db, actor, "user.updated", "user", target.id, f"role={target.role}")
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Email or employee/student number is already in use") from exc
    db.refresh(target)
    return target


@router.get("/users/{user_id}/attendance")
def user_attendance_history(
    user_id: int,
    actor: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    target = db.scalar(
        select(User).where(User.id == user_id, User.organization_id == actor.organization_id)
    )
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    if actor.role == Role.MANAGER.value and target.department_id not in managed_department_ids(db, actor):
        raise HTTPException(status_code=403, detail="You may view attendance only for assigned departments")
    policy = db.scalar(
        select(AttendancePolicy).where(AttendancePolicy.organization_id == actor.organization_id)
    )
    if policy is None:
        raise HTTPException(status_code=409, detail="Attendance policy is not configured")
    rows = db.execute(
        select(AttendanceRecord, Site.name)
        .join(Site, Site.id == AttendanceRecord.site_id)
        .where(
            AttendanceRecord.organization_id == actor.organization_id,
            AttendanceRecord.user_id == target.id,
        )
        .order_by(AttendanceRecord.work_date.desc())
        .limit(500)
    )
    return [
        {
            **{column.name: getattr(record, column.name) for column in AttendanceRecord.__table__.columns},
            **attendance_metrics(record, policy),
            "full_name": target.full_name,
            "email": target.email,
            "site_name": site_name,
        }
        for record, site_name in rows
    ]


@router.get("/departments", response_model=list[DepartmentResponse])
def list_departments(
    actor: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    query = select(Department).where(Department.organization_id == actor.organization_id)
    if actor.role == Role.MANAGER.value:
        query = query.where(Department.manager_id == actor.id)
    departments = db.scalars(query.order_by(Department.name))
    return [
        {
            "id": department.id,
            "name": department.name,
            "manager_id": department.manager_id,
        }
        for department in departments
    ]


@router.get("/department-course-options")
def search_department_course_options(
    search: str = Query(min_length=1, max_length=120),
    actor: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, int | str]] | list[str]]:
    trimmed_search = search.strip()
    if not trimmed_search:
        return {"departments": [], "courses": []}
    normalized_search = trimmed_search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{normalized_search}%"
    department_query = select(Department).where(
        Department.organization_id == actor.organization_id,
        Department.name.ilike(pattern, escape="\\"),
    )
    course_expression = func.trim(StudentProfile.course)
    course_query = (
        select(course_expression)
        .join(User, User.id == StudentProfile.user_id)
        .where(
            User.organization_id == actor.organization_id,
            User.role == Role.STUDENT.value,
            StudentProfile.course.is_not(None),
            course_expression != "",
            course_expression.ilike(pattern, escape="\\"),
        )
    )
    if actor.role == Role.MANAGER.value:
        department_ids = managed_department_ids(db, actor)
        department_query = department_query.where(
            Department.id.in_(department_ids) if department_ids else False
        )
        course_query = course_query.where(
            User.department_id.in_(department_ids) if department_ids else False
        )

    departments = db.scalars(department_query.order_by(Department.name))
    course_values = db.scalars(course_query.order_by(course_expression))
    course_names: dict[str, str] = {}
    for value in course_values:
        name = str(value).strip()
        if name:
            course_names.setdefault(name, name)
    return {
        "departments": [{"id": department.id, "name": department.name} for department in departments],
        "courses": sorted(course_names.values(), key=lambda name: (name.casefold(), name)),
    }


@router.post(
    "/departments",
    response_model=DepartmentResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_department(
    payload: DepartmentCreate,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    department = Department(organization_id=actor.organization_id, name=payload.name.strip())
    db.add(department)
    try:
        db.flush()
        _audit(db, actor, "department.created", "department", department.id)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A department with this name already exists") from exc
    return {"id": department.id, "name": department.name, "manager_id": department.manager_id}


@router.patch("/departments/{department_id}", response_model=DepartmentResponse)
def update_department(
    department_id: int,
    payload: DepartmentUpdate,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    department = db.scalar(
        select(Department).where(
            Department.id == department_id,
            Department.organization_id == actor.organization_id,
        )
    )
    if department is None:
        raise HTTPException(status_code=404, detail="Department not found")
    department.name = payload.name
    try:
        _audit(db, actor, "department.updated", "department", department.id)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A department with this name already exists") from exc
    return {"id": department.id, "name": department.name, "manager_id": department.manager_id}


@router.delete("/departments/{department_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_department(
    department_id: int,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    department = db.scalar(
        select(Department).where(
            Department.id == department_id,
            Department.organization_id == actor.organization_id,
        )
    )
    if department is None:
        raise HTTPException(status_code=404, detail="Department not found")

    has_users = db.scalar(select(User.id).where(User.department_id == department.id).limit(1))
    has_invites = db.scalar(
        select(RegistrationInvite.id)
        .where(RegistrationInvite.department_id == department.id)
        .limit(1)
    )
    has_site_assignments = db.scalar(
        select(site_department_assignments.c.site_id)
        .where(site_department_assignments.c.department_id == department.id)
        .limit(1)
    )
    if has_users or has_invites or has_site_assignments:
        raise HTTPException(
            status_code=409,
            detail="Reassign users, invitations, and locations before deleting this department",
        )

    department_id_value = department.id
    db.delete(department)
    _audit(db, actor, "department.deleted", "department", department_id_value)
    db.commit()


@router.put("/departments/{department_id}/manager")
def assign_department_manager(
    department_id: int,
    payload: DepartmentAssign,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    department = db.scalar(
        select(Department).where(
            Department.id == department_id,
            Department.organization_id == actor.organization_id,
        )
    )
    if department is None:
        raise HTTPException(status_code=404, detail="Department not found")
    if payload.manager_id is not None:
        manager = db.get(User, payload.manager_id)
        if (
            manager is None
            or manager.organization_id != actor.organization_id
            or manager.role != Role.MANAGER.value
            or not manager.is_active
        ):
            raise HTTPException(status_code=422, detail="Choose an active manager in your organization")
    department.manager_id = payload.manager_id
    _audit(db, actor, "department.manager_assigned", "department", department.id, str(payload.manager_id))
    db.commit()
    return {"id": department.id, "name": department.name, "manager_id": department.manager_id}


@router.patch("/users/{user_id}/activation")
def set_user_activation(
    user_id: int,
    payload: AccountActivation,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    target = db.scalar(select(User).where(User.id == user_id, User.organization_id == actor.organization_id))
    if target is None:
        raise HTTPException(status_code=404, detail="User not found")
    if (
        payload.is_active
        and target.student_registration_request is not None
        and target.student_registration_request.status in {"pending", "rejected"}
    ):
        raise HTTPException(
            status_code=409,
            detail="Pending or rejected student applications cannot be activated outside the approval workflow.",
        )
    if target.id == actor.id and not payload.is_active:
        raise HTTPException(status_code=422, detail="You cannot deactivate your own account")
    target.is_active = payload.is_active
    if not payload.is_active:
        for session in db.scalars(select(AuthSession).where(AuthSession.user_id == target.id, AuthSession.revoked_at.is_(None))):
            session.revoked_at = utcnow()
    _audit(db, actor, "user.activation_changed", "user", target.id, f"is_active={target.is_active}")
    db.commit()
    return {"id": target.id, "is_active": target.is_active}


@router.delete("/students/{student_id}")
def soft_delete_student(
    student_id: int,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    student = db.scalar(
        select(User).where(
            User.id == student_id,
            User.organization_id == actor.organization_id,
            User.role == Role.STUDENT.value,
        )
    )
    if student is None:
        raise HTTPException(status_code=404, detail="Student not found")

    changed = student.is_active or student.face_profile is not None
    student.is_active = False
    student.face_embedding = None
    for session in db.scalars(
        select(AuthSession).where(
            AuthSession.user_id == student.id,
            AuthSession.revoked_at.is_(None),
        )
    ):
        session.revoked_at = utcnow()
    if changed:
        _audit(
            db,
            actor,
            "student.soft_deleted",
            "user",
            student.id,
            f"student_number={student.student_number or ''}; biometric_template_removed=true",
        )
    db.commit()
    return {
        "id": student.id,
        "is_active": student.is_active,
        "face_enrolled": student.face_profile is not None,
    }


@router.get("/login-history")
def login_history(
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    rows = db.execute(
        select(LoginEvent, User.full_name)
        .outerjoin(User, LoginEvent.user_id == User.id)
        .where(User.organization_id == actor.organization_id)
        .order_by(LoginEvent.created_at.desc())
        .limit(500)
    )
    return [
        {
            "email": event.email,
            "user_name": name,
            "ip_address": event.ip_address,
            "event_type": event.event_type,
            "success": event.success,
            "created_at": event.created_at,
        }
        for event, name in rows
    ]


@router.get("/audit-logs")
def audit_logs(
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    entries = db.scalars(
        select(AuditLog)
        .where(AuditLog.organization_id == actor.organization_id)
        .order_by(AuditLog.created_at.desc())
        .limit(500)
    )
    return [
        {
            "actor_id": entry.actor_id,
            "action": entry.action,
            "target_type": entry.target_type,
            "target_id": entry.target_id,
            "details": entry.details,
            "created_at": entry.created_at,
        }
        for entry in entries
    ]


@router.get("/recognition-attempts")
def recognition_attempts(
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    entries = db.execute(
        select(RecognitionAttempt, User.email)
        .join(User, User.id == RecognitionAttempt.user_id)
        .where(User.organization_id == actor.organization_id)
        .order_by(RecognitionAttempt.created_at.desc())
        .limit(500)
    )
    return [
        {
            "user_email": email,
            "operation": entry.operation,
            "success": entry.success,
            "reason": entry.reason,
            "created_at": entry.created_at,
        }
        for entry, email in entries
    ]


@router.get("/sites", response_model=list[SiteResponse])
def list_sites(user: User = Depends(current_user), db: Session = Depends(get_db)) -> list[Site]:
    query = select(Site).where(Site.organization_id == user.organization_id)
    if user.role != Role.ADMIN.value:
        query = query.where(Site.is_active.is_(True))
    sites = list(db.scalars(query.order_by(Site.name)))
    if user.role == Role.ADMIN.value:
        return sites
    available_departments = (
        set(managed_department_ids(db, user))
        if user.role == Role.MANAGER.value
        else ({user.department_id} if user.department_id is not None else set())
    )
    return [
        site
        for site in sites
        if not site.department_ids or available_departments.intersection(site.department_ids)
    ]


@router.post("/sites", response_model=SiteResponse, status_code=status.HTTP_201_CREATED)
def create_site(
    payload: SiteCreate, user: User = Depends(require_admin), db: Session = Depends(get_db)
) -> Site:
    site_values = payload.model_dump(exclude={"department_ids"})
    site = Site(organization_id=user.organization_id, **site_values)
    _set_site_departments(db, site, user.organization_id, payload.department_ids)
    db.add(site)
    db.flush()
    _audit(db, user, "site.created", "site", site.id)
    db.commit()
    db.refresh(site)
    return site


@router.patch("/sites/{site_id}", response_model=SiteResponse)
def update_site(
    site_id: int,
    payload: SiteUpdate,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> Site:
    site = db.scalar(
        select(Site).where(Site.id == site_id, Site.organization_id == actor.organization_id)
    )
    if site is None:
        raise HTTPException(status_code=404, detail="Location not found")
    changes = payload.model_dump(exclude_unset=True)
    if "department_ids" in changes:
        department_ids = changes.pop("department_ids")
        if department_ids is None:
            raise HTTPException(status_code=422, detail="department_ids must be an array")
        _set_site_departments(db, site, actor.organization_id, department_ids)
    for key, value in changes.items():
        setattr(site, key, value)
    _audit(db, actor, "site.updated", "site", site.id)
    db.commit()
    db.refresh(site)
    return site


@router.get("/location-verifications")
def location_verifications(
    start_date: date | None = None,
    end_date: date | None = None,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    if start_date and end_date and end_date < start_date:
        raise HTTPException(status_code=422, detail="end_date must not precede start_date")
    query = (
        select(LocationVerification, User.full_name, User.email, Site.name, AttendanceRecord.work_date)
        .join(AttendanceRecord, AttendanceRecord.id == LocationVerification.attendance_id)
        .join(User, User.id == LocationVerification.user_id)
        .join(Site, Site.id == LocationVerification.site_id)
        .where(AttendanceRecord.organization_id == actor.organization_id)
    )
    if start_date:
        query = query.where(AttendanceRecord.work_date >= start_date.isoformat())
    if end_date:
        query = query.where(AttendanceRecord.work_date <= end_date.isoformat())
    return [
        {
            "user_id": verification.user_id,
            "full_name": full_name,
            "email": email,
            "site_name": site_name,
            "work_date": work_date,
            "action": verification.action,
            "timestamp": verification.created_at,
            "latitude": verification.latitude,
            "longitude": verification.longitude,
            "accuracy_meters": verification.accuracy_meters,
            "distance_meters": verification.distance_meters,
            "verified": verification.verified,
        }
        for verification, full_name, email, site_name, work_date in db.execute(
            query.order_by(LocationVerification.created_at.desc()).limit(500)
        )
    ]


@router.get("/policy", response_model=PolicyResponse)
def get_policy(user: User = Depends(current_user), db: Session = Depends(get_db)) -> AttendancePolicy:
    policy = db.scalar(select(AttendancePolicy).where(AttendancePolicy.organization_id == user.organization_id))
    if policy is None:
        raise HTTPException(status_code=404, detail="Attendance policy is not configured")
    return policy


@router.put("/policy", response_model=PolicyResponse)
def update_policy(
    payload: PolicyUpdate, user: User = Depends(require_admin), db: Session = Depends(get_db)
) -> AttendancePolicy:
    policy = db.scalar(select(AttendancePolicy).where(AttendancePolicy.organization_id == user.organization_id))
    if policy is None:
        policy = AttendancePolicy(organization_id=user.organization_id, **payload.model_dump())
        db.add(policy)
    else:
        for key, value in payload.model_dump().items():
            setattr(policy, key, value)
        policy.updated_at = datetime.now(timezone.utc)
    _audit(db, user, "attendance_policy.updated", "policy", policy.id or user.organization_id)
    db.commit()
    db.refresh(policy)
    return policy


@router.get("/holidays", response_model=list[HolidayResponse])
def list_holidays(actor: User = Depends(current_user), db: Session = Depends(get_db)) -> list[AttendanceHoliday]:
    return list(
        db.scalars(
            select(AttendanceHoliday)
            .where(AttendanceHoliday.organization_id == actor.organization_id)
            .order_by(AttendanceHoliday.holiday_date)
            .limit(500)
        )
    )


@router.post("/holidays", response_model=HolidayResponse, status_code=status.HTTP_201_CREATED)
def create_holiday(
    payload: HolidayCreate,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> AttendanceHoliday:
    holiday = AttendanceHoliday(organization_id=actor.organization_id, **payload.model_dump())
    db.add(holiday)
    try:
        db.flush()
        _audit(db, actor, "attendance_holiday.created", "attendance_holiday", holiday.id, holiday.name)
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="A holiday is already configured for that date") from exc
    db.refresh(holiday)
    return holiday


@router.delete("/holidays/{holiday_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_holiday(
    holiday_id: int,
    actor: User = Depends(require_admin),
    db: Session = Depends(get_db),
) -> None:
    holiday = db.scalar(
        select(AttendanceHoliday).where(
            AttendanceHoliday.id == holiday_id,
            AttendanceHoliday.organization_id == actor.organization_id,
        )
    )
    if holiday is None:
        raise HTTPException(status_code=404, detail="Holiday not found")
    _audit(db, actor, "attendance_holiday.deleted", "attendance_holiday", holiday.id, holiday.name)
    db.delete(holiday)
    db.commit()


@router.get("/organization")
def get_organization(user: User = Depends(require_manager), db: Session = Depends(get_db)) -> dict[str, str | int]:
    organization = db.get(Organization, user.organization_id)
    if organization is None:
        raise HTTPException(status_code=404, detail="Organization not found")
    return {"id": organization.id, "name": organization.name}
