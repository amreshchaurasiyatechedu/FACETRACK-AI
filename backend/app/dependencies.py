from datetime import datetime, timedelta, timezone

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import ACCESS_TOKEN_TYPE, decode_token
from app.db import get_db
from app.models import AuthSession, Department, Role, User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


def current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    try:
        claims = decode_token(token, ACCESS_TOKEN_TYPE)
        user_id = int(claims["subject"])
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid access token") from exc
    session = db.get(AuthSession, claims["session_id"])
    session_expiry = session.expires_at if session else datetime.min.replace(tzinfo=timezone.utc)
    if session_expiry.tzinfo is None:
        session_expiry = session_expiry.replace(tzinfo=timezone.utc)
    if (
        session is None
        or session.user_id != user_id
        or session.revoked_at is not None
        or session_expiry <= datetime.now(timezone.utc)
    ):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Session has expired or been revoked")
    last_seen = session.last_seen_at
    if last_seen.tzinfo is None:
        last_seen = last_seen.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - last_seen >= timedelta(minutes=5):
        session.last_seen_at = datetime.now(timezone.utc)
        db.commit()
    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="User is inactive or unavailable")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != Role.ADMIN.value:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Administrator access required")
    return user


def require_manager(user: User = Depends(current_user)) -> User:
    if user.role not in (Role.ADMIN.value, Role.MANAGER.value):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Manager access required")
    return user


def managed_department_ids(db: Session, user: User) -> list[int]:
    if user.role == Role.ADMIN.value:
        return []
    return list(
        db.scalars(select(Department.id).where(Department.manager_id == user.id))
    )
