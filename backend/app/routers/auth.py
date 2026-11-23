import logging
import secrets
import smtplib
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, or_, select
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
from app.models import AuthSession, LoginEvent, PasswordResetToken, RegistrationInvite, User, utcnow
from app.schemas import (
    LoginRequest,
    PasswordChange,
    PasswordResetConfirm,
    PasswordResetRequest,
    ProfileUpdate,
    RefreshRequest,
    RegisterRequest,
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


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(payload: RegisterRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    now = utcnow()
    invite = db.scalar(
        select(RegistrationInvite).where(
            RegistrationInvite.token_hash == token_hash(payload.invitation_token),
            RegistrationInvite.used_at.is_(None),
            RegistrationInvite.expires_at > now,
        )
    )
    if invite is None:
        raise HTTPException(status_code=400, detail="Registration invitation is invalid or expired")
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
    invite.used_at = now
    db.add(user)
    db.flush()
    tokens = create_session_tokens(db, user.id)
    _record_login_event(db, request, user.email, user.id, success=True, event_type="register")
    db.commit()
    return TokenResponse(**tokens)


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)) -> TokenResponse:
    email = str(payload.email).lower()
    _check_login_rate_limit(db, request, email)
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not user.is_active or not verify_password(payload.password, user.password_hash):
        _record_login_event(db, request, email, user.id if user else None, success=False)
        db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password")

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
    }
