import base64
import hashlib
import json
import logging
from typing import Literal

import cv2
import numpy as np
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings

logger = logging.getLogger(__name__)


class FaceVerificationError(Exception):
    pass


class FaceSpoofDetectedError(FaceVerificationError):
    pass


class LivenessVerificationError(FaceVerificationError):
    def __init__(self, status: Literal["failed", "inconclusive"], message: str) -> None:
        self.status = status
        super().__init__(message)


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
    if not image_bytes or len(image_bytes) > settings.max_image_bytes:
        raise FaceVerificationError("Image is empty or exceeds the upload limit")
    image = cv2.imdecode(np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise FaceVerificationError("Uploaded file is not a valid image")
    height, width = image.shape[:2]
    if min(height, width) < 160:
        raise FaceVerificationError("Image resolution is too low; use a clear image at least 160 pixels wide")
    if max(height, width) > 4096:
        raise FaceVerificationError("Image dimensions exceed the processing limit")
    grayscale = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    brightness = float(np.mean(grayscale))
    if brightness < 25 or brightness > 235:
        raise FaceVerificationError("Image lighting is too low or washed out; adjust the room lighting")
    sharpness = float(cv2.Laplacian(grayscale, cv2.CV_64F).var())
    if not np.isfinite(sharpness) or sharpness < 4:
        raise FaceVerificationError("Image is too blurry; hold the camera steady and try again")
    return image


def _real_single_face(image: np.ndarray) -> None:
    try:
        from deepface import DeepFace

        faces = DeepFace.extract_faces(
            img_path=image,
            detector_backend="retinaface",
            enforce_detection=True,
            align=True,
            anti_spoofing=True,
        )
    except Exception as exc:
        logger.exception("Face detection or liveness verification failed")
        raise FaceVerificationError("Face detection or liveness verification failed") from exc
    if len(faces) != 1:
        raise FaceVerificationError("Exactly one face must be visible")
    face = faces[0]
    if not face.get("is_real", False):
        raise FaceSpoofDetectedError("Liveness verification failed; use a live camera capture")


def _embedding(image: np.ndarray) -> np.ndarray:
    try:
        from deepface import DeepFace

        result = DeepFace.represent(
            img_path=image,
            model_name=settings.face_model,
            detector_backend="retinaface",
            enforce_detection=True,
            align=True,
        )
    except Exception as exc:
        logger.exception("Face embedding generation failed")
        raise FaceVerificationError("Could not create a face embedding") from exc
    if len(result) != 1:
        raise FaceVerificationError("Exactly one face must be visible")
    try:
        confidence = float(result[0].get("face_confidence", 0))
    except (TypeError, ValueError, OverflowError) as exc:
        raise FaceVerificationError("Face detector returned an invalid quality score") from exc
    if not np.isfinite(confidence) or confidence < 0.8:
        raise FaceVerificationError("Face quality is too low; improve lighting and face the camera")
    vector = np.asarray(result[0]["embedding"], dtype=np.float32)
    if vector.ndim != 1 or vector.size == 0 or not np.isfinite(vector).all() or np.linalg.norm(vector) == 0:
        raise FaceVerificationError("Face embedding was invalid")
    return vector


def create_encrypted_embedding(image_bytes: bytes) -> bytes:
    image = _read_image(image_bytes)
    _real_single_face(image)
    vector = _embedding(image)
    return _cipher().encrypt(json.dumps(vector.tolist()).encode("utf-8"))


def compare_encrypted_embedding(image_bytes: bytes, encrypted_embedding: bytes) -> float:
    image = _read_image(image_bytes)
    _real_single_face(image)
    candidate = _embedding(image)
    try:
        saved = np.asarray(json.loads(_cipher().decrypt(encrypted_embedding)), dtype=np.float32)
    except (InvalidToken, ValueError, TypeError) as exc:
        raise FaceVerificationError("Stored face profile could not be decrypted") from exc
    if saved.shape != candidate.shape:
        raise FaceVerificationError("Face profile model is incompatible; enroll again")
    denominator = float(np.linalg.norm(saved) * np.linalg.norm(candidate))
    if denominator == 0:
        raise FaceVerificationError("Face embedding was invalid")
    distance = float(1 - np.dot(saved, candidate) / denominator)
    if not np.isfinite(distance) or distance < -0.001 or distance > 2.001:
        raise FaceVerificationError("Face similarity score was invalid")
    return max(0.0, min(2.0, distance))


def encrypted_embedding_distance(first: bytes, second: bytes) -> float:
    try:
        first_vector = np.asarray(json.loads(_cipher().decrypt(first)), dtype=np.float32)
        second_vector = np.asarray(json.loads(_cipher().decrypt(second)), dtype=np.float32)
    except (InvalidToken, ValueError, TypeError) as exc:
        raise FaceVerificationError("Stored face profile could not be decrypted") from exc
    if (
        first_vector.ndim != 1
        or first_vector.shape != second_vector.shape
        or not np.isfinite(first_vector).all()
        or not np.isfinite(second_vector).all()
    ):
        raise FaceVerificationError("Stored face profile is invalid or incompatible")
    denominator = float(np.linalg.norm(first_vector) * np.linalg.norm(second_vector))
    if denominator == 0:
        raise FaceVerificationError("Stored face embedding was invalid")
    distance = float(1 - np.dot(first_vector, second_vector) / denominator)
    if not np.isfinite(distance) or distance < -0.001 or distance > 2.001:
        raise FaceVerificationError("Face similarity score was invalid")
    return max(0.0, min(2.0, distance))


def verify_liveness_challenge(frame_bytes: list[bytes], actions: list[str]) -> None:
    """Verify prompt-aligned camera frames, raising a typed non-success outcome."""
    if len(actions) != 2 or set(actions) != {"blink", "turn_head"}:
        raise LivenessVerificationError("inconclusive", "Liveness challenge is invalid")
    if (
        len(frame_bytes) > 32
        or len(frame_bytes) < 8 * len(actions)
        or len(frame_bytes) % len(actions) != 0
    ):
        raise LivenessVerificationError(
            "inconclusive",
            "Capture at least 8 camera frames for each liveness prompt",
        )
    if len({hashlib.sha256(frame).digest() for frame in frame_bytes}) < 4:
        raise LivenessVerificationError(
            "failed",
            "Repeated camera frames were detected; start a fresh live challenge",
        )
    frames_per_action = len(frame_bytes) // len(actions)

    try:
        import mediapipe as mp

        face_mesh = mp.solutions.face_mesh.FaceMesh(
            static_image_mode=True,
            max_num_faces=2,
            refine_landmarks=True,
            min_detection_confidence=0.65,
        )
    except Exception as exc:
        logger.exception("Could not initialize the face-landmark liveness detector")
        raise LivenessVerificationError("inconclusive", "Liveness verification is unavailable") from exc

    eye_left = (33, 160, 158, 133, 153, 144)
    eye_right = (362, 385, 387, 263, 373, 380)

    def point(landmarks, index):
        return np.array([landmarks[index].x, landmarks[index].y], dtype=np.float32)

    def eye_aspect_ratio(landmarks, indices):
        p1, p2, p3, p4, p5, p6 = [point(landmarks, index) for index in indices]
        horizontal = float(np.linalg.norm(p1 - p4))
        if horizontal < 1e-5:
            return 0.0
        return float((np.linalg.norm(p2 - p6) + np.linalg.norm(p3 - p5)) / (2 * horizontal))

    ear_values: list[float] = []
    nose_values: list[float] = []
    try:
        for frame_bytes_item in frame_bytes:
            image = _read_image(frame_bytes_item)
            rgb_image = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
            result = face_mesh.process(rgb_image)
            if not result.multi_face_landmarks or len(result.multi_face_landmarks) != 1:
                raise FaceVerificationError("Keep exactly one face visible throughout the liveness check")
            landmarks = result.multi_face_landmarks[0].landmark
            ear = (eye_aspect_ratio(landmarks, eye_left) + eye_aspect_ratio(landmarks, eye_right)) / 2
            eye_span = float(np.linalg.norm(point(landmarks, 33) - point(landmarks, 263)))
            if eye_span < 1e-5:
                raise FaceVerificationError("Face angle could not be validated")
            ear_values.append(ear)
            nose_values.append(float((point(landmarks, 1)[0] - point(landmarks, 33)[0]) / (point(landmarks, 263)[0] - point(landmarks, 33)[0])))
    except FaceSpoofDetectedError as exc:
        raise LivenessVerificationError("failed", str(exc)) from exc
    except FaceVerificationError as exc:
        raise LivenessVerificationError("inconclusive", str(exc)) from exc
    except Exception as exc:
        logger.exception("Face landmark liveness analysis failed")
        raise LivenessVerificationError("inconclusive", "Could not validate the liveness challenge") from exc
    finally:
        try:
            face_mesh.close()
        except Exception:
            logger.exception("Could not close the face-landmark liveness detector")

    sample_indexes = sorted({0, len(frame_bytes) // 2, len(frame_bytes) - 1})
    try:
        for index in sample_indexes:
            _real_single_face(_read_image(frame_bytes[index]))
    except FaceSpoofDetectedError as exc:
        raise LivenessVerificationError("failed", str(exc)) from exc
    except FaceVerificationError as exc:
        raise LivenessVerificationError("inconclusive", str(exc)) from exc

    for action_index, action in enumerate(actions):
        start = action_index * frames_per_action
        end = start + frames_per_action
        action_ear_values = ear_values[start:end]
        action_nose_values = nose_values[start:end]
        if action == "blink":
            blink_detected = any(
                action_ear_values[closed_index] < 0.18
                and max(action_ear_values[:closed_index], default=0) > 0.22
                and max(action_ear_values[closed_index + 1 :], default=0) > 0.22
                for closed_index in range(1, len(action_ear_values) - 1)
            )
            if not blink_detected:
                raise LivenessVerificationError(
                    "failed",
                    "Blink challenge was not detected; follow the on-screen prompt",
                )
        elif action == "turn_head":
            baseline = float(np.median(action_nose_values[:2]))
            largest_turn = max(abs(value - baseline) for value in action_nose_values)
            if largest_turn < 0.07 or abs(action_nose_values[-1] - baseline) > 0.06:
                raise LivenessVerificationError(
                    "failed",
                    "Head movement challenge was not detected; turn slightly, then face the camera"
                )
