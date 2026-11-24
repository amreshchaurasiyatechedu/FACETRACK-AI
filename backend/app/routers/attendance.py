import asyncio
import base64
import hashlib
import hmac
import json
import logging
import math
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from html import escape
from io import BytesIO
from math import isfinite
from collections.abc import Callable
from typing import Any, Literal, TypeVar
import uuid
from zoneinfo import ZoneInfo

import pandas as pd
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.db import get_db
from app.dependencies import current_user, managed_department_ids, require_manager
from app.models import (
    AttendancePolicy,
    AttendanceHoliday,
    AttendanceCorrectionRequest,
    AttendanceRecord,
    AuditLog,
    Department,
    FaceProfile,
    LivenessChallenge,
    LocationVerification,
    Organization,
    RecognitionAttempt,
    Role,
    Site,
    User,
    utcnow,
)
from app.schemas import (
    AttendanceResponse,
    CorrectionCreate,
    CorrectionReview,
    ManualAttendanceExceptionCreate,
)
from app.services.attendance import attendance_metrics, is_working_day, organization_today
from app.services.face import (
    FaceSpoofDetectedError,
    FaceVerificationError,
    LivenessVerificationError,
    compare_encrypted_embedding,
    create_encrypted_embedding,
    encrypted_embedding_distance,
    verify_liveness_challenge,
)
from app.services.geolocation import distance_meters
from app.services.reports import (
    ReportTooLargeError,
    build_report,
)

router = APIRouter(prefix="/attendance", tags=["attendance"])
logger = logging.getLogger(__name__)

_FACE_PROOF_AUDIENCE = "facetrack-attendance"
_FACE_PROOF_LIFETIME = timedelta(seconds=90)
_FaceResult = TypeVar("_FaceResult")


class FaceProcessingTimeoutError(Exception):
    def __init__(self, operation: str) -> None:
        self.operation = operation
        super().__init__(f"Face processing timed out during {operation}")


async def _run_face_processing(
    function: Callable[..., _FaceResult],
    *args: Any,
    deadline: float,
    operation: str,
    **kwargs: Any,
) -> _FaceResult:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise FaceProcessingTimeoutError(operation)
    try:
        return await asyncio.wait_for(
            run_in_threadpool(function, *args, **kwargs),
            timeout=remaining,
        )
    except asyncio.TimeoutError as exc:
        raise FaceProcessingTimeoutError(operation) from exc


def _face_error_detail(
    code: str,
    message: str,
    diagnostics: dict[str, int | float | bool | str | None] | None = None,
) -> dict[str, object]:
    detail: dict[str, object] = {"code": code, "message": message}
    if diagnostics and settings.environment.lower() != "production":
        detail["diagnostics"] = diagnostics
    return detail


def _face_error_status(code: str, default: int = 422) -> int:
    if code in {"FACE_MODEL_UNAVAILABLE", "LIVENESS_MODEL_UNAVAILABLE"}:
        return 503
    return default


def _face_proof_key() -> bytes:
    return hashlib.sha256(settings.secret_key.encode("utf-8") + b":attendance-face-proof").digest()


def _encode_face_proof(claims: dict[str, object]) -> str:
    payload = base64.urlsafe_b64encode(
        json.dumps(claims, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).rstrip(b"=")
    signature = hmac.new(_face_proof_key(), payload, hashlib.sha256).digest()
    encoded_signature = base64.urlsafe_b64encode(signature).rstrip(b"=")
    return f"{payload.decode('ascii')}.{encoded_signature.decode('ascii')}"


def _decode_face_proof(token: str) -> dict[str, object]:
    try:
        encoded_payload, encoded_signature = token.split(".", 1)
        payload = encoded_payload.encode("ascii")
        signature = base64.urlsafe_b64decode(
            encoded_signature + "=" * (-len(encoded_signature) % 4)
        )
        expected = hmac.new(_face_proof_key(), payload, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            raise ValueError("invalid signature")
        decoded = base64.urlsafe_b64decode(payload + b"=" * (-len(payload) % 4))
        claims = json.loads(decoded)
    except (UnicodeEncodeError, ValueError, json.JSONDecodeError, TypeError) as exc:
        raise HTTPException(
            status_code=422,
            detail=_face_error_detail(
                "FACE_VERIFICATION_TOKEN_INVALID",
                "Face verification has expired or is invalid. Verify your face again.",
            ),
        ) from exc
    if not isinstance(claims, dict):
        raise HTTPException(
            status_code=422,
            detail=_face_error_detail(
                "FACE_VERIFICATION_TOKEN_INVALID",
                "Face verification has expired or is invalid. Verify your face again.",
            ),
        )
    return claims


def _load_challenge_actions(
    db: Session,
    user_id: int,
    challenge_id: str,
    *,
    lock: bool = False,
) -> tuple[LivenessChallenge, list[str]]:
    query = select(LivenessChallenge).where(LivenessChallenge.id == challenge_id)
    if lock:
        query = query.with_for_update()
    challenge = db.scalar(query)
    now = utcnow()
    expires_at = challenge.expires_at if challenge else now
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if (
        challenge is None
        or challenge.user_id != user_id
        or challenge.used_at is not None
        or expires_at <= now
    ):
        raise HTTPException(
            status_code=422,
            detail=_face_error_detail(
                "LIVENESS_CHALLENGE_INVALID",
                "Liveness challenge is invalid, expired, or already used.",
            ),
        )
    try:
        actions = json.loads(challenge.actions_json)
    except (json.JSONDecodeError, TypeError) as exc:
        raise HTTPException(
            status_code=422,
            detail=_face_error_detail(
                "LIVENESS_CHALLENGE_INVALID",
                "Liveness challenge is malformed.",
            ),
        ) from exc
    if (
        not isinstance(actions, list)
        or len(actions) != 2
        or any(not isinstance(action, str) for action in actions)
        or set(actions) != {"blink", "turn_head"}
    ):
        raise HTTPException(
            status_code=422,
            detail=_face_error_detail(
                "LIVENESS_CHALLENGE_INVALID",
                "Liveness challenge is malformed.",
            ),
        )
    return challenge, actions


def _issue_face_proof(
    user_id: int,
    operation: Literal["check_in", "check_out"],
    challenge: LivenessChallenge,
    distance: float,
    face_embedding: bytes,
) -> str:
    now = utcnow()
    challenge_expires_at = challenge.expires_at
    if challenge_expires_at.tzinfo is None:
        challenge_expires_at = challenge_expires_at.replace(tzinfo=timezone.utc)
    expires_at = min(now + _FACE_PROOF_LIFETIME, challenge_expires_at)
    expires_timestamp = int(expires_at.timestamp())
    if expires_timestamp <= int(now.timestamp()):
        raise HTTPException(
            status_code=422,
            detail=_face_error_detail(
                "LIVENESS_CHALLENGE_INVALID",
                "Liveness challenge expired. Start a new verification.",
            ),
        )
    return _encode_face_proof(
        {
            "aud": _FACE_PROOF_AUDIENCE,
            "sub": user_id,
            "challenge_id": challenge.id,
            "operation": operation,
            "face_distance": distance,
            "profile_fingerprint": hashlib.sha256(face_embedding).hexdigest(),
            "exp": expires_timestamp,
        }
    )


def _consume_face_proof(
    db: Session,
    user: User,
    operation: Literal["check_in", "check_out"],
    token: str,
) -> float:
    claims = _decode_face_proof(token)
    expires_at = claims.get("exp")
    distance = claims.get("face_distance")
    challenge_id = claims.get("challenge_id")
    if (
        claims.get("aud") != _FACE_PROOF_AUDIENCE
        or type(claims.get("sub")) is not int
        or claims["sub"] != user.id
        or claims.get("operation") != operation
        or not isinstance(user.face_embedding, bytes)
        or claims.get("profile_fingerprint") != hashlib.sha256(user.face_embedding).hexdigest()
        or type(expires_at) is not int
        or expires_at <= int(utcnow().timestamp())
        or not isinstance(challenge_id, str)
        or not isinstance(distance, (int, float))
        or isinstance(distance, bool)
        or not math.isfinite(distance)
        or not 0 <= distance <= 2
    ):
        raise HTTPException(
            status_code=422,
            detail=_face_error_detail(
                "FACE_VERIFICATION_TOKEN_INVALID",
                "Face verification has expired or is invalid. Verify your face again.",
            ),
        )
    challenge, _actions = _load_challenge_actions(
        db,
        user.id,
        challenge_id,
        lock=True,
    )
    challenge.used_at = utcnow()
    db.flush()
    return float(distance)


async def read_image(image: UploadFile) -> bytes:
    if image.content_type not in {"image/jpeg", "image/png", "image/webp"}:
        raise HTTPException(
            status_code=415,
            detail=_face_error_detail(
                "UNSUPPORTED_IMAGE_TYPE",
                "Upload a JPEG, PNG, or WebP image.",
            ),
        )
    contents = await image.read(settings.max_image_bytes + 1)
    if len(contents) > settings.max_image_bytes:
        raise HTTPException(
            status_code=413,
            detail=_face_error_detail("IMAGE_TOO_LARGE", "The image exceeds the upload limit."),
        )
    logger.debug(
        "face_frame_received content_type=%s size_bytes=%d",
        image.content_type,
        len(contents),
    )
    return contents


async def read_challenge_frames(frames: list[UploadFile]) -> list[bytes]:
    if not 8 <= len(frames) <= 32:
        raise HTTPException(
            status_code=422,
            detail=_face_error_detail(
                "LIVENESS_CAPTURE_INCOMPLETE",
                "Capture 8 to 32 frames during the liveness challenge.",
            ),
        )
    captured: list[bytes] = []
    total_bytes = 0
    for frame in frames:
        content = await read_image(frame)
        total_bytes += len(content)
        if total_bytes > settings.max_liveness_upload_bytes:
            raise HTTPException(
                status_code=413,
                detail=_face_error_detail(
                    "LIVENESS_CAPTURE_TOO_LARGE",
                    "The liveness capture exceeds the total upload limit.",
                ),
            )
        captured.append(content)
    logger.info(
        "liveness_frames_received count=%d total_size_bytes=%d",
        len(captured),
        total_bytes,
    )
    return captured


def _recognition_attempt(db: Session, user_id: int, operation: str, success: bool, reason: str) -> None:
    db.add(
        RecognitionAttempt(
            user_id=user_id,
            operation=operation,
            success=success,
            reason=reason[:120],
        )
    )
    db.commit()


def _check_site_location(
    policy: AttendancePolicy,
    site: Site,
    latitude: float | None,
    longitude: float | None,
    accuracy_meters: float | None,
) -> tuple[bool, float | None, float | None, float | None, float | None]:
    if not policy.require_location:
        return False, None, None, None, None
    if latitude is None or longitude is None or accuracy_meters is None:
        raise HTTPException(
            status_code=422,
            detail=_face_error_detail(
                "GPS_LOCATION_REQUIRED",
                "Location coordinates and accuracy are required.",
            ),
        )
    if not all(isfinite(value) for value in (latitude, longitude, accuracy_meters)):
        raise HTTPException(
            status_code=422,
            detail=_face_error_detail(
                "GPS_COORDINATES_INVALID",
                "Location coordinates and accuracy must be finite numbers.",
            ),
        )
    max_accuracy = min(policy.max_gps_accuracy_meters, settings.max_gps_accuracy_meters)
    if accuracy_meters > max_accuracy:
        logger.warning("location_verification_failed code=GPS_ACCURACY_INSUFFICIENT")
        raise HTTPException(
            status_code=422,
            detail=_face_error_detail(
                "GPS_ACCURACY_INSUFFICIENT",
                f"GPS accuracy must be within {max_accuracy:.0f} meters.",
            ),
        )
    distance = distance_meters(latitude, longitude, site.latitude, site.longitude)
    if distance > site.radius_meters:
        logger.warning("location_verification_failed code=OUTSIDE_GEOFENCE")
        raise HTTPException(
            status_code=403,
            detail=_face_error_detail(
                "OUTSIDE_GEOFENCE",
                f"Outside the authorized geofence ({distance:.0f} m away).",
            ),
        )
    logger.info("location_verification_passed")
    return True, latitude, longitude, accuracy_meters, distance


def _attendance_payload(
    record: AttendanceRecord,
    policy: AttendancePolicy,
    **related: object,
) -> dict[str, object]:
    payload = {column.name: getattr(record, column.name) for column in AttendanceRecord.__table__.columns}
    payload.update(attendance_metrics(record, policy))
    payload.update(related)
    return payload


def _assert_site_access(user: User, site: Site, db: Session) -> None:
    if site.department_ids and user.role != Role.ADMIN.value:
        eligible_departments = (
            set(managed_department_ids(db, user))
            if user.role == Role.MANAGER.value
            else ({user.department_id} if user.department_id is not None else set())
        )
        if not eligible_departments.intersection(site.department_ids):
            raise HTTPException(
                status_code=403,
                detail="This attendance location is not assigned to your department",
            )


def _policy_for_organization(db: Session, organization_id: int) -> AttendancePolicy:
    policy = db.scalar(select(AttendancePolicy).where(AttendancePolicy.organization_id == organization_id))
    if policy is None:
        raise HTTPException(status_code=409, detail="Attendance policy is not configured")
    return policy


def _holidays_between(
    db: Session,
    organization_id: int,
    first_day: date,
    last_day: date,
) -> set[date]:
    return set(
        db.scalars(
            select(AttendanceHoliday.holiday_date).where(
                AttendanceHoliday.organization_id == organization_id,
                AttendanceHoliday.holiday_date >= first_day,
                AttendanceHoliday.holiday_date <= last_day,
            )
        )
    )


def _as_organization_utc(value: datetime, policy: AttendancePolicy) -> datetime:
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo(policy.timezone))
    return value.astimezone(timezone.utc)


async def _verify_live_face(
    user: User,
    policy: AttendancePolicy,
    challenge_id: str | None,
    frames: list[UploadFile] | None,
    db: Session,
    operation: Literal["check_in", "check_out"],
    face_verification_token: str | None = None,
) -> float | None:
    if not policy.require_face:
        return None
    if user.face_embedding is None or user.face_consent_at is None:
        raise HTTPException(
            status_code=409,
            detail=_face_error_detail(
                "FACE_PROFILE_REQUIRED",
                "Enroll your face with consent before attendance.",
            ),
        )
    if face_verification_token is None and (challenge_id is None or frames is None):
        raise HTTPException(
            status_code=422,
            detail=_face_error_detail(
                "LIVENESS_CHALLENGE_REQUIRED",
                "A live liveness challenge is required.",
            ),
        )
    liveness_diagnostics: dict[str, int | float | bool | str | None] = {}
    processing_started = time.perf_counter()
    processing_deadline = time.monotonic() + settings.face_processing_timeout_seconds
    try:
        if face_verification_token is not None:
            if operation not in {"check_in", "check_out"}:
                raise HTTPException(
                    status_code=422,
                    detail=_face_error_detail(
                        "FACE_VERIFICATION_TOKEN_INVALID",
                        "Face verification is not valid for this attendance action.",
                    ),
                )
            distance = _consume_face_proof(
                db,
                user,
                operation,
                face_verification_token,
            )
        else:
            if challenge_id is None or frames is None:
                raise HTTPException(
                    status_code=422,
                    detail=_face_error_detail(
                        "LIVENESS_CHALLENGE_REQUIRED",
                        "A live liveness challenge is required.",
                    ),
                )
            actions = _consume_challenge(db, user.id, challenge_id)
            frame_bytes = await read_challenge_frames(frames)
            verification_frame = await _run_face_processing(
                verify_liveness_challenge,
                frame_bytes,
                actions,
                deadline=processing_deadline,
                operation="liveness",
                diagnostics=liveness_diagnostics,
            )
            distance = await _run_face_processing(
                compare_encrypted_embedding,
                verification_frame,
                user.face_embedding,
                deadline=processing_deadline,
                operation="identity_matching",
                diagnostics=liveness_diagnostics,
            )
    except FaceProcessingTimeoutError as exc:
        logger.warning(
            "face_processing_timeout operation=%s phase=%s timeout_seconds=%.1f total_ms=%.1f",
            operation,
            exc.operation,
            settings.face_processing_timeout_seconds,
            (time.perf_counter() - processing_started) * 1000,
        )
        _recognition_attempt(db, user.id, operation, False, "processing_timeout")
        raise HTTPException(
            status_code=504,
            detail=_face_error_detail(
                "FACE_PROCESSING_TIMEOUT",
                "Face verification took too long. No attendance was recorded; please retry.",
            ),
        ) from exc
    except LivenessVerificationError as exc:
        logger.warning(
            "face_verification_failed operation=%s liveness=%s code=%s "
            "frames_received=%s frames_decoded=%s frames_with_face=%s frames_with_both_eyes=%s",
            operation,
            exc.status,
            exc.code,
            exc.diagnostics.get("frames_received"),
            exc.diagnostics.get("frames_decoded"),
            exc.diagnostics.get("frames_with_face"),
            exc.diagnostics.get("frames_with_both_eyes"),
        )
        _recognition_attempt(db, user.id, operation, False, f"liveness_{exc.status}")
        status_code = 403 if exc.status == "failed" else _face_error_status(exc.code)
        raise HTTPException(
            status_code=status_code,
            detail=_face_error_detail(
                exc.code,
                str(exc),
                exc.diagnostics or liveness_diagnostics,
            ),
        ) from exc
    except FaceSpoofDetectedError as exc:
        logger.warning("face_verification_failed operation=%s code=%s", operation, exc.code)
        _recognition_attempt(db, user.id, operation, False, "liveness_inconclusive")
        raise HTTPException(
            status_code=_face_error_status(exc.code),
            detail=_face_error_detail(exc.code, str(exc)),
        ) from exc
    except FaceVerificationError as exc:
        logger.warning("face_verification_failed operation=%s code=%s", operation, exc.code)
        _recognition_attempt(db, user.id, operation, False, f"verification_{exc.code.lower()}")
        raise HTTPException(
            status_code=_face_error_status(exc.code),
            detail=_face_error_detail(exc.code, str(exc)),
        ) from exc
    except HTTPException:
        _recognition_attempt(db, user.id, operation, False, "challenge_rejected")
        raise
    if distance > policy.face_distance_threshold:
        logger.warning("face_verification_failed operation=%s code=FACE_MISMATCH", operation)
        _recognition_attempt(db, user.id, operation, False, "face_mismatch")
        raise HTTPException(
            status_code=403,
            detail=_face_error_detail(
                "FACE_MISMATCH",
                "Face verification did not match the enrolled profile.",
            ),
        )
    db.add(RecognitionAttempt(user_id=user.id, operation=operation, success=True, reason="verified"))
    db.flush()
    logger.info(
        "face_identity_verified operation=%s total_ms=%.1f",
        operation,
        (time.perf_counter() - processing_started) * 1000,
    )
    return distance


def _consume_challenge(
    db: Session,
    user_id: int,
    challenge_id: str,
) -> list[str]:
    challenge, actions = _load_challenge_actions(db, user_id, challenge_id, lock=True)
    challenge.used_at = utcnow()
    db.commit()
    return actions


@router.post("/liveness/challenge")
def create_liveness_challenge(
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    recent_challenges = db.scalar(
        select(func.count(LivenessChallenge.id)).where(
            LivenessChallenge.user_id == user.id,
            LivenessChallenge.created_at >= utcnow() - timedelta(minutes=5),
        )
    ) or 0
    if recent_challenges >= 10:
        raise HTTPException(status_code=429, detail="Too many liveness challenges. Try again later.")
    actions = secrets.SystemRandom().sample(["blink", "turn_head"], 2)
    challenge = LivenessChallenge(
        id=str(uuid.uuid4()),
        user_id=user.id,
        actions_json=json.dumps(actions),
        expires_at=utcnow() + timedelta(minutes=2),
    )
    db.add(challenge)
    db.commit()
    prompts = {
        "blink": "Keep your eyes open, then blink naturally when prompted",
        "turn_head": "Face forward, turn clearly to one side, then face forward again",
    }
    return {
        "challenge_id": challenge.id,
        "actions": [{"action": action, "prompt": prompts[action]} for action in actions],
        "expires_in_seconds": 120,
    }


@router.post("/verify-face")
async def verify_face_before_location(
    challenge_id: str = Form(...),
    operation: Literal["check_in", "check_out"] = Form(...),
    frames: list[UploadFile] = File(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if user.face_embedding is None or user.face_consent_at is None:
        raise HTTPException(
            status_code=409,
            detail=_face_error_detail(
                "FACE_PROFILE_REQUIRED",
                "Enroll your face with consent before attendance.",
            ),
        )
    policy = _policy_for_organization(db, user.organization_id)
    challenge: LivenessChallenge | None = None
    liveness_diagnostics: dict[str, int | float | bool | str | None] = {}
    processing_started = time.perf_counter()
    processing_deadline = time.monotonic() + settings.face_processing_timeout_seconds
    try:
        challenge, actions = _load_challenge_actions(db, user.id, challenge_id)
        frame_bytes = await read_challenge_frames(frames)
        logger.info(
            "face_preflight_received operation=%s frame_count=%d",
            operation,
            len(frame_bytes),
        )
        verification_frame = await _run_face_processing(
            verify_liveness_challenge,
            frame_bytes,
            actions,
            deadline=processing_deadline,
            operation="liveness",
            diagnostics=liveness_diagnostics,
        )
        distance = await _run_face_processing(
            compare_encrypted_embedding,
            verification_frame,
            user.face_embedding,
            deadline=processing_deadline,
            operation="identity_matching",
            diagnostics=liveness_diagnostics,
        )
    except FaceProcessingTimeoutError as exc:
        logger.warning(
            "face_processing_timeout operation=%s phase=%s timeout_seconds=%.1f total_ms=%.1f",
            operation,
            exc.operation,
            settings.face_processing_timeout_seconds,
            (time.perf_counter() - processing_started) * 1000,
        )
        _recognition_attempt(db, user.id, operation, False, "processing_timeout")
        raise HTTPException(
            status_code=504,
            detail=_face_error_detail(
                "FACE_PROCESSING_TIMEOUT",
                "Face verification took too long. No attendance was recorded; please retry.",
            ),
        ) from exc
    except LivenessVerificationError as exc:
        logger.warning(
            "face_preflight_failed operation=%s result=%s code=%s "
            "frames_received=%s frames_decoded=%s frames_with_face=%s frames_with_both_eyes=%s",
            operation,
            exc.status,
            exc.code,
            exc.diagnostics.get("frames_received"),
            exc.diagnostics.get("frames_decoded"),
            exc.diagnostics.get("frames_with_face"),
            exc.diagnostics.get("frames_with_both_eyes"),
        )
        _recognition_attempt(db, user.id, operation, False, f"liveness_{exc.status}")
        status_code = 403 if exc.status == "failed" else _face_error_status(exc.code)
        raise HTTPException(
            status_code=status_code,
            detail=_face_error_detail(
                exc.code,
                str(exc),
                exc.diagnostics or liveness_diagnostics,
            ),
        ) from exc
    except FaceSpoofDetectedError as exc:
        logger.warning("face_preflight_failed operation=%s code=%s", operation, exc.code)
        _recognition_attempt(db, user.id, operation, False, "liveness_inconclusive")
        raise HTTPException(
            status_code=_face_error_status(exc.code),
            detail=_face_error_detail(exc.code, str(exc)),
        ) from exc
    except FaceVerificationError as exc:
        logger.warning("face_preflight_failed operation=%s code=%s", operation, exc.code)
        _recognition_attempt(
            db,
            user.id,
            operation,
            False,
            f"verification_{exc.code.lower()}",
        )
        raise HTTPException(
            status_code=_face_error_status(exc.code),
            detail=_face_error_detail(exc.code, str(exc)),
        ) from exc
    except HTTPException as exc:
        logger.warning(
            "face_preflight_rejected operation=%s status=%d",
            operation,
            exc.status_code,
        )
        _recognition_attempt(db, user.id, operation, False, "challenge_rejected")
        raise

    if distance > policy.face_distance_threshold:
        logger.warning("face_preflight_failed operation=%s code=FACE_MISMATCH", operation)
        _recognition_attempt(db, user.id, operation, False, "face_mismatch")
        raise HTTPException(
            status_code=403,
            detail=_face_error_detail(
                "FACE_MISMATCH",
                "Face verification did not match the enrolled profile.",
            ),
        )
    if challenge is None:
        raise RuntimeError("Validated liveness challenge was not loaded")
    token = _issue_face_proof(
        user.id,
        operation,
        challenge,
        distance,
        user.face_embedding,
    )
    logger.info("face_preflight_passed operation=%s", operation)
    response: dict[str, object] = {
        "face_verified": True,
        "liveness_verified": True,
        "verification_token": token,
    }
    if settings.environment.lower() != "production":
        response["diagnostics"] = liveness_diagnostics
    logger.info(
        "face_preflight_passed operation=%s total_ms=%.1f",
        operation,
        (time.perf_counter() - processing_started) * 1000,
    )
    return response


@router.post("/enroll")
async def enroll_face(
    challenge_id: str = Form(...),
    consent: bool = Form(...),
    frames: list[UploadFile] = File(...),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if not consent:
        _recognition_attempt(db, user.id, "enrollment", False, "consent_missing")
        raise HTTPException(
            status_code=422,
            detail=_face_error_detail(
                "BIOMETRIC_CONSENT_REQUIRED",
                "Explicit biometric consent is required.",
            ),
        )
    if user.face_embedding is not None:
        _recognition_attempt(db, user.id, "enrollment", False, "already_enrolled")
        raise HTTPException(
            status_code=409,
            detail=_face_error_detail(
                "FACE_PROFILE_EXISTS",
                "Delete your existing face profile before enrolling again.",
            ),
        )
    liveness_diagnostics: dict[str, int | float | bool | str | None] = {}
    processing_started = time.perf_counter()
    processing_deadline = time.monotonic() + settings.face_processing_timeout_seconds
    try:
        actions = _consume_challenge(db, user.id, challenge_id)
        frame_bytes = await read_challenge_frames(frames)
        verification_frame = await _run_face_processing(
            verify_liveness_challenge,
            frame_bytes,
            actions,
            deadline=processing_deadline,
            operation="liveness",
            diagnostics=liveness_diagnostics,
        )
        embedding = await _run_face_processing(
            create_encrypted_embedding,
            verification_frame,
            deadline=processing_deadline,
            operation="embedding_creation",
            diagnostics=liveness_diagnostics,
        )
        db.execute(
            select(Organization.id)
            .where(Organization.id == user.organization_id)
            .with_for_update()
        )
        existing_profiles = db.scalars(
            select(FaceProfile.encrypted_embedding)
            .join(User, User.id == FaceProfile.user_id)
            .where(
                User.organization_id == user.organization_id,
                User.id != user.id,
                User.is_active.is_(True),
            )
        )
        for existing in existing_profiles:
            if existing and await _run_face_processing(
                encrypted_embedding_distance,
                embedding,
                existing,
                deadline=processing_deadline,
                operation="duplicate_profile_check",
            ) <= settings.face_distance_threshold:
                raise HTTPException(
                    status_code=409,
                    detail=_face_error_detail(
                        "FACE_PROFILE_ALREADY_IN_USE",
                        "This face profile is already enrolled to another account.",
                    ),
                )
        user.face_embedding = embedding
        user.face_consent_at = utcnow()
        db.add(RecognitionAttempt(user_id=user.id, operation="enrollment", success=True, reason="verified"))
        db.commit()
        logger.info(
            "face_profile_enrollment_saved total_ms=%.1f",
            (time.perf_counter() - processing_started) * 1000,
        )
    except FaceProcessingTimeoutError as exc:
        logger.warning(
            "face_processing_timeout operation=enrollment phase=%s timeout_seconds=%.1f total_ms=%.1f",
            exc.operation,
            settings.face_processing_timeout_seconds,
            (time.perf_counter() - processing_started) * 1000,
        )
        _recognition_attempt(db, user.id, "enrollment", False, "processing_timeout")
        raise HTTPException(
            status_code=504,
            detail=_face_error_detail(
                "FACE_PROCESSING_TIMEOUT",
                "Face enrollment took too long. No face profile was saved; please retry.",
            ),
        ) from exc
    except LivenessVerificationError as exc:
        logger.warning(
            "face_enrollment_failed liveness=%s code=%s "
            "frames_received=%s frames_decoded=%s frames_with_face=%s frames_with_both_eyes=%s",
            exc.status,
            exc.code,
            exc.diagnostics.get("frames_received"),
            exc.diagnostics.get("frames_decoded"),
            exc.diagnostics.get("frames_with_face"),
            exc.diagnostics.get("frames_with_both_eyes"),
        )
        _recognition_attempt(db, user.id, "enrollment", False, f"liveness_{exc.status}")
        status_code = 403 if exc.status == "failed" else _face_error_status(exc.code)
        raise HTTPException(
            status_code=status_code,
            detail=_face_error_detail(
                exc.code,
                str(exc),
                exc.diagnostics or liveness_diagnostics,
            ),
        ) from exc
    except FaceSpoofDetectedError as exc:
        logger.warning("face_enrollment_failed code=%s", exc.code)
        _recognition_attempt(db, user.id, "enrollment", False, "liveness_inconclusive")
        raise HTTPException(
            status_code=_face_error_status(exc.code),
            detail=_face_error_detail(exc.code, str(exc)),
        ) from exc
    except FaceVerificationError as exc:
        logger.warning("face_enrollment_failed code=%s", exc.code)
        _recognition_attempt(db, user.id, "enrollment", False, f"verification_{exc.code.lower()}")
        raise HTTPException(
            status_code=_face_error_status(exc.code),
            detail=_face_error_detail(exc.code, str(exc)),
        ) from exc
    except HTTPException as exc:
        logger.warning("face_enrollment_rejected status=%d", exc.status_code)
        reason = "duplicate_profile" if exc.status_code == 409 else "challenge_rejected"
        _recognition_attempt(db, user.id, "enrollment", False, reason)
        raise
    response: dict[str, object] = {"face_enrolled": True}
    if settings.environment.lower() != "production":
        response["diagnostics"] = liveness_diagnostics
    return response


@router.delete("/face-profile", status_code=status.HTTP_204_NO_CONTENT)
def delete_face_profile(
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> None:
    user.face_embedding = None
    user.face_consent_at = None
    db.commit()


@router.post("/check-in", response_model=AttendanceResponse, status_code=status.HTTP_201_CREATED)
async def check_in(
    site_id: int = Form(...),
    latitude: float | None = Form(default=None, ge=-90, le=90),
    longitude: float | None = Form(default=None, ge=-180, le=180),
    accuracy_meters: float | None = Form(default=None, gt=0),
    challenge_id: str | None = Form(default=None),
    frames: list[UploadFile] | None = File(default=None),
    face_verification_token: str | None = Form(default=None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> AttendanceRecord:
    policy = _policy_for_organization(db, user.organization_id)
    site = db.scalar(
        select(Site).where(
            Site.id == site_id, Site.organization_id == user.organization_id, Site.is_active
        )
    )
    if site is None:
        raise HTTPException(status_code=404, detail="Active attendance site not found")
    _assert_site_access(user, site, db)

    face_distance = await _verify_live_face(
        user,
        policy,
        challenge_id,
        frames,
        db,
        "check_in",
        face_verification_token,
    )
    location_verified, latitude, longitude, accuracy_meters, distance = _check_site_location(
        policy, site, latitude, longitude, accuracy_meters
    )
    face_verified = face_distance is not None

    now = datetime.now(timezone.utc)
    record = AttendanceRecord(
        organization_id=user.organization_id,
        user_id=user.id,
        site_id=site.id,
        work_date=organization_today(policy, now).isoformat(),
        checked_in_at=now,
        latitude=latitude,
        longitude=longitude,
        gps_accuracy_meters=accuracy_meters,
        check_in_distance_meters=distance,
        face_distance=face_distance,
        face_verified=face_verified,
        location_verified=location_verified,
    )
    if location_verified and (
        latitude is None or longitude is None or accuracy_meters is None or distance is None
    ):
        raise HTTPException(status_code=422, detail="Verified location data is incomplete")
    record.location_verifications.append(
        LocationVerification(
            user=user,
            site=site,
            action="check_in",
            latitude=latitude,
            longitude=longitude,
            accuracy_meters=accuracy_meters,
            distance_meters=distance,
            verified=location_verified,
        )
    )
    db.add(record)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Attendance has already been recorded today") from exc
    db.refresh(record)
    logger.info("attendance_record_saved operation=check_in")
    return _attendance_payload(record, policy)


@router.post("/check-out", response_model=AttendanceResponse)
async def check_out(
    latitude: float | None = Form(default=None, ge=-90, le=90),
    longitude: float | None = Form(default=None, ge=-180, le=180),
    accuracy_meters: float | None = Form(default=None, gt=0),
    challenge_id: str | None = Form(default=None),
    frames: list[UploadFile] | None = File(default=None),
    face_verification_token: str | None = Form(default=None),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> AttendanceRecord:
    policy = _policy_for_organization(db, user.organization_id)
    today = organization_today(policy).isoformat()
    record = db.scalar(
        select(AttendanceRecord).where(
            AttendanceRecord.user_id == user.id,
            AttendanceRecord.work_date == today,
        ).with_for_update()
    )
    if record is None:
        raise HTTPException(status_code=404, detail="No check-in was found for today")
    if record.checked_out_at is not None:
        raise HTTPException(status_code=409, detail="You have already checked out today")
    site = db.get(Site, record.site_id)
    if site is None or not site.is_active:
        raise HTTPException(status_code=409, detail="Attendance policy or check-in location is unavailable")
    face_distance = await _verify_live_face(
        user,
        policy,
        challenge_id,
        frames,
        db,
        "check_out",
        face_verification_token,
    )
    location_verified, latitude, longitude, accuracy_meters, distance = _check_site_location(
        policy, site, latitude, longitude, accuracy_meters
    )
    checked_out_at = utcnow()
    checked_in_at = record.checked_in_at
    if checked_in_at.tzinfo is None:
        checked_in_at = checked_in_at.replace(tzinfo=timezone.utc)
    if checked_out_at <= checked_in_at:
        raise HTTPException(status_code=422, detail="Check-out time must be after check-in time")
    result = db.execute(
        update(AttendanceRecord)
        .where(
            AttendanceRecord.id == record.id,
            AttendanceRecord.checked_out_at.is_(None),
        )
        .values(
            checked_out_at=checked_out_at,
            check_out_latitude=latitude,
            check_out_longitude=longitude,
            check_out_gps_accuracy_meters=accuracy_meters,
            check_out_distance_meters=distance,
            check_out_location_verified=location_verified,
            face_verified=record.face_verified or face_distance is not None,
            face_distance=face_distance if face_distance is not None else record.face_distance,
        )
    )
    if result.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="Attendance has already been checked out")
    if location_verified and (
        latitude is None or longitude is None or accuracy_meters is None or distance is None
    ):
        db.rollback()
        raise HTTPException(status_code=422, detail="Verified location data is incomplete")
    db.add(
        LocationVerification(
            attendance=record,
            user=user,
            site=site,
            action="check_out",
            latitude=latitude,
            longitude=longitude,
            accuracy_meters=accuracy_meters,
            distance_meters=distance,
            verified=location_verified,
        )
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Attendance has already been checked out") from exc
    db.refresh(record)
    logger.info("attendance_record_saved operation=check_out")
    return _attendance_payload(record, policy)


@router.get("/records", response_model=list[AttendanceResponse])
def records(
    mine: bool = Query(default=False),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    policy = _policy_for_organization(db, user.organization_id)
    query = (
        select(AttendanceRecord, User.full_name, User.email, Site.name)
        .join(User, AttendanceRecord.user_id == User.id)
        .join(Site, AttendanceRecord.site_id == Site.id)
        .where(AttendanceRecord.organization_id == user.organization_id)
    )
    if mine or user.role not in ("admin", "manager"):
        query = query.where(AttendanceRecord.user_id == user.id)
    elif user.role == "manager":
        department_ids = managed_department_ids(db, user)
        if not department_ids:
            return []
        query = query.where(User.department_id.in_(department_ids))
    rows = db.execute(query.order_by(AttendanceRecord.checked_in_at.desc()).limit(500))
    return [
        _attendance_payload(
            record,
            policy,
            full_name=full_name,
            email=email,
            site_name=site_name,
        )
        for record, full_name, email, site_name in rows
    ]


@router.get("/monthly")
def monthly_attendance(
    month: str | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    policy = _policy_for_organization(db, user.organization_id)
    today = organization_today(policy)
    try:
        first_day = date.fromisoformat(f"{month or today.strftime('%Y-%m')}-01")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Month must use YYYY-MM format") from exc
    if first_day > today.replace(day=1):
        raise HTTPException(status_code=422, detail="Future months are not available")
    if first_day.month == 12:
        next_month = date(first_day.year + 1, 1, 1)
    else:
        next_month = date(first_day.year, first_day.month + 1, 1)
    last_day = min(today, next_month - timedelta(days=1))
    holidays = _holidays_between(db, user.organization_id, first_day, last_day)
    rows = db.scalars(
        select(AttendanceRecord)
        .where(
            AttendanceRecord.user_id == user.id,
            AttendanceRecord.work_date >= first_day.isoformat(),
            AttendanceRecord.work_date <= last_day.isoformat(),
        )
        .order_by(AttendanceRecord.work_date.desc())
    )
    records_found = list(rows)
    scheduled_days = [
        first_day + timedelta(days=day_offset)
        for day_offset in range((last_day - first_day).days + 1)
        if is_working_day(first_day + timedelta(days=day_offset), holidays)
    ]
    elapsed_working_days = sum(day < today for day in scheduled_days)
    scheduled_day_set = set(scheduled_days)
    present_dates = {date.fromisoformat(record.work_date) for record in records_found}
    absent_days = sum(day < today and day not in present_dates for day in scheduled_days)
    record_payloads = [_attendance_payload(record, policy) for record in records_found]
    scheduled_payloads = [
        payload
        for record, payload in zip(records_found, record_payloads)
        if date.fromisoformat(record.work_date) in scheduled_day_set
    ]
    completed_payloads = [
        payload
        for record, payload in zip(records_found, record_payloads)
        if date.fromisoformat(record.work_date) in scheduled_day_set
        and date.fromisoformat(record.work_date) < today
    ]
    full_days = sum(item["day_status"] == "full_day" for item in scheduled_payloads)
    half_days = sum(item["day_status"] == "half_day" for item in scheduled_payloads)
    incomplete_days = sum(item["day_status"] == "incomplete" for item in scheduled_payloads)
    late_days = sum(item["late_minutes"] > 0 for item in scheduled_payloads)
    early_departure_days = sum(item["early_departure_minutes"] > 0 for item in scheduled_payloads)
    attendance_units = sum(
        1.0 if item["day_status"] == "full_day" else
        0.5 if item["day_status"] == "half_day" else 0.0
        for item in completed_payloads
    )
    return {
        "month": first_day.strftime("%Y-%m"),
        "today": today.isoformat(),
        "timezone": policy.timezone,
        "attendance_days": len(records_found),
        "working_days_so_far": elapsed_working_days,
        "elapsed_working_days": elapsed_working_days,
        "full_days": full_days,
        "half_days": half_days,
        "incomplete_days": incomplete_days,
        "late_days": late_days,
        "early_departure_days": early_departure_days,
        "absent_days": absent_days,
        "attendance_percentage": (
            round(attendance_units * 100 / elapsed_working_days, 1)
            if elapsed_working_days
            else 0
        ),
        "holidays": sorted(day.isoformat() for day in holidays),
        "records": record_payloads,
    }


@router.post("/corrections", status_code=status.HTTP_201_CREATED)
def request_correction(
    payload: CorrectionCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if payload.requested_check_in is None and payload.requested_check_out is None:
        raise HTTPException(status_code=422, detail="Provide at least one requested time correction")
    record = db.scalar(
        select(AttendanceRecord).where(
            AttendanceRecord.id == payload.attendance_id,
            AttendanceRecord.user_id == user.id,
            AttendanceRecord.organization_id == user.organization_id,
        )
    )
    if record is None:
        raise HTTPException(status_code=404, detail="Attendance record not found")
    correction = AttendanceCorrectionRequest(
        organization_id=user.organization_id,
        user_id=user.id,
        attendance_id=record.id,
        reason=payload.reason,
        requested_check_in=payload.requested_check_in,
        requested_check_out=payload.requested_check_out,
    )
    db.add(correction)
    db.commit()
    return {"id": correction.id, "status": correction.status, "created_at": correction.created_at}


@router.post("/manual-exceptions", status_code=status.HTTP_201_CREATED)
def request_manual_attendance_exception(
    payload: ManualAttendanceExceptionCreate,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    if user.role not in (Role.EMPLOYEE.value, Role.STUDENT.value):
        raise HTTPException(
            status_code=403,
            detail="Only employees and students may request a manual attendance review",
        )

    policy = _policy_for_organization(db, user.organization_id)
    if payload.requested_work_date > organization_today(policy):
        raise HTTPException(status_code=422, detail="Manual attendance cannot be requested for a future date")

    requested_check_in = _as_organization_utc(payload.requested_check_in, policy)
    if requested_check_in.astimezone(ZoneInfo(policy.timezone)).date() != payload.requested_work_date:
        raise HTTPException(
            status_code=422,
            detail="Requested check-in time must fall on the requested attendance date",
        )
    if requested_check_in > utcnow():
        raise HTTPException(status_code=422, detail="Requested check-in time cannot be in the future")

    site = db.scalar(
        select(Site).where(
            Site.id == payload.requested_site_id,
            Site.organization_id == user.organization_id,
            Site.is_active,
        )
    )
    if site is None:
        raise HTTPException(status_code=404, detail="Active attendance site not found")
    _assert_site_access(user, site, db)

    existing_record = db.scalar(
        select(AttendanceRecord.id).where(
            AttendanceRecord.user_id == user.id,
            AttendanceRecord.organization_id == user.organization_id,
            AttendanceRecord.work_date == payload.requested_work_date.isoformat(),
        )
    )
    if existing_record is not None:
        raise HTTPException(status_code=409, detail="Attendance is already recorded for this date")
    existing_request = db.scalar(
        select(AttendanceCorrectionRequest.id).where(
            AttendanceCorrectionRequest.user_id == user.id,
            AttendanceCorrectionRequest.request_type == "manual_exception",
            AttendanceCorrectionRequest.requested_work_date == payload.requested_work_date,
            AttendanceCorrectionRequest.status == "pending",
        )
    )
    if existing_request is not None:
        raise HTTPException(status_code=409, detail="A manual attendance request is already pending for this date")

    request = AttendanceCorrectionRequest(
        organization_id=user.organization_id,
        user_id=user.id,
        attendance_id=None,
        request_type="manual_exception",
        reason=payload.reason,
        requested_check_in=requested_check_in,
        requested_work_date=payload.requested_work_date,
        requested_site_id=site.id,
    )
    db.add(request)
    db.flush()
    db.add(
        AuditLog(
            organization_id=user.organization_id,
            actor_id=user.id,
            action="attendance_manual_exception.submitted",
            target_type="manual_attendance_exception",
            target_id=str(request.id),
        )
    )
    db.commit()
    return {
        "id": request.id,
        "request_type": request.request_type,
        "status": request.status,
        "created_at": request.created_at,
    }


@router.get("/corrections")
def list_corrections(
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, object]]:
    query = select(
        AttendanceCorrectionRequest,
        User.full_name,
        User.email,
        Site.name,
    ).join(User, User.id == AttendanceCorrectionRequest.user_id).where(
        AttendanceCorrectionRequest.organization_id == user.organization_id
    ).outerjoin(Site, Site.id == AttendanceCorrectionRequest.requested_site_id)
    if user.role not in ("admin", "manager"):
        query = query.where(AttendanceCorrectionRequest.user_id == user.id)
    elif user.role == "manager":
        department_ids = managed_department_ids(db, user)
        if not department_ids:
            return []
        query = query.where(User.department_id.in_(department_ids))
    requests = db.execute(
        query.order_by(AttendanceCorrectionRequest.created_at.desc()).limit(500)
    )
    return [
        {
            "id": item.id,
            "request_type": item.request_type,
            "attendance_id": item.attendance_id,
            "user_id": item.user_id,
            "full_name": full_name,
            "email": email,
            "reason": item.reason,
            "requested_check_in": item.requested_check_in,
            "requested_check_out": item.requested_check_out,
            "requested_work_date": item.requested_work_date,
            "requested_site_id": item.requested_site_id,
            "requested_site_name": site_name,
            "status": item.status,
            "created_at": item.created_at,
            "reviewed_at": item.reviewed_at,
        }
        for item, full_name, email, site_name in requests
    ]


@router.post("/corrections/{request_id}/review")
def review_correction(
    request_id: int,
    payload: CorrectionReview,
    actor: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    correction = db.scalar(
        select(AttendanceCorrectionRequest).where(
            AttendanceCorrectionRequest.id == request_id,
            AttendanceCorrectionRequest.organization_id == actor.organization_id,
        )
    )
    if correction is None:
        raise HTTPException(status_code=404, detail="Correction request not found")
    if actor.role == "manager":
        department_ids = managed_department_ids(db, actor)
        owner = db.get(User, correction.user_id)
        if owner is None or owner.department_id not in department_ids:
            raise HTTPException(status_code=403, detail="You may review requests only for assigned departments")
    if correction.status != "pending":
        raise HTTPException(status_code=409, detail="Correction request has already been reviewed")
    if correction.user_id == actor.id:
        raise HTTPException(status_code=403, detail="You cannot review your own correction request")

    now = utcnow()
    if payload.approve and correction.request_type == "manual_exception":
        owner = db.get(User, correction.user_id)
        if owner is None or owner.organization_id != actor.organization_id or not owner.is_active:
            raise HTTPException(status_code=409, detail="Attendance requester is unavailable")
        if (
            correction.requested_work_date is None
            or correction.requested_check_in is None
            or correction.requested_site_id is None
        ):
            raise HTTPException(status_code=409, detail="Manual attendance request is incomplete")
        policy = _policy_for_organization(db, actor.organization_id)
        requested_check_in = _as_organization_utc(correction.requested_check_in, policy)
        if requested_check_in.astimezone(ZoneInfo(policy.timezone)).date() != correction.requested_work_date:
            raise HTTPException(status_code=409, detail="Requested check-in time no longer matches the attendance date")
        site = db.scalar(
            select(Site).where(
                Site.id == correction.requested_site_id,
                Site.organization_id == actor.organization_id,
                Site.is_active,
            )
        )
        if site is None:
            raise HTTPException(status_code=409, detail="Requested attendance site is unavailable")
        _assert_site_access(owner, site, db)
        existing_record = db.scalar(
            select(AttendanceRecord.id).where(
                AttendanceRecord.user_id == owner.id,
                AttendanceRecord.organization_id == owner.organization_id,
                AttendanceRecord.work_date == correction.requested_work_date.isoformat(),
            )
        )
        if existing_record is not None:
            raise HTTPException(status_code=409, detail="Attendance is already recorded for this date")
        record = AttendanceRecord(
            organization_id=owner.organization_id,
            user_id=owner.id,
            site_id=site.id,
            work_date=correction.requested_work_date.isoformat(),
            checked_in_at=requested_check_in,
            record_source="manual_exception",
            face_verified=False,
            location_verified=False,
        )
        db.add(record)
        db.flush()
        correction.attendance_id = record.id
    elif payload.approve:
        record = db.get(AttendanceRecord, correction.attendance_id)
        if record is None or record.user_id != correction.user_id:
            raise HTTPException(status_code=409, detail="Attendance record is unavailable")
        policy = _policy_for_organization(db, actor.organization_id)
        requested_check_in = (
            _as_organization_utc(correction.requested_check_in, policy)
            if correction.requested_check_in is not None
            else None
        )
        requested_check_out = (
            _as_organization_utc(correction.requested_check_out, policy)
            if correction.requested_check_out is not None
            else None
        )
        check_in_time = requested_check_in or _as_organization_utc(record.checked_in_at, policy)
        check_out_time = requested_check_out
        if check_out_time is None and record.checked_out_at is not None:
            check_out_time = _as_organization_utc(record.checked_out_at, policy)
        expected_day = date.fromisoformat(record.work_date)
        if check_in_time.astimezone(ZoneInfo(policy.timezone)).date() != expected_day:
            raise HTTPException(status_code=422, detail="Corrected check-in must remain on the attendance work date")
        if check_out_time is not None and check_out_time.astimezone(ZoneInfo(policy.timezone)).date() != expected_day:
            raise HTTPException(status_code=422, detail="Corrected check-out must remain on the attendance work date")
        if check_out_time is not None and check_out_time <= check_in_time:
            raise HTTPException(status_code=422, detail="Check-out time must be after check-in time")
        if requested_check_in is not None:
            record.checked_in_at = requested_check_in
        if requested_check_out is not None:
            record.checked_out_at = requested_check_out
    correction.status = "approved" if payload.approve else "rejected"
    correction.reviewer_id = actor.id
    correction.reviewed_at = now
    db.add(
        AuditLog(
            organization_id=actor.organization_id,
            actor_id=actor.id,
            action=(
                f"attendance_manual_exception.{correction.status}"
                if correction.request_type == "manual_exception"
                else f"attendance_correction.{correction.status}"
            ),
            target_type=(
                "manual_attendance_exception"
                if correction.request_type == "manual_exception"
                else "attendance_correction"
            ),
            target_id=str(correction.id),
        )
    )
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=409, detail="Attendance has already been recorded for this date") from exc
    return {
        "id": correction.id,
        "attendance_id": correction.attendance_id,
        "status": correction.status,
        "request_type": correction.request_type,
    }


@router.get("/summary")
def summary(user: User = Depends(require_manager), db: Session = Depends(get_db)) -> dict[str, int | str]:
    policy = _policy_for_organization(db, user.organization_id)
    today = organization_today(policy)
    present_query = select(func.count(AttendanceRecord.id)).join(User, AttendanceRecord.user_id == User.id).where(
        AttendanceRecord.organization_id == user.organization_id,
        AttendanceRecord.work_date == today.isoformat(),
    )
    staff_query = select(func.count(User.id)).where(User.organization_id == user.organization_id, User.is_active)
    attendance_query = (
        select(AttendanceRecord)
        .join(User, AttendanceRecord.user_id == User.id)
        .where(
            AttendanceRecord.organization_id == user.organization_id,
            AttendanceRecord.work_date == today.isoformat(),
        )
    )
    if user.role == "manager":
        department_ids = managed_department_ids(db, user)
        present_query = present_query.where(User.department_id.in_(department_ids)) if department_ids else present_query.where(False)
        staff_query = staff_query.where(User.department_id.in_(department_ids)) if department_ids else staff_query.where(False)
        attendance_query = (
            attendance_query.where(User.department_id.in_(department_ids))
            if department_ids
            else attendance_query.where(False)
        )
    present = db.scalar(present_query) or 0
    staff = db.scalar(staff_query) or 0
    attendance_today = list(db.scalars(attendance_query))
    today_metrics = [attendance_metrics(record, policy) for record in attendance_today]
    holidays = _holidays_between(db, user.organization_id, today, today)
    now_local = datetime.now(timezone.utc).astimezone(ZoneInfo(policy.timezone))
    absence_confirmed = (
        is_working_day(today, holidays)
        and now_local.time().replace(tzinfo=None) >= policy.office_closing_time
    )
    return {
        "date": today.isoformat(),
        "timezone": policy.timezone,
        "present_today": present,
        "active_users": staff,
        "not_present": max(0, staff - present),
        "absent_today": max(0, staff - present) if absence_confirmed else 0,
        "late_today": sum(item["late_minutes"] > 0 for item in today_metrics),
        "half_day_today": sum(item["day_status"] == "half_day" for item in today_metrics),
        "incomplete_today": sum(item["day_status"] == "incomplete" for item in today_metrics),
        "early_departure_today": sum(item["early_departure_minutes"] > 0 for item in today_metrics),
    }


@router.get("/trend")
def attendance_trend(
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> list[dict[str, int | str]]:
    policy = _policy_for_organization(db, user.organization_id)
    today = organization_today(policy)
    start = today - timedelta(days=6)
    trend_query = (
        select(AttendanceRecord.work_date, func.count(AttendanceRecord.id))
        .join(User, AttendanceRecord.user_id == User.id)
        .where(
            AttendanceRecord.organization_id == user.organization_id,
            AttendanceRecord.work_date >= start.isoformat(),
            AttendanceRecord.work_date <= today.isoformat(),
        )
    )
    if user.role == "manager":
        department_ids = managed_department_ids(db, user)
        if not department_ids:
            return [
                {
                    "date": (start + timedelta(days=offset)).isoformat(),
                    "day": (start + timedelta(days=offset)).strftime("%a"),
                    "count": 0,
                }
                for offset in range(7)
            ]
        trend_query = trend_query.where(User.department_id.in_(department_ids))
    grouped = db.execute(trend_query.group_by(AttendanceRecord.work_date))
    counts = dict(grouped)
    return [
        {
            "date": (start + timedelta(days=offset)).isoformat(),
            "day": (start + timedelta(days=offset)).strftime("%a"),
            "count": int(counts.get((start + timedelta(days=offset)).isoformat(), 0)),
        }
        for offset in range(7)
    ]


@router.get("/dashboard")
def dashboard_data(
    start_date: date | None = None,
    end_date: date | None = None,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    request_started = time.perf_counter()
    policy = _policy_for_organization(db, user.organization_id)
    today = organization_today(policy)
    range_end = end_date or today
    range_start = start_date or (range_end - timedelta(days=179))
    if range_start > range_end:
        raise HTTPException(status_code=422, detail="start_date must not be after end_date")
    if range_end > today:
        raise HTTPException(status_code=422, detail="Future attendance dates are not available")
    if (range_end - range_start).days > 365:
        raise HTTPException(status_code=422, detail="Dashboard date range cannot exceed 366 days")

    users_query = select(User).where(User.organization_id == user.organization_id, User.is_active.is_(True))
    if user.role == "manager":
        department_ids = managed_department_ids(db, user)
        users_query = (
            users_query.where(User.department_id.in_(department_ids))
            if department_ids
            else users_query.where(False)
        )
    active_users = list(db.scalars(users_query.order_by(User.full_name)))
    attendance_users = [
        person for person in active_users if person.role in {"employee", "student"}
    ]
    attendance_user_ids = {person.id for person in attendance_users}
    staff_by_id = {person.id: person for person in attendance_users}

    holidays = _holidays_between(db, user.organization_id, range_start, range_end)
    scheduled_dates = [
        range_start + timedelta(days=offset)
        for offset in range((range_end - range_start).days + 1)
        if is_working_day(range_start + timedelta(days=offset), holidays)
    ]
    organization_zone = ZoneInfo(policy.timezone)
    expected_days_by_department: dict[int | None, int] = {}
    users_by_department: dict[int | None, list[User]] = {}
    for person in attendance_users:
        created_at = person.created_at
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        joined_date = created_at.astimezone(organization_zone).date()
        expected = sum(day >= joined_date for day in scheduled_dates)
        users_by_department.setdefault(person.department_id, []).append(person)
        expected_days_by_department[person.department_id] = (
            expected_days_by_department.get(person.department_id, 0) + expected
        )

    data_query = (
        select(AttendanceRecord, User.full_name, User.email, User.department_id, Site.name)
        .join(User, User.id == AttendanceRecord.user_id)
        .join(Site, Site.id == AttendanceRecord.site_id)
        .where(
            AttendanceRecord.organization_id == user.organization_id,
            AttendanceRecord.work_date >= range_start.isoformat(),
            AttendanceRecord.work_date <= range_end.isoformat(),
            User.is_active.is_(True),
            User.role.in_(("employee", "student")),
        )
    )
    if user.role == "manager":
        department_ids = managed_department_ids(db, user)
        data_query = data_query.where(User.department_id.in_(department_ids)) if department_ids else data_query.where(False)
    attendance_query_started = time.perf_counter()
    rows = list(db.execute(data_query.order_by(AttendanceRecord.checked_in_at.desc())))
    attendance_query_ms = (time.perf_counter() - attendance_query_started) * 1000
    present_today_ids: set[int] = set()
    late_today = 0
    attendance_units = 0.0
    checkins_by_date: dict[str, int] = {}
    units_by_department: dict[int | None, float] = {}
    present_by_department: dict[int | None, set[int]] = {}
    late_by_department: dict[int | None, int] = {}
    recent_records: list[dict[str, object]] = []
    for record, full_name, email, department_id, site_name in rows:
        metrics = attendance_metrics(record, policy)
        work_day = date.fromisoformat(record.work_date)
        if is_working_day(work_day, holidays) and record.user_id in attendance_user_ids:
            created_at = staff_by_id[record.user_id].created_at
            if created_at.tzinfo is None:
                created_at = created_at.replace(tzinfo=timezone.utc)
            joined_date = created_at.astimezone(organization_zone).date()
            if work_day >= joined_date:
                units = 1.0 if metrics["day_status"] == "full_day" else (
                    0.5 if metrics["day_status"] == "half_day" else 0.0
                )
                attendance_units += units
                units_by_department[department_id] = units_by_department.get(department_id, 0.0) + units
        checkins_by_date[record.work_date] = checkins_by_date.get(record.work_date, 0) + 1
        if len(recent_records) < 500:
            recent_records.append({
                **{column.name: getattr(record, column.name) for column in AttendanceRecord.__table__.columns},
                **metrics,
                "full_name": full_name,
                "email": email,
                "department_id": department_id,
                "site_name": site_name,
            })

    today_query = (
        select(AttendanceRecord, User.department_id)
        .join(User, User.id == AttendanceRecord.user_id)
        .where(
            AttendanceRecord.organization_id == user.organization_id,
            AttendanceRecord.work_date == today.isoformat(),
            User.is_active.is_(True),
            User.role.in_(("employee", "student")),
        )
    )
    if user.role == "manager":
        department_ids = managed_department_ids(db, user)
        today_query = today_query.where(User.department_id.in_(department_ids)) if department_ids else today_query.where(False)
    for record, department_id in db.execute(today_query):
        metrics = attendance_metrics(record, policy)
        present_today_ids.add(record.user_id)
        present_by_department.setdefault(department_id, set()).add(record.user_id)
        if metrics["late_minutes"] > 0:
            late_today += 1
            late_by_department[department_id] = late_by_department.get(department_id, 0) + 1

    now_local = datetime.now(timezone.utc).astimezone(organization_zone)
    today_holidays = _holidays_between(db, user.organization_id, today, today)
    absence_confirmed = (
        is_working_day(today, today_holidays)
        and now_local.time().replace(tzinfo=None) >= policy.office_closing_time
    )
    total_expected_days = sum(expected_days_by_department.values())
    department_query = select(Department).where(Department.organization_id == user.organization_id)
    if user.role == "manager":
        department_ids = managed_department_ids(db, user)
        department_query = department_query.where(Department.id.in_(department_ids)) if department_ids else department_query.where(False)
    all_departments = list(db.scalars(department_query))
    department_names = {department.id: department.name for department in all_departments}
    department_stats: list[dict[str, object]] = []
    department_groups = {department.id: users_by_department.get(department.id, []) for department in all_departments}
    if None in users_by_department:
        department_groups[None] = users_by_department[None]
    for department_id, people in department_groups.items():
        expected = expected_days_by_department.get(department_id, 0)
        department_stats.append({
            "department_id": department_id,
            "department_name": department_names.get(department_id, "Unassigned"),
            "users": len(people),
            "present_today": len(present_by_department.get(department_id, set())),
            "late_today": late_by_department.get(department_id, 0),
            "attendance_percentage": round(
                units_by_department.get(department_id, 0.0) * 100 / expected, 1
            ) if expected else 0,
        })
    department_stats.sort(key=lambda item: str(item["department_name"]).lower())

    weekly_start = max(range_start, range_end - timedelta(days=6))
    weekly_trend = [
        {
            "date": (weekly_start + timedelta(days=offset)).isoformat(),
            "day": (weekly_start + timedelta(days=offset)).strftime("%a"),
            "count": checkins_by_date.get((weekly_start + timedelta(days=offset)).isoformat(), 0),
        }
        for offset in range((range_end - weekly_start).days + 1)
    ]
    monthly_counts: dict[str, int] = {}
    for day, count in checkins_by_date.items():
        month_key = day[:7]
        monthly_counts[month_key] = monthly_counts.get(month_key, 0) + count
    monthly_trend = [
        {"month": month, "count": monthly_counts[month]}
        for month in sorted(monthly_counts)
    ]

    corrections_query = select(AttendanceCorrectionRequest).where(
        AttendanceCorrectionRequest.organization_id == user.organization_id,
        AttendanceCorrectionRequest.status == "pending",
    )
    corrections_count_query = select(func.count(AttendanceCorrectionRequest.id)).where(
        AttendanceCorrectionRequest.organization_id == user.organization_id,
        AttendanceCorrectionRequest.status == "pending",
    )
    if user.role == "manager":
        department_ids = managed_department_ids(db, user)
        corrections_query = corrections_query.join(User, User.id == AttendanceCorrectionRequest.user_id)
        if department_ids:
            corrections_query = corrections_query.where(User.department_id.in_(department_ids))
            corrections_count_query = corrections_count_query.join(
                User, User.id == AttendanceCorrectionRequest.user_id
            ).where(User.department_id.in_(department_ids))
        else:
            corrections_query = corrections_query.where(False)
            corrections_count_query = corrections_count_query.where(False)
    pending_count = db.scalar(corrections_count_query) or 0
    pending_rows = db.execute(
        corrections_query.order_by(AttendanceCorrectionRequest.created_at.desc()).limit(10)
    )
    pending_correction_rows = list(pending_rows.scalars())
    pending_site_ids = {
        correction.requested_site_id
        for correction in pending_correction_rows
        if correction.requested_site_id is not None
    }
    pending_site_names = {
        site.id: site.name
        for site in db.scalars(select(Site).where(Site.id.in_(pending_site_ids)))
    } if pending_site_ids else {}
    pending_corrections = [
        {
            "id": correction.id,
            "request_type": correction.request_type,
            "attendance_id": correction.attendance_id,
            "user_id": correction.user_id,
            "full_name": (staff_by_id.get(correction.user_id).full_name
                          if staff_by_id.get(correction.user_id) else "Team member"),
            "reason": correction.reason,
            "requested_check_in": correction.requested_check_in,
            "requested_check_out": correction.requested_check_out,
            "requested_work_date": correction.requested_work_date,
            "requested_site_id": correction.requested_site_id,
            "requested_site_name": pending_site_names.get(correction.requested_site_id),
            "created_at": correction.created_at,
        }
        for correction in pending_correction_rows
    ]
    response = {
        "today": today.isoformat(),
        "timezone": policy.timezone,
        "range_start": range_start.isoformat(),
        "range_end": range_end.isoformat(),
        "total_users": len(active_users),
        "employee_count": sum(person.role == "employee" for person in active_users),
        "student_count": sum(person.role == "student" for person in active_users),
        "present_today": len(present_today_ids),
        "absent_today": max(0, len(attendance_users) - len(present_today_ids)) if absence_confirmed else 0,
        "late_today": late_today,
        "attendance_percentage": round(attendance_units * 100 / total_expected_days, 1)
        if total_expected_days else 0,
        "department_stats": department_stats,
        "weekly_trend": weekly_trend,
        "monthly_trend": monthly_trend,
        "recent_records": recent_records,
        "pending_correction_count": pending_count,
        "pending_corrections": pending_corrections,
    }
    logger.info(
        "organization_dashboard_loaded actor_role=%s records=%d users=%d "
        "attendance_query_ms=%.1f total_ms=%.1f",
        user.role,
        len(rows),
        len(active_users),
        attendance_query_ms,
        (time.perf_counter() - request_started) * 1000,
    )
    return response


@router.get("/my-dashboard")
def my_dashboard_data(
    start_date: date | None = None,
    end_date: date | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    request_started = time.perf_counter()
    policy = _policy_for_organization(db, user.organization_id)
    today = organization_today(policy)
    range_end = end_date or today
    range_start = start_date or (range_end - timedelta(days=29))
    if range_start > range_end:
        raise HTTPException(status_code=422, detail="start_date must not be after end_date")
    if range_end > today:
        raise HTTPException(status_code=422, detail="Future attendance dates are not available")
    if (range_end - range_start).days > 365:
        raise HTTPException(status_code=422, detail="Dashboard date range cannot exceed 366 days")

    zone = ZoneInfo(policy.timezone)
    created_at = user.created_at
    if created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    joined_date = created_at.astimezone(zone).date()
    holidays = _holidays_between(db, user.organization_id, range_start, range_end)
    scheduled_dates = [
        range_start + timedelta(days=offset)
        for offset in range((range_end - range_start).days + 1)
        if is_working_day(range_start + timedelta(days=offset), holidays)
        and range_start + timedelta(days=offset) >= joined_date
    ]
    now_local = datetime.now(timezone.utc).astimezone(zone)
    completed_dates = [
        day for day in scheduled_dates
        if day < today or (
            day == today
            and now_local.time().replace(tzinfo=None) >= policy.office_closing_time
        )
    ]
    query = (
        select(AttendanceRecord, Site.name)
        .join(Site, Site.id == AttendanceRecord.site_id)
        .where(
            AttendanceRecord.organization_id == user.organization_id,
            AttendanceRecord.user_id == user.id,
            AttendanceRecord.work_date >= range_start.isoformat(),
            AttendanceRecord.work_date <= range_end.isoformat(),
        )
        .order_by(AttendanceRecord.work_date.desc(), AttendanceRecord.id.desc())
    )
    attendance_query_started = time.perf_counter()
    rows = list(db.execute(query))
    attendance_query_ms = (time.perf_counter() - attendance_query_started) * 1000
    records: list[dict[str, object]] = []
    present_dates: set[date] = set()
    full_days = half_days = incomplete_days = late_days = 0
    worked_minutes = 0
    attendance_units = 0.0
    for record, site_name in rows:
        metrics = attendance_metrics(record, policy)
        work_day = date.fromisoformat(record.work_date)
        present_dates.add(work_day)
        full_days += metrics["day_status"] == "full_day"
        half_days += metrics["day_status"] == "half_day"
        incomplete_days += metrics["day_status"] == "incomplete"
        late_days += metrics["late_minutes"] > 0
        worked_minutes += metrics["worked_minutes"] or 0
        if work_day in completed_dates:
            attendance_units += (
                1.0 if metrics["day_status"] == "full_day"
                else 0.5 if metrics["day_status"] == "half_day"
                else 0.0
            )
        records.append({
            **_attendance_payload(record, policy, site_name=site_name),
            "checked_in_at": _as_organization_utc(record.checked_in_at, policy).astimezone(zone).isoformat(),
            "checked_out_at": (
                _as_organization_utc(record.checked_out_at, policy).astimezone(zone).isoformat()
                if record.checked_out_at else None
            ),
        })

    trend_start = max(range_start, range_end - timedelta(days=29))
    trend = [
        {
            "date": (trend_start + timedelta(days=offset)).isoformat(),
            "day": (trend_start + timedelta(days=offset)).strftime("%b %d"),
            "count": int(trend_start + timedelta(days=offset) in present_dates),
        }
        for offset in range((range_end - trend_start).days + 1)
    ]
    response = {
        "today": today.isoformat(),
        "timezone": policy.timezone,
        "range_start": range_start.isoformat(),
        "range_end": range_end.isoformat(),
        "attendance_days": len(present_dates),
        "expected_workdays": len(completed_dates),
        "absent_days": sum(day not in present_dates for day in completed_dates),
        "full_days": full_days,
        "half_days": half_days,
        "incomplete_days": incomplete_days,
        "late_days": late_days,
        "worked_hours": round(worked_minutes / 60, 2),
        "attendance_percentage": round(attendance_units * 100 / len(completed_dates), 1)
        if completed_dates else 0,
        "trend": trend,
        "records": records,
    }
    logger.info(
        "personal_dashboard_loaded record_count=%d attendance_query_ms=%.1f total_ms=%.1f",
        len(rows),
        attendance_query_ms,
        (time.perf_counter() - request_started) * 1000,
    )
    return response


@router.get("/export.xlsx")
@router.get("/export")
def export_attendance(
    export_format: str = Query(default="xlsx", alias="format", pattern="^(xlsx|csv|pdf)$"),
    start_date: date | None = None,
    end_date: date | None = None,
    user: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    if start_date and end_date and end_date < start_date:
        raise HTTPException(status_code=422, detail="end_date must not precede start_date")
    policy = _policy_for_organization(db, user.organization_id)
    query = (
        select(AttendanceRecord, User.full_name, User.email, Site.name)
        .join(User, AttendanceRecord.user_id == User.id)
        .join(Site, AttendanceRecord.site_id == Site.id)
        .where(AttendanceRecord.organization_id == user.organization_id)
    )
    if start_date:
        query = query.where(AttendanceRecord.work_date >= start_date.isoformat())
    if end_date:
        query = query.where(AttendanceRecord.work_date <= end_date.isoformat())
    query = query.order_by(AttendanceRecord.checked_in_at.desc()).limit(10_000)
    if user.role == "manager":
        department_ids = managed_department_ids(db, user)
        query = query.where(User.department_id.in_(department_ids)) if department_ids else query.where(False)
    data = [
        {
            "Name": name,
            "Email": email,
            "Site": site_name,
            "Date": record.work_date,
            "Checked in": _as_organization_utc(record.checked_in_at, policy)
            .astimezone(ZoneInfo(policy.timezone))
            .isoformat(),
            "Checked out": (
                _as_organization_utc(record.checked_out_at, policy)
                .astimezone(ZoneInfo(policy.timezone))
                .isoformat()
                if record.checked_out_at
                else ""
            ),
            **attendance_metrics(record, policy),
            "Attendance source": record.record_source,
            "Face verified": record.face_verified,
            "Check-in location verified": record.location_verified,
            "Check-in distance (m)": record.check_in_distance_meters,
            "Check-out location verified": record.check_out_location_verified,
            "Check-out distance (m)": record.check_out_distance_meters,
        }
        for record, name, email, site_name in db.execute(query)
    ]
    columns = list(data[0]) if data else [
        "Name", "Email", "Site", "Date", "Checked in", "Checked out",
        "day_status", "late_minutes", "early_departure_minutes",
        "worked_minutes", "worked_hours", "Face verified",
        "Attendance source",
        "Check-in location verified", "Check-in distance (m)",
        "Check-out location verified", "Check-out distance (m)",
    ]
    safe_data = _spreadsheet_safe_rows(data)
    if export_format == "csv":
        output = BytesIO()
        output.write(pd.DataFrame(safe_data, columns=columns).to_csv(index=False).encode("utf-8-sig"))
        output.seek(0)
        media_type = "text/csv"
        file_name = "attendance.csv"
    elif export_format == "pdf":
        dates = [date.fromisoformat(str(row["Date"])) for row in data]
        first_day = start_date or (min(dates) if dates else organization_today(policy))
        last_day = end_date or (max(dates) if dates else organization_today(policy))
        output = _report_pdf("attendance", "facetrack_attendance", columns, safe_data, first_day, last_day)
        media_type = "application/pdf"
        file_name = "attendance.pdf"
    else:
        output = BytesIO()
        pd.DataFrame(safe_data, columns=columns).to_excel(output, index=False, engine="openpyxl")
        output.seek(0)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        file_name = "attendance.xlsx"
    return StreamingResponse(
        output,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{file_name}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _spreadsheet_safe_rows(rows: list[dict[str, object]]) -> list[dict[str, object]]:
    formula_prefixes = ("=", "+", "-", "@", "\t", "\r")
    return [
        {
            key: f"'{value}" if isinstance(value, str) and value.startswith(formula_prefixes) else value
            for key, value in row.items()
        }
        for row in rows
    ]


def _report_pdf(
    report_type: str,
    file_name: str,
    columns: list[str],
    rows: list[dict[str, object]],
    first_day: date,
    last_day: date,
) -> BytesIO:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    output = BytesIO()
    document = SimpleDocTemplate(
        output,
        pagesize=landscape(A4),
        leftMargin=10 * mm,
        rightMargin=10 * mm,
        topMargin=12 * mm,
        bottomMargin=12 * mm,
        title=file_name,
    )
    base_styles = getSampleStyleSheet()
    heading_style = base_styles["Heading1"]
    body_style = ParagraphStyle(
        "ReportCell",
        parent=base_styles["BodyText"],
        fontName="Helvetica",
        fontSize=6,
        leading=7,
        wordWrap="CJK",
    )
    header_style = ParagraphStyle(
        "ReportHeader",
        parent=body_style,
        fontName="Helvetica-Bold",
        textColor=colors.white,
    )
    title = report_type.replace("_", " ").title()
    table_data = [[Paragraph(escape(str(column).replace("_", " ")), header_style) for column in columns]]
    for row in rows:
        table_data.append([
            Paragraph(escape(str(row.get(column, ""))[:1000]), body_style)
            for column in columns
        ])
    available_width = landscape(A4)[0] - document.leftMargin - document.rightMargin
    table = LongTable(
        table_data,
        colWidths=[available_width / max(len(columns), 1)] * len(columns),
        repeatRows=1,
        splitByRow=True,
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#167f74")),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f7f6")]),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#dce6e4")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story = [
        Paragraph(f"FaceTrack AI — {escape(title)} report", heading_style),
        Paragraph(f"Period: {first_day.isoformat()} to {last_day.isoformat()} · Rows: {len(rows)}", body_style),
        Spacer(1, 5 * mm),
        table,
    ]
    document.build(story)
    output.seek(0)
    return output


@router.get("/my-export")
def export_my_attendance(
    export_format: str = Query(default="xlsx", alias="format", pattern="^(xlsx|csv|pdf)$"),
    start_date: date | None = None,
    end_date: date | None = None,
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    policy = _policy_for_organization(db, user.organization_id)
    today = organization_today(policy)
    last_day = end_date or today
    first_day = start_date or (last_day - timedelta(days=29))
    if first_day > last_day:
        raise HTTPException(status_code=422, detail="start_date must not be after end_date")
    if last_day > today:
        raise HTTPException(status_code=422, detail="Future attendance dates are not available")
    if (last_day - first_day).days > 365:
        raise HTTPException(status_code=422, detail="Export date range cannot exceed 366 days")

    rows = db.execute(
        select(AttendanceRecord, Site.name)
        .join(Site, Site.id == AttendanceRecord.site_id)
        .where(
            AttendanceRecord.organization_id == user.organization_id,
            AttendanceRecord.user_id == user.id,
            AttendanceRecord.work_date >= first_day.isoformat(),
            AttendanceRecord.work_date <= last_day.isoformat(),
        )
        .order_by(AttendanceRecord.work_date, AttendanceRecord.id)
    )
    columns = [
        "work_date", "checked_in_at", "checked_out_at", "site", "day_status",
        "late_minutes", "early_departure_minutes", "worked_minutes",
        "record_source", "face_verified", "location_verified", "check_out_location_verified",
    ]
    zone = ZoneInfo(policy.timezone)
    report_rows: list[dict[str, object]] = []
    for record, site_name in rows:
        report_rows.append({
            "work_date": record.work_date,
            "checked_in_at": _as_organization_utc(record.checked_in_at, policy).astimezone(zone).isoformat(),
            "checked_out_at": (
                _as_organization_utc(record.checked_out_at, policy).astimezone(zone).isoformat()
                if record.checked_out_at else ""
            ),
            "site": site_name,
            **attendance_metrics(record, policy),
            "record_source": record.record_source,
            "face_verified": record.face_verified,
            "location_verified": record.location_verified,
            "check_out_location_verified": record.check_out_location_verified,
        })
    safe_rows = _spreadsheet_safe_rows(report_rows)
    file_name = f"facetrack_my_attendance_{first_day.isoformat()}_{last_day.isoformat()}"
    if export_format == "csv":
        output = BytesIO()
        output.write(pd.DataFrame(safe_rows, columns=columns).to_csv(index=False).encode("utf-8-sig"))
        output.seek(0)
        media_type = "text/csv"
        extension = "csv"
    elif export_format == "pdf":
        output = _report_pdf("my_attendance", file_name, columns, safe_rows, first_day, last_day)
        media_type = "application/pdf"
        extension = "pdf"
    else:
        output = BytesIO()
        pd.DataFrame(safe_rows, columns=columns).to_excel(output, index=False, engine="openpyxl")
        output.seek(0)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        extension = "xlsx"
    return StreamingResponse(
        output,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{file_name}.{extension}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/reports")
def export_report(
    report_type: str = Query(
        default="daily",
        pattern="^(daily|weekly|monthly|employee|student|department|late|absence|working_hours|location_verification)$",
    ),
    export_format: str = Query(default="xlsx", alias="format", pattern="^(xlsx|csv|pdf)$"),
    start_date: date | None = None,
    end_date: date | None = None,
    user_id: int | None = Query(default=None, gt=0),
    department_id: int | None = Query(default=None, gt=0),
    actor: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    policy = _policy_for_organization(db, actor.organization_id)
    today = organization_today(policy)
    last_day = end_date or today
    first_day = start_date or (last_day - timedelta(days=29))
    if first_day > last_day:
        raise HTTPException(status_code=422, detail="start_date must not be after end_date")
    if last_day > today:
        raise HTTPException(status_code=422, detail="Future report dates are not available")
    if (last_day - first_day).days > 365:
        raise HTTPException(status_code=422, detail="Report date range cannot exceed 366 days")
    if report_type == "location_verification" and actor.role != "admin":
        raise HTTPException(status_code=403, detail="Location verification reports require administrator access")
    if department_id is not None:
        department = db.scalar(select(Department).where(
            Department.id == department_id,
            Department.organization_id == actor.organization_id,
        ))
        if department is None:
            raise HTTPException(status_code=404, detail="Department not found")
        if actor.role == "manager" and department_id not in managed_department_ids(db, actor):
            raise HTTPException(status_code=403, detail="You may report only on assigned departments")
    if user_id is not None:
        target = db.scalar(select(User).where(
            User.id == user_id,
            User.organization_id == actor.organization_id,
        ))
        if target is None:
            raise HTTPException(status_code=404, detail="User not found")
        if actor.role == "manager" and target.department_id not in managed_department_ids(db, actor):
            raise HTTPException(status_code=403, detail="You may report only on assigned departments")
    recent_exports = db.scalar(
        select(func.count(AuditLog.id)).where(
            AuditLog.organization_id == actor.organization_id,
            AuditLog.actor_id == actor.id,
            AuditLog.action == "attendance_report.exported",
            AuditLog.created_at >= utcnow() - timedelta(minutes=5),
        )
    ) or 0
    if recent_exports >= 20:
        raise HTTPException(status_code=429, detail="Report export limit reached; try again in a few minutes")
    try:
        rows, columns = build_report(
            db,
            actor,
            policy,
            report_type,
            first_day,
            last_day,
            user_id,
            department_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ReportTooLargeError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    file_name = f"facetrack_{report_type}_{first_day.isoformat()}_{last_day.isoformat()}"
    if export_format == "csv":
        content = pd.DataFrame(
            _spreadsheet_safe_rows(rows),
            columns=columns,
        ).to_csv(index=False).encode("utf-8-sig")
        media_type = "text/csv; charset=utf-8"
        file_name += ".csv"
        output = BytesIO(content)
    elif export_format == "xlsx":
        output = BytesIO()
        pd.DataFrame(_spreadsheet_safe_rows(rows), columns=columns).to_excel(
            output,
            index=False,
            engine="openpyxl",
        )
        output.seek(0)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        file_name += ".xlsx"
    else:
        output = _report_pdf(report_type, file_name, columns, rows, first_day, last_day)
        media_type = "application/pdf"
        file_name += ".pdf"
    db.add(AuditLog(
        organization_id=actor.organization_id,
        actor_id=actor.id,
        action="attendance_report.exported",
        target_type="attendance_report",
        target_id=report_type,
        details=f"format={export_format}; range={first_day.isoformat()}..{last_day.isoformat()}",
    ))
    db.commit()
    return StreamingResponse(
        output,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{file_name}"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
