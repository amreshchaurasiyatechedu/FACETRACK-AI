import logging
import secrets
import smtplib
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    ACCESS_TOKEN_TYPE,
    REFRESH_TOKEN_TYPE,
    create_session_tokens,
    decode_token,
    hash_password,
    issue_reset_token,
    token_hash,
    verify_password,
)
from app.db import get_db
from app.dependencies import current_user, oauth2_scheme
from app.models import (
    AuditLog,
    AuthSession,
    Department,
    LoginEvent,
    Organization,
    PasswordResetToken,
    RegistrationInvite,
    StudentProfile,
    StudentRegistrationRequest,
    User,
    utcnow,
)
from app.schemas import (
    LoginRequest,
    InvitationValidationResponse,
    PasswordChange,
    PasswordResetConfirm,
    PasswordResetRequest,
    ProfileUpdate,
    RefreshRequest,
    RegisterRequest,
    StudentRegistrationAccepted,
    StudentRegistrationPreviewRequest,
    StudentRegistrationPreviewResponse,
    StudentRegistrationSubmission,
    TokenResponse,
    UserResponse,
)
from app.services.email import send_password_reset_email

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["authentication"])


def _client_ip(request: Request) -> str:
    return (request.client.host if request.client else "unknown")[:64]


def _record_login_event(
    db: Session,
    request: Request,
    email: str,
    user_id: int | None,
    *,
    success: bool,
    event_type: str = "login",
) -> None:
    db.add(
        LoginEvent(
            user_id=user_id,
            email=email[:254],
            ip_address=_client_ip(request),
            user_agent=request.headers.get("user-agent", "")[:300],
            event_type=event_type,
            success=success,
        )
    )


def _check_login_rate_limit(db: Session, request: Request, email: str) -> None:
    since = utcnow() - timedelta(minutes=settings.login_rate_window_minutes)
    failures = db.scalar(
        select(func.count(LoginEvent.id))
        .where(
            LoginEvent.event_type == "login",
            LoginEvent.success.is_(False),
            LoginEvent.created_at >= since,
            or_(LoginEvent.email == email, LoginEvent.ip_address == _client_ip(request)),
        )
    )
    if failures >= settings.login_rate_limit:
        raise HTTPException(
            status_code=429,
            detail="Too many sign-in attempts. Try again later.",
            headers={"Retry-After": str(settings.login_rate_window_minutes * 60)},
        )


def _student_invitation(
    db: Session,
    invitation_token: str,
    *,
    lock: bool = False,
) -> RegistrationInvite:
    invite = _registration_invitation(db, invitation_token, lock=lock)
    if invite.role != "student" or invite.student_number is None:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "STUDENT_INVITATION_INVALID",
                "message": "This student invitation is invalid, expired, revoked, or already used.",
            },
        )
    return invite


def _registration_invitation(
    db: Session,
    invitation_token: str,
    *,
    lock: bool = False,
) -> RegistrationInvite:
    query = select(RegistrationInvite).where(
        RegistrationInvite.token_hash == token_hash(invitation_token.strip()),
        RegistrationInvite.used_at.is_(None),
        RegistrationInvite.revoked_at.is_(None),
        RegistrationInvite.expires_at > utcnow(),
    )
    if lock:
        query = query.with_for_update()
    invite = db.scalar(query)
    if invite is None:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVITATION_INVALID",
                "message": "This invitation is invalid, expired, revoked, or already used.",
            },
        )
    return invite


@router.post(
    "/invitations/validate",
    response_model=InvitationValidationResponse,
)
def validate_invitation(
    payload: StudentRegistrationPreviewRequest,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    invite = _registration_invitation(db, payload.invitation_token)
    organization = db.get(Organization, invite.organization_id)
    department = db.get(Department, invite.department_id) if invite.department_id else None
    if organization is None:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "INVITATION_INVALID",
                "message": "This invitation is no longer available.",
            },
        )
    return {
        "email": invite.email,
        "role": invite.role,
        "student_number": invite.student_number,
        "organization_name": organization.name,
        "department_name": department.name if department is not None else None,
        "expires_at": invite.expires_at,
    }


@router.post(
    "/student-registration/preview",
    response_model=StudentRegistrationPreviewResponse,
)
def preview_student_registration(
    payload: StudentRegistrationPreviewRequest,
    db: Session = Depends(get_db),
) -> dict[str, object]:
    invite = _student_invitation(db, payload.invitation_token)
    organization = db.get(Organization, invite.organization_id)
    department = db.get(Department, invite.department_id) if invite.department_id else None
    if organization is None:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "STUDENT_INVITATION_INVALID",
                "message": "This student invitation is no longer available.",
            },
        )
    return {
        "email": invite.email,
        "student_number": invite.student_number,
        "organization_name": organization.name,
        "department_name": department.name if department is not None else None,
    }


@router.post("/student-registration/course-options", response_model=list[str])
def student_registration_course_options(
    payload: StudentRegistrationPreviewRequest,
    search: str = Query(min_length=1, max_length=120),
    db: Session = Depends(get_db),
) -> list[str]:
    invite = _student_invitation(db, payload.invitation_token)
    trimmed_search = search.strip()
    if not trimmed_search:
        return []
    normalized_search = trimmed_search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{normalized_search}%"
    course_expression = func.trim(StudentProfile.course)
    course_query = (
        select(course_expression)
        .join(User, User.id == StudentProfile.user_id)
        .where(
            User.organization_id == invite.organization_id,
            User.role == "student",
            StudentProfile.course.is_not(None),
            course_expression != "",
            course_expression.ilike(pattern, escape="\\"),
        )
        .order_by(course_expression)
    )
    department_query = select(func.trim(Department.name)).where(
        Department.organization_id == invite.organization_id,
        func.trim(Department.name).ilike(pattern, escape="\\"),
    )
    names: dict[str, str] = {}
    for value in [*db.scalars(course_query), *db.scalars(department_query)]:
        name = str(value).strip()
        if name:
            names.setdefault(name, name)
    return sorted(names.values(), key=lambda name: (name.casefold(), name))


@router.post(
    "/student-registration",
    response_model=StudentRegistrationAccepted,
    status_code=status.HTTP_202_ACCEPTED,
)
def submit_student_registration(
    payload: StudentRegistrationSubmission,
    request: Request,
    db: Session = Depends(get_db),
) -> StudentRegistrationAccepted:
    invite = _student_invitation(db, payload.invitation_token, lock=True)
    email = str(payload.email).lower()
    if (
        email != invite.email.lower()
        or payload.student_number.casefold() != invite.student_number.casefold()
    ):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "STUDENT_INVITATION_DETAILS_MISMATCH",
                "message": "The email and student number must match the invitation.",
            },
        )
    if db.scalar(select(User.id).where(User.email == email)) is not None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "ACCOUNT_ALREADY_EXISTS",
                "message": "An account with this email already exists.",
            },
        )
    if db.scalar(
        select(User.id).where(
            User.organization_id == invite.organization_id,
            User.student_number == invite.student_number,
        )
    ) is not None:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STUDENT_NUMBER_ALREADY_ASSIGNED",
                "message": "This student number is already assigned to an account.",
            },
        )

    user = User(
        organization_id=invite.organization_id,
        department_id=invite.department_id,
        email=email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role="student",
        student_number=invite.student_number,
        is_active=False,
        student_profile=StudentProfile(
            phone_number=payload.phone_number,
            course=payload.course,
            class_division=payload.class_division,
            academic_year=payload.academic_year,
        ),
    )
    db.add(user)
    try:
        db.flush()
        invite.used_at = utcnow()
        registration = StudentRegistrationRequest(
            user_id=user.id,
            organization_id=user.organization_id,
            status="pending",
        )
        db.add(registration)
        db.add(
            AuditLog(
                organization_id=user.organization_id,
                actor_id=None,
                action="student.registration_submitted",
                target_type="user",
                target_id=str(user.id),
                details="status=pending",
            )
        )
        _record_login_event(
            db,
            request,
            email,
            user.id,
            success=True,
            event_type="student_registration",
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        logger.info("student_registration_conflict")
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STUDENT_REGISTRATION_CONFLICT",
                "message": "An account with this email or student number was registered already.",
            },
        ) from exc
    return StudentRegistrationAccepted(
        status="pending",
        message="Your application was submitted. You can sign in after an administrator approves it.",
    )


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    now = utcnow()
    invite = _registration_invitation(db, payload.invitation_token, lock=True)
    if invite.role == "student":
        raise HTTPException(
            status_code=409,
            detail={
                "code": "STUDENT_REGISTRATION_REQUIRED",
                "message": "Student invitations must use the student application and approval process.",
            },
        )
    if db.scalar(select(User.id).where(User.email == invite.email)) is not None:
        raise HTTPException(status_code=409, detail="An account with this email already exists")

    user = User(
        organization_id=invite.organization_id,
        department_id=invite.department_id,
        email=invite.email,
        full_name=payload.full_name,
        password_hash=hash_password(payload.password),
        role=invite.role,
        employee_number=invite.employee_number,
        student_number=invite.student_number,
    )
    db.add(user)
    db.flush()
    tokens = create_session_tokens(db, user.id)
    _record_login_event(db, request, user.email, user.id, success=True, event_type="register")
    invite.used_at = now
    db.commit()
    return TokenResponse(**tokens)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    email = str(payload.email).lower()
    _check_login_rate_limit(db, request, email)
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(payload.password, user.password_hash):
        _record_login_event(db, request, email, user.id if user else None, success=False)
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password")
    if not user.is_active:
        registration = db.scalar(
            select(StudentRegistrationRequest).where(
                StudentRegistrationRequest.user_id == user.id
            )
        )
        _record_login_event(db, request, email, user.id, success=False)
        db.commit()
        if registration is not None and registration.status == "pending":
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "REGISTRATION_PENDING",
                    "message": "Your student application is awaiting administrator approval.",
                },
            )
        if registration is not None and registration.status == "rejected":
            raise HTTPException(
                status_code=403,
                detail={
                    "code": "REGISTRATION_REJECTED",
                    "message": "Your student application was not approved. Contact your organization administrator.",
                },
            )
        raise HTTPException(
            status_code=403,
            detail={
                "code": "ACCOUNT_INACTIVE",
                "message": "This account is inactive. Contact your organization administrator.",
            },
        )

    tokens = create_session_tokens(db, user.id)
    _record_login_event(db, request, email, user.id, success=True)
    db.commit()
    return TokenResponse(**tokens)


@router.post("/refresh", response_model=TokenResponse)
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)) -> TokenResponse:
    try:
        claims = decode_token(payload.refresh_token, REFRESH_TOKEN_TYPE)
        user_id = int(claims["subject"])
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token") from exc

    now = utcnow()
    old_session = db.scalar(
        select(AuthSession)
        .where(AuthSession.id == claims["session_id"])
        .with_for_update()
    )
    session_expiry = old_session.expires_at if old_session else datetime.min.replace(tzinfo=timezone.utc)
    if session_expiry.tzinfo is None:
        session_expiry = session_expiry.replace(tzinfo=timezone.utc)
    user = db.get(User, user_id)
    if (
        old_session is None
        or old_session.user_id != user_id
        or old_session.revoked_at is not None
        or session_expiry <= now
        or not secrets.compare_digest(old_session.refresh_token_hash, token_hash(payload.refresh_token))
        or user is None
        or not user.is_active
    ):
        raise HTTPException(status_code=401, detail="Refresh token has expired or been revoked")

    old_session.revoked_at = now
    tokens = create_session_tokens(db, user_id)
    db.commit()
    return TokenResponse(**tokens)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> None:
    try:
        claims = decode_token(token, ACCESS_TOKEN_TYPE)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Invalid access token") from exc
    session = db.get(AuthSession, claims["session_id"])
    if session is not None and session.revoked_at is None:
        session.revoked_at = utcnow()
        db.commit()


@router.get("/sessions")
def list_sessions(
    token: str = Depends(oauth2_scheme),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    try:
        claims = decode_token(token, ACCESS_TOKEN_TYPE)
    except ValueError as exc:
        raise HTTPException(status_code=401, detail="Invalid access token") from exc
    now = utcnow()
    sessions = db.scalars(
        select(AuthSession)
        .where(
            AuthSession.user_id == user.id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
        )
        .order_by(AuthSession.created_at.desc())
    )
    return [
        {
            "id": session.id,
            "current": session.id == claims["session_id"],
            "created_at": session.created_at,
            "last_seen_at": session.last_seen_at,
            "expires_at": session.expires_at,
        }
        for session in sessions
    ]


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_session(
    session_id: str,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> None:
    session = db.get(AuthSession, session_id)
    if session is None or session.user_id != user.id:
        raise HTTPException(status_code=404, detail="Session not found")
    if session.revoked_at is None:
        session.revoked_at = utcnow()
        db.commit()


@router.post("/password-reset/request", status_code=status.HTTP_202_ACCEPTED)
def request_password_reset(
    payload: PasswordResetRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> dict[str, str]:
    if not settings.smtp_host or not settings.smtp_from_email:
        logger.error("Password-reset request rejected: SMTP delivery is not configured")
        raise HTTPException(status_code=503, detail="Password reset delivery is temporarily unavailable")

    email = str(payload.email).lower()
    recent = db.scalar(
        select(func.count(LoginEvent.id))
        .where(
            LoginEvent.event_type == "password_reset",
            LoginEvent.created_at >= utcnow() - timedelta(hours=1),
            or_(LoginEvent.email == email, LoginEvent.ip_address == _client_ip(request)),
        )
    )
    if recent >= 3:
        return {"message": "If the account exists, password reset instructions will be sent."}

    user = db.scalar(select(User).where(User.email == email, User.is_active.is_(True)))
    _record_login_event(db, request, email, user.id if user else None, success=False, event_type="password_reset")
    db.commit()
    if user is not None:
        raw_token = issue_reset_token()
        db.add(
            PasswordResetToken(
                user_id=user.id,
                token_hash=token_hash(raw_token),
                expires_at=utcnow() + timedelta(minutes=30),
            )
        )
        db.commit()
        try:
            send_password_reset_email(email, raw_token)
        except (OSError, RuntimeError, smtplib.SMTPException) as exc:
            logger.exception("Could not deliver password-reset email")
            return {"message": "If the account exists, password reset instructions will be sent."}
    return {"message": "If the account exists, password reset instructions will be sent."}


@router.post("/password-reset/confirm", status_code=status.HTTP_204_NO_CONTENT)
def confirm_password_reset(payload: PasswordResetConfirm, db: Session = Depends(get_db)) -> None:
    now = utcnow()
    reset = db.scalar(
        select(PasswordResetToken)
        .where(
            PasswordResetToken.token_hash == token_hash(payload.token),
            PasswordResetToken.used_at.is_(None),
            PasswordResetToken.expires_at > now,
        )
        .with_for_update()
    )
    if reset is None:
        raise HTTPException(status_code=400, detail="Password reset token is invalid or expired")
    user = db.get(User, reset.user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=400, detail="Password reset token is invalid or expired")
    user.password_hash = hash_password(payload.new_password)
    reset.used_at = now
    for session in db.scalars(
        select(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
    ):
        session.revoked_at = now
    db.commit()


@router.put("/profile", response_model=UserResponse)
def update_profile(
    payload: ProfileUpdate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    user.full_name = payload.full_name.strip()
    profile_fields = {"phone_number", "course", "class_division", "academic_year"}
    supplied_profile_fields = profile_fields.intersection(payload.model_fields_set)
    if supplied_profile_fields and user.role != "student":
        raise HTTPException(
            status_code=422,
            detail="Student profile fields are only available for student accounts.",
        )
    if supplied_profile_fields:
        if user.student_profile is None:
            user.student_profile = StudentProfile()
        for field in supplied_profile_fields:
            setattr(user.student_profile, field, getattr(payload, field))
    db.commit()
    db.refresh(user)
    return _user_response(user)


@router.put("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: PasswordChange,
    user: User = Depends(current_user),
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> None:
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status_code=400, detail="Current password is incorrect")
    user.password_hash = hash_password(payload.new_password)
    claims = decode_token(token, ACCESS_TOKEN_TYPE)
    now = utcnow()
    for session in db.scalars(
        select(AuthSession).where(AuthSession.user_id == user.id, AuthSession.revoked_at.is_(None))
    ):
        if session.id != claims["session_id"]:
            session.revoked_at = now
    db.commit()


@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(current_user)) -> dict[str, object]:
    return _user_response(user)


def _user_response(user: User) -> dict[str, object]:
    return {
        "id": user.id,
        "email": user.email,
        "full_name": user.full_name,
        "role": user.role,
        "employee_number": user.employee_number,
        "student_number": user.student_number,
        "is_active": user.is_active,
        "face_enrolled": user.face_embedding is not None,
        "department_id": user.department_id,
        "department_name": user.department.name if user.department is not None else None,
        "phone_number": user.phone_number,
        "course": user.course,
        "class_division": user.class_division,
        "academic_year": user.academic_year,
        "registration_status": user.registration_status,
        "account_status": user.account_status,
    }
