import base64
import atexit
import hashlib
import json
import logging
import math
import sys
import threading
import time
from typing import Any, Literal, NoReturn

import cv2
import numpy as np
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

logger = logging.getLogger(__name__)
_FACE_MESH_LOCAL = threading.local()
_FACE_MESH_INSTANCES: list[object] = []
_FACE_MESH_INSTANCES_LOCK = threading.Lock()


def _make_deepface_console_unicode_safe() -> None:
    stream = sys.stdout
    encoding = stream.encoding
    if not encoding:
        return
    try:
        "🔗".encode(encoding)
    except UnicodeEncodeError:
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(errors="backslashreplace")


class FaceVerificationError(Exception):
    def __init__(self, message: str, code: str = "FACE_VERIFICATION_FAILED") -> None:
        self.code = code
        super().__init__(message)


class FaceSpoofDetectedError(FaceVerificationError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="SPOOF_SUSPECTED")


class LivenessVerificationError(FaceVerificationError):
    def __init__(
        self,
        status: Literal["failed", "inconclusive"],
        message: str,
        code: str | None = None,
        diagnostics: dict[str, int | float | bool | str | None] | None = None,
    ) -> None:
        self.status = status
        self.diagnostics = dict(diagnostics or {})
        super().__init__(
            message,
            code=code or (
                "LIVENESS_CHECK_FAILED"
                if status == "failed"
                else "LIVENESS_CHECK_INCONCLUSIVE"
            ),
        )


def _cipher() -> Fernet:
    configured_key = settings.face_encryption_key
    if configured_key:
        try:
            return Fernet(configured_key.encode("ascii"))
        except (ValueError, UnicodeEncodeError) as exc:
            raise RuntimeError("FACE_ENCRYPTION_KEY must be a valid Fernet key") from exc
    key = base64.urlsafe_b64encode(hashlib.sha256(settings.secret_key.encode() + b":face-data").digest())
    return Fernet(key)


def _read_image(image_bytes: bytes) -> np.ndarray:
    decode_started = time.perf_counter()
    if not image_bytes:
        raise FaceVerificationError("The uploaded image is empty.", code="IMAGE_EMPTY")
    if len(image_bytes) > settings.max_image_bytes:
        raise FaceVerificationError(
            "The uploaded image exceeds the size limit.",
            code="IMAGE_TOO_LARGE",
        )
    try:
        image = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    except cv2.error as exc:
        raise FaceVerificationError(
            "The uploaded image could not be decoded. Capture a new frame and try again.",
            code="INVALID_IMAGE",
        ) from exc
    if image is None:
        raise FaceVerificationError(
            "The uploaded image is invalid. Capture a new frame and try again.",
            code="INVALID_IMAGE",
        )
    if image.ndim != 3 or image.shape[2] != 3 or image.dtype != np.uint8:
        raise FaceVerificationError(
            "The uploaded image has an unsupported color format.",
            code="INVALID_IMAGE_FORMAT",
        )
    height, width = image.shape[:2]
    logger.debug(
        "face_image_decoded width=%d height=%d color_order=BGR decode_ms=%.1f",
        width,
        height,
        (time.perf_counter() - decode_started) * 1000,
    )
    if min(height, width) < 160 or max(height, width) > 4096:
        raise FaceVerificationError(
            "The captured image dimensions are unsupported. Use a camera frame between 160 and 4096 pixels per side.",
            code="IMAGE_DIMENSIONS_INVALID",
        )
    grayscale = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    brightness = float(np.mean(grayscale))
    if brightness < 25:
        raise FaceVerificationError(
            "The image is too dark. Move to a brighter, evenly lit area.",
            code="IMAGE_TOO_DARK",
        )
    if brightness > 235:
        raise FaceVerificationError(
            "The image is overexposed. Reduce backlighting and try again.",
            code="IMAGE_OVEREXPOSED",
        )
    sharpness = float(cv2.Laplacian(grayscale, cv2.CV_64F).var())
    if not np.isfinite(sharpness) or sharpness < 4:
        raise FaceVerificationError(
            "The image is too blurry. Hold the camera steady and try again.",
            code="IMAGE_BLURRY",
        )
    logger.info("face_image_quality_passed")
    return image


def _box_iou(first: tuple[float, float, float, float], second: tuple[float, float, float, float]) -> float:
    first_x, first_y, first_width, first_height = first
    second_x, second_y, second_width, second_height = second
    left = max(first_x, second_x)
    top = max(first_y, second_y)
    right = min(first_x + first_width, second_x + second_width)
    bottom = min(first_y + first_height, second_y + second_height)
    intersection = max(0.0, right - left) * max(0.0, bottom - top)
    union = first_width * first_height + second_width * second_height - intersection
    return intersection / union if union > 0 else 0.0


def _same_face_box(
    first: tuple[float, float, float, float],
    second: tuple[float, float, float, float],
) -> bool:
    if _box_iou(first, second) < settings.face_duplicate_iou_threshold:
        return False
    first_x, first_y, first_width, first_height = first
    second_x, second_y, second_width, second_height = second
    first_area = first_width * first_height
    second_area = second_width * second_height
    area_ratio = min(first_area, second_area) / max(first_area, second_area)
    first_center = (first_x + first_width / 2, first_y + first_height / 2)
    second_center = (second_x + second_width / 2, second_y + second_height / 2)
    center_distance = math.dist(first_center, second_center)
    face_scale = max(math.sqrt(first_area), math.sqrt(second_area))
    return area_ratio >= 0.75 and center_distance <= face_scale * 0.12


def _face_mesh_box(landmarks: object) -> tuple[float, float, float, float]:
    try:
        points = np.asarray(
            [(float(point.x), float(point.y)) for point in landmarks],
            dtype=np.float64,
        )
    except (AttributeError, TypeError, ValueError, OverflowError) as exc:
        raise FaceVerificationError(
            "The face detector returned uncertain landmarks. Keep your full face in view and retry.",
            code="FACE_DETECTION_UNCERTAIN",
        ) from exc
    if (
        points.ndim != 2
        or points.shape[0] < 3
        or points.shape[1] != 2
        or not np.isfinite(points).all()
        or points.min() < -0.05
        or points.max() > 1.05
    ):
        raise FaceVerificationError(
            "The face detector returned uncertain landmarks. Keep your full face in view and retry.",
            code="FACE_DETECTION_UNCERTAIN",
        )
    left, top = np.min(points, axis=0)
    right, bottom = np.max(points, axis=0)
    box = (float(left), float(top), float(right - left), float(bottom - top))
    if box[2] <= 0 or box[3] <= 0:
        raise FaceVerificationError(
            "The face detector returned uncertain landmarks. Keep your full face in view and retry.",
            code="FACE_DETECTION_UNCERTAIN",
        )
    return box


def _deduplicate_landmark_faces(faces: list[object]) -> list[object]:
    kept: list[tuple[object, tuple[float, float, float, float]]] = []
    for face in faces:
        landmarks = getattr(face, "landmark", None)
        if landmarks is None:
            raise FaceVerificationError(
                "The face detector returned uncertain landmarks. Retry the live challenge.",
                code="FACE_DETECTION_UNCERTAIN",
            )
        box = _face_mesh_box(landmarks)
        if any(_same_face_box(box, existing_box) for _, existing_box in kept):
            continue
        kept.append((face, box))
    return [face for face, _ in kept]


def _face_mesh_for_current_thread(mp: Any) -> Any:
    face_mesh_factory = mp.solutions.face_mesh.FaceMesh
    cached_meshes = getattr(_FACE_MESH_LOCAL, "instances", None)
    if cached_meshes is None:
        cached_meshes = {}
        _FACE_MESH_LOCAL.instances = cached_meshes
    face_mesh = cached_meshes.get(face_mesh_factory)
    if face_mesh is None:
        started_at = time.perf_counter()
        face_mesh = face_mesh_factory(
            static_image_mode=False,
            max_num_faces=2,
            refine_landmarks=True,
            min_detection_confidence=settings.face_mesh_detection_confidence,
            min_tracking_confidence=settings.face_mesh_tracking_confidence,
        )
        cached_meshes[face_mesh_factory] = face_mesh
        with _FACE_MESH_INSTANCES_LOCK:
            _FACE_MESH_INSTANCES.append(face_mesh)
        logger.info(
            "face_landmark_model_initialized processing_ms=%.1f",
            (time.perf_counter() - started_at) * 1000,
        )
    return face_mesh


def initialize_face_models() -> None:
    started_at = time.perf_counter()
    model_specs = (
        ("face_detector", "retinaface"),
        ("spoofing", "Fasnet"),
        ("facial_recognition", settings.face_model),
    )
    initialized = 0
    failures = 0
    try:
        from deepface import DeepFace
    except (ImportError, OSError, RuntimeError) as exc:
        logger.exception("face_model_startup_import_failed error_type=%s", type(exc).__name__)
        return

    for task, model_name in model_specs:
        model_started_at = time.perf_counter()
        try:
            DeepFace.build_model(model_name=model_name, task=task)
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            failures += 1
            logger.exception(
                "face_model_startup_failed task=%s model=%s error_type=%s",
                task,
                model_name,
                type(exc).__name__,
            )
            continue
        initialized += 1
        logger.info(
            "face_model_startup_initialized task=%s model=%s processing_ms=%.1f",
            task,
            model_name,
            (time.perf_counter() - model_started_at) * 1000,
        )

    try:
        import mediapipe as mp

        _face_mesh_for_current_thread(mp)
        initialized += 1
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        failures += 1
        logger.exception(
            "face_model_startup_failed task=landmarks model=mediapipe error_type=%s",
            type(exc).__name__,
        )
    logger.info(
        "face_models_startup_completed initialized=%d failures=%d processing_ms=%.1f",
        initialized,
        failures,
        (time.perf_counter() - started_at) * 1000,
    )


def _close_face_mesh_instances() -> None:
    with _FACE_MESH_INSTANCES_LOCK:
        instances = list(_FACE_MESH_INSTANCES)
        _FACE_MESH_INSTANCES.clear()
    for instance in instances:
        close = getattr(instance, "close", None)
        if close is not None:
            try:
                close()
            except Exception:
                logger.exception("Could not close a cached face-landmark detector")


atexit.register(_close_face_mesh_instances)


def _validate_single_face(
    faces: object,
    image: np.ndarray,
    *,
    confidence_key: str,
) -> dict[str, object]:
    if not isinstance(faces, list) or not faces:
        raise FaceVerificationError(
            "No face was detected. Face the camera and move into the frame.",
            code="NO_FACE_DETECTED",
        )
    detections: list[tuple[dict[str, object], tuple[float, float, float, float], float]] = []
    for candidate in faces:
        if not isinstance(candidate, dict) or not isinstance(candidate.get("facial_area"), dict):
            raise FaceVerificationError(
                "The face detector returned an invalid result. Try again.",
                code="FACE_DETECTION_RESULT_INVALID",
            )
        area = candidate["facial_area"]
        try:
            x, y, width, height = (float(area[key]) for key in ("x", "y", "w", "h"))
            confidence = float(candidate.get(confidence_key))
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise FaceVerificationError(
                "The face detector returned incomplete quality information. Try again.",
                code="FACE_DETECTION_RESULT_INVALID",
            ) from exc
        if (
            not np.isfinite([x, y, width, height, confidence]).all()
            or width <= 0
            or height <= 0
        ):
            raise FaceVerificationError(
                "The face detector returned invalid face bounds. Center your face and try again.",
                code="FACE_DETECTION_RESULT_INVALID",
            )
        detections.append((candidate, (x, y, width, height), confidence))

    kept: list[tuple[dict[str, object], tuple[float, float, float, float], float]] = []
    for candidate in sorted(detections, key=lambda detection: detection[2], reverse=True):
        if any(_same_face_box(candidate[1], existing[1]) for existing in kept):
            continue
        kept.append(candidate)
    logger.debug(
        "face_detections_processed raw_count=%d deduplicated_count=%d",
        len(detections),
        len(kept),
    )
    if len(kept) > 1:
        if any(item[2] < settings.face_detection_confidence_threshold for item in kept):
            raise FaceVerificationError(
                "The face detector found an uncertain second face. Clear the frame and try again.",
                code="FACE_DETECTION_UNCERTAIN",
            )
        raise FaceVerificationError(
            "More than one face was detected. Make sure only you are visible.",
            code="MULTIPLE_FACES_DETECTED",
        )
    face, (x, y, width, height), confidence = kept[0]

    image_height, image_width = image.shape[:2]
    edge_x = max(1, image_width * 0.01)
    edge_y = max(1, image_height * 0.01)
    if (
        x <= edge_x
        or y <= edge_y
        or x + width >= image_width - edge_x
        or y + height >= image_height - edge_y
    ):
        raise FaceVerificationError(
            "Your face is partially outside the frame. Move back and center your face.",
            code="FACE_PARTIALLY_OUT_OF_FRAME",
        )
    if (
        width / image_width < settings.face_min_width_ratio
        or height / image_height < settings.face_min_height_ratio
    ):
        raise FaceVerificationError(
            "Your face is too far from the camera. Move closer and try again.",
            code="FACE_TOO_FAR",
        )
    if confidence < settings.face_detection_confidence_threshold:
        raise FaceVerificationError(
            "The face is not clear enough to verify. Improve the lighting and face the camera.",
            code="FACE_QUALITY_TOO_LOW",
        )
    logger.info("face_detection_passed face_count=1 quality_passed=true")
    return face


def _raise_face_model_error(exc: Exception, *, operation: str) -> NoReturn:
    if type(exc).__name__ == "SpoofDetected":
        raise FaceSpoofDetectedError(
            "The anti-spoof model flagged this frame. This result is inconclusive, so attendance was not approved; face the camera in even lighting and try again."
        ) from exc
    if type(exc).__name__ in {"FaceNotDetected", "ImgNotFound"}:
        raise FaceVerificationError(
            "No face was detected. Face the camera and move into the frame.",
            code="NO_FACE_DETECTED",
        ) from exc
    logger.exception("DeepFace %s failed", operation)
    dependency_failure = (
        isinstance(exc, (ImportError, OSError))
        or type(exc).__module__.startswith("requests.")
    )
    if dependency_failure:
        raise FaceVerificationError(
            "The face verification model is unavailable. Check model dependencies and internet access, then try again.",
            code="FACE_MODEL_UNAVAILABLE",
        ) from exc
    raise FaceVerificationError(
        "Face detection could not complete. Adjust your position and try again.",
        code="FACE_DETECTION_FAILED",
    ) from exc


def _real_single_face(image: np.ndarray) -> dict[str, object]:
    started_at = time.perf_counter()
    _make_deepface_console_unicode_safe()
    try:
        from deepface import DeepFace

        faces = DeepFace.extract_faces(
            img_path=image,
            detector_backend="retinaface",
            enforce_detection=True,
            align=True,
            anti_spoofing=True,
            color_face="rgb",
        )
    except Exception as exc:
        _raise_face_model_error(exc, operation="face detection or liveness verification")
    face = _validate_single_face(faces, image, confidence_key="confidence")
    is_real = face.get("is_real")
    if not isinstance(is_real, (bool, np.bool_)):
        raise FaceVerificationError(
            "The liveness model did not return a valid result. Try again.",
            code="LIVENESS_RESULT_INVALID",
        )
    antispoof_score = face.get("antispoof_score")
    if (
        isinstance(antispoof_score, (bool, np.bool_))
        or not isinstance(antispoof_score, (int, float, np.number))
        or not np.isfinite(antispoof_score)
        or not 0 <= antispoof_score <= 1
    ):
        raise FaceVerificationError(
            "The liveness model did not return a valid confidence score. Try again.",
            code="LIVENESS_RESULT_INVALID",
        )
    if not bool(is_real):
        logger.warning("anti_spoof_model_flagged is_real=false score=%.4f", antispoof_score)
        raise FaceSpoofDetectedError(
            "The anti-spoof model flagged this frame. This result is inconclusive, so attendance was not approved; face the camera in even lighting and try again."
        )
    logger.info("anti_spoof_check_passed score=%.4f", antispoof_score)
    logger.info(
        "face_detection_and_anti_spoof_completed processing_ms=%.1f",
        (time.perf_counter() - started_at) * 1000,
    )
    return face


def _embedding(
    image: np.ndarray,
    diagnostics: dict[str, int | float | bool | str | None] | None = None,
) -> np.ndarray:
    started_at = time.perf_counter()
    _make_deepface_console_unicode_safe()
    try:
        from deepface import DeepFace

        result = DeepFace.represent(
            img_path=image,
            model_name=settings.face_model,
            detector_backend="retinaface",
            enforce_detection=True,
            align=True,
            anti_spoofing=True,
        )
    except Exception as exc:
        if diagnostics is not None:
            diagnostics["retinaface_model_status"] = "failed"
            diagnostics["anti_spoof_model_status"] = (
                "flagged" if type(exc).__name__ == "SpoofDetected" else "not_confirmed"
            )
        _raise_face_model_error(exc, operation="face embedding generation")
    face = _validate_single_face(result, image, confidence_key="face_confidence")
    try:
        vector = np.asarray(result[0]["embedding"], dtype=np.float32)
    except (KeyError, TypeError, ValueError) as exc:
        raise FaceVerificationError(
            "The face verification model returned an invalid template. Try enrolling again.",
            code="FACE_EMBEDDING_INVALID",
        ) from exc
    if vector.ndim != 1 or vector.size == 0 or not np.isfinite(vector).all() or np.linalg.norm(vector) == 0:
        raise FaceVerificationError(
            "The face verification model returned an invalid template. Try enrolling again.",
            code="FACE_EMBEDDING_INVALID",
        )
    processing_ms = round((time.perf_counter() - started_at) * 1000, 1)
    if diagnostics is not None:
        diagnostics["retinaface_model_status"] = "ready"
        diagnostics["anti_spoof_model_status"] = "ready"
        diagnostics["face_detection_status"] = "passed"
        diagnostics["face_quality_passed"] = True
        diagnostics["face_detection_confidence"] = float(face["face_confidence"])
        diagnostics["identity_embedding_ms"] = processing_ms
    logger.info("face_embedding_generated processing_ms=%.1f", processing_ms)
    return vector


def create_encrypted_embedding(
    image_bytes: bytes,
    diagnostics: dict[str, int | float | bool | str | None] | None = None,
) -> bytes:
    image = _read_image(image_bytes)
    vector = _embedding(image) if diagnostics is None else _embedding(image, diagnostics)
    return _cipher().encrypt(json.dumps(vector.tolist()).encode("utf-8"))


def compare_encrypted_embedding(
    image_bytes: bytes,
    encrypted_embedding: bytes,
    diagnostics: dict[str, int | float | bool | str | None] | None = None,
) -> float:
    started_at = time.perf_counter()
    image = _read_image(image_bytes)
    candidate = _embedding(image) if diagnostics is None else _embedding(image, diagnostics)
    try:
        saved = np.asarray(json.loads(_cipher().decrypt(encrypted_embedding)), dtype=np.float32)
    except (InvalidToken, ValueError, TypeError) as exc:
        raise FaceVerificationError(
            "The stored face profile could not be decrypted. Enroll again.",
            code="FACE_PROFILE_INVALID",
        ) from exc
    if saved.shape != candidate.shape:
        raise FaceVerificationError(
            "The enrolled face profile is incompatible with the current model. Enroll again.",
            code="FACE_PROFILE_INCOMPATIBLE",
        )
    denominator = float(np.linalg.norm(saved) * np.linalg.norm(candidate))
    if denominator == 0:
        raise FaceVerificationError("The face embedding is invalid.", code="FACE_EMBEDDING_INVALID")
    distance = float(1 - np.dot(saved, candidate) / denominator)
    if not np.isfinite(distance) or distance < -0.001 or distance > 2.001:
        raise FaceVerificationError("The face similarity score is invalid.", code="FACE_EMBEDDING_INVALID")
    normalized_distance = max(0.0, min(2.0, distance))
    matching_ms = round((time.perf_counter() - started_at) * 1000, 1)
    if diagnostics is not None:
        diagnostics["identity_matching_ms"] = matching_ms
    logger.info("face_identity_match_computed processing_ms=%.1f", matching_ms)
    return normalized_distance


def encrypted_embedding_distance(first: bytes, second: bytes) -> float:
    try:
        first_vector = np.asarray(json.loads(_cipher().decrypt(first)), dtype=np.float32)
        second_vector = np.asarray(json.loads(_cipher().decrypt(second)), dtype=np.float32)
    except (InvalidToken, ValueError, TypeError) as exc:
        raise FaceVerificationError(
            "The stored face profile could not be decrypted. Enroll again.",
            code="FACE_PROFILE_INVALID",
        ) from exc
    if (
        first_vector.ndim != 1
        or first_vector.shape != second_vector.shape
        or not np.isfinite(first_vector).all()
        or not np.isfinite(second_vector).all()
    ):
        raise FaceVerificationError(
            "The stored face profile is invalid or incompatible. Enroll again.",
            code="FACE_PROFILE_INCOMPATIBLE",
        )
    denominator = float(np.linalg.norm(first_vector) * np.linalg.norm(second_vector))
    if denominator == 0:
        raise FaceVerificationError("The stored face embedding is invalid.", code="FACE_EMBEDDING_INVALID")
    distance = float(1 - np.dot(first_vector, second_vector) / denominator)
    if not np.isfinite(distance) or distance < -0.001 or distance > 2.001:
        raise FaceVerificationError("The face similarity score is invalid.", code="FACE_EMBEDDING_INVALID")
    return max(0.0, min(2.0, distance))


def verify_liveness_challenge(
    frame_bytes: list[bytes],
    actions: list[str],
    diagnostics: dict[str, int | float | bool | str | None] | None = None,
) -> bytes:
    """Verify prompt-aligned frames and return an open-eye, front-facing frame."""
    started_at = time.perf_counter()
    stats: dict[str, int | float | bool | str | None] = {
        "frames_received": len(frame_bytes),
        "frames_decoded": 0,
        "image_decode_ms": 0.0,
        "landmark_processing_ms": 0.0,
        "landmark_model_init_ms": 0.0,
        "frames_with_face": 0,
        "frames_without_face": 0,
        "frames_with_both_eyes": 0,
        "face_detector": "MediaPipe Face Mesh",
        "face_landmark_detector": "MediaPipe Face Mesh",
        "identity_detector": "RetinaFace",
        "anti_spoof_detector": "DeepFace FasNet",
        "face_landmark_model_status": "not_started",
        "retinaface_model_status": "not_started",
        "anti_spoof_model_status": "not_started",
        "face_detection_status": "pending",
        "face_quality_passed": False,
        "left_eye_landmarks_found": False,
        "right_eye_landmarks_found": False,
        "left_eye_ear_latest": None,
        "right_eye_ear_latest": None,
        "ear_latest": None,
        "blink_detected": "pending",
        "head_turn_detected": "pending",
    }

    def publish() -> None:
        if diagnostics is not None:
            diagnostics.clear()
            diagnostics.update(stats)

    def fail(
        status: Literal["failed", "inconclusive"],
        message: str,
        code: str,
    ) -> NoReturn:
        stats["liveness_status"] = status
        stats["processing_ms"] = round((time.perf_counter() - started_at) * 1000, 1)
        publish()
        raise LivenessVerificationError(
            status,
            message,
            code=code,
            diagnostics=stats,
        )

    if len(actions) != 2 or set(actions) != {"blink", "turn_head"}:
        fail("inconclusive", "Liveness challenge is invalid", "LIVENESS_CHALLENGE_INVALID")
    if (
        len(frame_bytes) > 32
        or len(frame_bytes) < 8 * len(actions)
        or len(frame_bytes) % len(actions) != 0
    ):
        fail(
            "inconclusive",
            "Capture at least 8 camera frames for each liveness prompt",
            "LIVENESS_CAPTURE_INCOMPLETE",
        )
    if len({hashlib.sha256(frame).digest() for frame in frame_bytes}) < 4:
        fail(
            "failed",
            "Repeated camera frames were detected; start a fresh live challenge",
            "LIVENESS_REPLAYED_FRAMES",
        )
    frames_per_action = len(frame_bytes) // len(actions)
    stats["frames_per_action"] = frames_per_action
    minimum_valid_frames = max(
        4,
        math.ceil(frames_per_action * settings.face_liveness_frame_coverage),
    )
    stats["minimum_valid_frames_per_action"] = minimum_valid_frames

    stats["face_landmark_model_status"] = "loading"
    publish()
    model_init_started = time.perf_counter()
    try:
        import mediapipe as mp

        face_mesh = _face_mesh_for_current_thread(mp)
    except Exception as exc:
        stats["face_landmark_model_status"] = "unavailable"
        stats["face_detection_status"] = "unavailable"
        logger.exception("Could not initialize the face-landmark liveness detector")
        fail(
            "inconclusive",
            "The liveness model is unavailable. Try again later.",
            "LIVENESS_MODEL_UNAVAILABLE",
        )
    stats["landmark_model_init_ms"] = round(
        (time.perf_counter() - model_init_started) * 1000,
        1,
    )
    stats["face_landmark_model_status"] = "ready"
    stats["face_detection_status"] = "processing"

    eye_left = (33, 160, 158, 133, 153, 144)
    eye_right = (362, 385, 387, 263, 373, 380)

    def point(landmarks, index):
        return np.array([landmarks[index].x, landmarks[index].y], dtype=np.float32)

    def eye_aspect_ratio(landmarks, indices):
        try:
            points = [point(landmarks, index) for index in indices]
        except (IndexError, TypeError, AttributeError):
            return None
        if not np.isfinite(points).all():
            return None
        p1, p2, p3, p4, p5, p6 = points
        horizontal = float(np.linalg.norm(p1 - p4))
        if horizontal < 1e-5:
            return None
        return float((np.linalg.norm(p2 - p6) + np.linalg.norm(p3 - p5)) / (2 * horizontal))

    ear_values: list[float | None] = []
    nose_values: list[float | None] = []
    try:
        for frame_bytes_item in frame_bytes:
            decode_started = time.perf_counter()
            try:
                image = _read_image(frame_bytes_item)
            except FaceVerificationError as exc:
                fail("inconclusive", str(exc), exc.code)
            stats["image_decode_ms"] = round(
                float(stats["image_decode_ms"] or 0)
                + (time.perf_counter() - decode_started) * 1000,
                1,
            )
            stats["frames_decoded"] = int(stats["frames_decoded"] or 0) + 1
            rgb_image = np.ascontiguousarray(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
            if rgb_image.shape[1] > 640:
                mesh_height = max(1, round(rgb_image.shape[0] * 640 / rgb_image.shape[1]))
                mesh_image = cv2.resize(
                    rgb_image,
                    (640, mesh_height),
                    interpolation=cv2.INTER_AREA,
                )
            else:
                mesh_image = rgb_image
            landmark_started = time.perf_counter()
            result = face_mesh.process(mesh_image)
            stats["landmark_processing_ms"] = round(
                float(stats["landmark_processing_ms"] or 0)
                + (time.perf_counter() - landmark_started) * 1000,
                1,
            )
            if not result.multi_face_landmarks:
                stats["frames_without_face"] = int(stats["frames_without_face"] or 0) + 1
                ear_values.append(None)
                nose_values.append(None)
                continue
            try:
                detected_faces = _deduplicate_landmark_faces(
                    result.multi_face_landmarks
                )
            except FaceVerificationError as exc:
                fail("inconclusive", str(exc), exc.code)
            if len(detected_faces) > 1:
                stats["face_detection_status"] = "multiple_faces"
                fail(
                    "inconclusive",
                    "More than one face was detected. Keep only yourself in view.",
                    "MULTIPLE_FACES_DETECTED",
                )
            stats["frames_with_face"] = int(stats["frames_with_face"] or 0) + 1
            landmarks = detected_faces[0].landmark
            left_ear = eye_aspect_ratio(landmarks, eye_left)
            right_ear = eye_aspect_ratio(landmarks, eye_right)
            if left_ear is not None:
                stats["left_eye_landmarks_found"] = True
                stats["left_eye_ear_latest"] = left_ear
            if right_ear is not None:
                stats["right_eye_landmarks_found"] = True
                stats["right_eye_ear_latest"] = right_ear
            if left_ear is not None and right_ear is not None:
                stats["frames_with_both_eyes"] = int(stats["frames_with_both_eyes"] or 0) + 1
                average_ear = (left_ear + right_ear) / 2
                stats["ear_latest"] = average_ear
                ear_values.append(average_ear)
            else:
                ear_values.append(None)
            try:
                left_eye = point(landmarks, 33)
                right_eye = point(landmarks, 263)
                nose = point(landmarks, 1)
            except (IndexError, TypeError, AttributeError):
                nose_values.append(None)
                continue
            eye_width = float(right_eye[0] - left_eye[0])
            if not np.isfinite([*left_eye, *right_eye, *nose]).all() or abs(eye_width) < 1e-5:
                nose_values.append(None)
                continue
            nose_values.append(float((nose[0] - left_eye[0]) / eye_width))
    except LivenessVerificationError:
        raise
    except FaceSpoofDetectedError as exc:
        fail("failed", str(exc), exc.code)
    except FaceVerificationError as exc:
        fail("inconclusive", str(exc), exc.code)
    except Exception as exc:
        logger.exception("Face landmark liveness analysis failed")
        fail(
            "inconclusive",
            "Could not validate the liveness challenge. Try again.",
            "LIVENESS_PROCESSING_FAILED",
        )

    stats["face_detection_status"] = "passed"
    for action_index, action in enumerate(actions):
        start = action_index * frames_per_action
        end = start + frames_per_action
        action_ear_values = ear_values[start:end]
        action_nose_values = nose_values[start:end]
        valid_face_frames = sum(value is not None for value in action_nose_values)
        if valid_face_frames < minimum_valid_frames:
            stats["face_detection_status"] = "unstable"
            fail(
                "inconclusive",
                f"Face detection was unstable during the {action.replace('_', ' ')} prompt. "
                "Keep your full face centered and the lighting even, then retry.",
                "NO_FACE_DETECTED",
            )
        if action == "blink":
            valid_eye_values = [
                (index, value)
                for index, value in enumerate(action_ear_values)
                if value is not None
            ]
            if len(valid_eye_values) < minimum_valid_frames:
                fail(
                    "inconclusive",
                    "Both eye landmarks were not visible in enough frames. Keep both eyes clear and retry.",
                    "EYE_LANDMARKS_NOT_FOUND",
                )
            baseline = float(np.median([value for _, value in valid_eye_values[:3]]))
            minimum_ear = min(value for _, value in valid_eye_values)
            stats["ear_baseline"] = baseline
            stats["ear_minimum"] = minimum_ear
            if baseline < settings.face_blink_minimum_open_ear:
                stats["blink_detected"] = False
                fail(
                    "inconclusive",
                    "Keep your eyes open until the blink prompt begins, then blink naturally.",
                    "BLINK_BASELINE_UNAVAILABLE",
                )
            closed_threshold = baseline * settings.face_blink_closed_ear_ratio
            open_threshold = baseline * settings.face_blink_open_ear_ratio
            stats["ear_closed_threshold"] = closed_threshold
            stats["ear_open_threshold"] = open_threshold
            blink_detected = any(
                value <= closed_threshold
                and any(previous >= open_threshold for _, previous in valid_eye_values[:position])
                and any(following >= open_threshold for _, following in valid_eye_values[position + 1 :])
                for position, (_, value) in enumerate(valid_eye_values)
            )
            stats["blink_detected"] = blink_detected
            if not blink_detected:
                fail(
                    "failed",
                    "Blink challenge was not detected. Keep your eyes open at first, then blink naturally when prompted.",
                    "BLINK_CHALLENGE_FAILED",
                )
        elif action == "turn_head":
            valid_nose_values = [
                value for value in action_nose_values if value is not None
            ]
            if len(valid_nose_values) < minimum_valid_frames:
                fail(
                    "inconclusive",
                    "Face angle could not be validated. Keep your face visible while turning.",
                    "FACE_ANGLE_INVALID",
                )
            baseline = float(np.median(valid_nose_values[:2]))
            largest_turn = max(abs(value - baseline) for value in valid_nose_values)
            stats["head_turn_delta"] = largest_turn
            if (
                largest_turn < settings.face_head_turn_minimum_delta
                or abs(valid_nose_values[-1] - baseline)
                > settings.face_head_return_max_delta
            ):
                stats["head_turn_detected"] = False
                fail(
                    "failed",
                    "Head movement was not detected. Turn a little farther, then face the camera again.",
                    "HEAD_TURN_CHALLENGE_FAILED",
                )
            stats["head_turn_detected"] = True

    blink_start = actions.index("blink") * frames_per_action
    blink_end = blink_start + frames_per_action
    open_threshold = float(stats["ear_open_threshold"] or 0)
    verification_candidates = [
        index
        for index in range(blink_start, blink_end)
        if ear_values[index] is not None
        and ear_values[index] >= open_threshold
        and nose_values[index] is not None
        and 0.35 <= nose_values[index] <= 0.65
    ]
    if not verification_candidates:
        fail(
            "inconclusive",
            "No clear, front-facing frame was captured during the blink prompt. Face the camera and try again.",
            "LIVENESS_FACE_FRAME_UNAVAILABLE",
        )
    verification_index = verification_candidates[len(verification_candidates) // 2]
    stats["face_detection_status"] = "passed"
    stats["retinaface_model_status"] = "pending_identity_check"
    stats["anti_spoof_model_status"] = "pending_identity_check"
    stats["selected_frame_index"] = verification_index
    stats["face_detection_status"] = "passed"
    stats["processing_ms"] = round((time.perf_counter() - started_at) * 1000, 1)
    stats["liveness_status"] = "passed"
    publish()
    logger.info(
        "liveness_frames_processed received=%d decoded=%d faces=%d eyes=%d processing_ms=%.1f",
        stats["frames_received"],
        stats["frames_decoded"],
        stats["frames_with_face"],
        stats["frames_with_both_eyes"],
        (time.perf_counter() - started_at) * 1000,
    )
    return frame_bytes[verification_index]
