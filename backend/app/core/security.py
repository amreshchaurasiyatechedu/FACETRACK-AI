from datetime import datetime, timedelta, timezone
import hashlib
import secrets
import uuid

import bcrypt
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models import AuthSession

ALGORITHM = "HS256"
ACCESS_TOKEN_TYPE = "access"
REFRESH_TOKEN_TYPE = "refresh"


def hash_password(password: str) -> str:
    material = hashlib.sha256(password.encode("utf-8")).digest()
    return bcrypt.hashpw(material, bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        material = hashlib.sha256(password.encode("utf-8")).digest()
        return bcrypt.checkpw(material, password_hash.encode("utf-8"))
    except ValueError:
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_session_tokens(db: Session, user_id: int) -> dict[str, str]:
    session_id = str(uuid.uuid4())
    now = datetime.now(timezone.utc)
    refresh_expires = now + timedelta(days=settings.refresh_token_days)
    access_expires = now + timedelta(minutes=settings.access_token_minutes)
    refresh_token = jwt.encode(
        {
            "sub": str(user_id),
            "sid": session_id,
            "type": REFRESH_TOKEN_TYPE,
            "jti": secrets.token_urlsafe(24),
            "exp": refresh_expires,
        },
        settings.secret_key,
        algorithm=ALGORITHM,
    )
    access_token = jwt.encode(
        {
            "sub": str(user_id),
            "sid": session_id,
            "type": ACCESS_TOKEN_TYPE,
            "exp": access_expires,
        },
        settings.secret_key,
        algorithm=ALGORITHM,
    )
    db.add(
        AuthSession(
            id=session_id,
            user_id=user_id,
            refresh_token_hash=token_hash(refresh_token),
            expires_at=refresh_expires,
            last_seen_at=now,
        )
    )
    db.flush()
    return {"access_token": access_token, "refresh_token": refresh_token}


def decode_token(token: str, expected_type: str) -> dict[str, str]:
    try:
        payload = jwt.decode(token, settings.secret_key, algorithms=[ALGORITHM])
    except JWTError as exc:
        raise ValueError("Invalid or expired token") from exc
    subject = payload.get("sub")
    session_id = payload.get("sid")
    if (
        not isinstance(subject, str)
        or not isinstance(session_id, str)
        or payload.get("type") != expected_type
    ):
        raise ValueError("Invalid token claims")
    return {"subject": subject, "session_id": session_id}


def issue_reset_token() -> str:
    return secrets.token_urlsafe(32)
