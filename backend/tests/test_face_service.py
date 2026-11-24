from io import BytesIO, TextIOWrapper
import sys
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from cryptography.fernet import Fernet

from app.core.config import settings
from app.services import face
from app.services.face import FaceVerificationError


def _encoded(image: np.ndarray) -> bytes:
    success, encoded = cv2.imencode(".jpg", image)
    assert success
    return encoded.tobytes()


def _texture(seed: int = 4) -> np.ndarray:
    generator = np.random.default_rng(seed)
    return generator.integers(60, 190, size=(240, 240, 3), dtype=np.uint8)


def test_image_quality_rejects_bad_formats_resolution_lighting_and_blur() -> None:
    with pytest.raises(FaceVerificationError) as invalid:
        face._read_image(b"not an image")
    assert invalid.value.code == "INVALID_IMAGE"

    with pytest.raises(FaceVerificationError) as dimensions:
        face._read_image(_encoded(np.full((120, 160, 3), 120, dtype=np.uint8)))
    assert dimensions.value.code == "IMAGE_DIMENSIONS_INVALID"

    with pytest.raises(FaceVerificationError) as dark:
        face._read_image(_encoded(np.full((200, 200, 3), 10, dtype=np.uint8)))
    assert dark.value.code == "IMAGE_TOO_DARK"

    with pytest.raises(FaceVerificationError) as blurry:
        face._read_image(_encoded(np.full((200, 200, 3), 120, dtype=np.uint8)))
    assert blurry.value.code == "IMAGE_BLURRY"

    face._read_image(_encoded(_texture()))


def test_image_decoder_preserves_opencv_bgr_channel_order() -> None:
    source = _texture()
    success, encoded = cv2.imencode(".png", source)
    assert success

    decoded = face._read_image(encoded.tobytes())

    assert np.array_equal(decoded, source)


def _detected_face(
    *,
    is_real: bool = True,
    confidence: float = 0.95,
    x: int = 40,
    y: int = 30,
    width: int = 80,
    height: int = 100,
) -> dict[str, object]:
    return {
        "is_real": is_real,
        "antispoof_score": 0.96,
        "confidence": confidence,
        "facial_area": {"x": x, "y": y, "w": width, "h": height},
    }


def test_deepface_detector_requires_one_real_face(monkeypatch) -> None:
    calls: list[dict[str, object]] = []

    class FakeDeepFace:
        @staticmethod
        def extract_faces(**kwargs):
            calls.append(kwargs)
            return [_detected_face()]

    monkeypatch.setitem(sys.modules, "deepface", SimpleNamespace(DeepFace=FakeDeepFace))
    face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))

    assert calls[0]["detector_backend"] == "retinaface"
    assert calls[0]["anti_spoofing"] is True
    assert calls[0]["color_face"] == "rgb"
    assert calls[0]["img_path"].shape == (160, 160, 3)

    FakeDeepFace.extract_faces = staticmethod(lambda **_kwargs: [_detected_face(is_real=False)])
    with pytest.raises(FaceVerificationError, match="anti-spoof model flagged") as suspected:
        face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))
    assert suspected.value.code == "SPOOF_SUSPECTED"

    FakeDeepFace.extract_faces = staticmethod(lambda **_kwargs: [_detected_face(), _detected_face()])
    face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))

    FakeDeepFace.extract_faces = staticmethod(
        lambda **_kwargs: [_detected_face(), _detected_face(x=130)]
    )
    with pytest.raises(FaceVerificationError) as multiple:
        face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))
    assert multiple.value.code == "MULTIPLE_FACES_DETECTED"

    FakeDeepFace.extract_faces = staticmethod(lambda **_kwargs: [])
    with pytest.raises(FaceVerificationError) as missing:
        face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))
    assert missing.value.code == "NO_FACE_DETECTED"

    class SpoofDetected(Exception):
        pass

    def reject_spoof(**_kwargs):
        raise SpoofDetected("model flagged a spoof")

    FakeDeepFace.extract_faces = staticmethod(reject_spoof)
    with pytest.raises(face.FaceSpoofDetectedError) as spoof:
        face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))
    assert spoof.value.code == "SPOOF_SUSPECTED"


def test_anti_spoof_result_requires_a_valid_confidence_score(monkeypatch) -> None:
    class FakeDeepFace:
        @staticmethod
        def extract_faces(**_kwargs):
            return [{**_detected_face(), "antispoof_score": float("nan")}]

    monkeypatch.setitem(sys.modules, "deepface", SimpleNamespace(DeepFace=FakeDeepFace))
    with pytest.raises(FaceVerificationError) as invalid:
        face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))
    assert invalid.value.code == "LIVENESS_RESULT_INVALID"


def test_face_model_errors_are_distinguished_from_detection_failures(monkeypatch) -> None:
    class FakeDeepFace:
        @staticmethod
        def extract_faces(**_kwargs):
            raise OSError("model weights unavailable")

    monkeypatch.setitem(sys.modules, "deepface", SimpleNamespace(DeepFace=FakeDeepFace))
    with pytest.raises(FaceVerificationError) as error:
        face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))
    assert error.value.code == "FACE_MODEL_UNAVAILABLE"


@pytest.mark.parametrize(
    ("area", "expected_code"),
    [
        ({"x": 0, "y": 30, "w": 80, "h": 100}, "FACE_PARTIALLY_OUT_OF_FRAME"),
        ({"x": 70, "y": 70, "w": 20, "h": 20}, "FACE_TOO_FAR"),
    ],
)
def test_face_bounds_require_a_centered_close_face(monkeypatch, area, expected_code) -> None:
    class FakeDeepFace:
        @staticmethod
        def extract_faces(**_kwargs):
            return [{**_detected_face(), "facial_area": area}]

    monkeypatch.setitem(sys.modules, "deepface", SimpleNamespace(DeepFace=FakeDeepFace))
    with pytest.raises(FaceVerificationError) as error:
        face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))
    assert error.value.code == expected_code


def test_face_detection_confidence_threshold_is_configurable(monkeypatch) -> None:
    class FakeDeepFace:
        @staticmethod
        def extract_faces(**_kwargs):
            return [_detected_face(confidence=0.95)]

    monkeypatch.setitem(sys.modules, "deepface", SimpleNamespace(DeepFace=FakeDeepFace))
    monkeypatch.setattr(settings, "face_detection_confidence_threshold", 0.98)

    with pytest.raises(FaceVerificationError) as error:
        face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))

    assert error.value.code == "FACE_QUALITY_TOO_LOW"


def test_deepface_model_download_logs_work_with_windows_console_encoding(monkeypatch) -> None:
    output = TextIOWrapper(BytesIO(), encoding="cp1252")
    monkeypatch.setattr(face.sys, "stdout", output)

    class FakeDeepFace:
        @staticmethod
        def extract_faces(**_kwargs):
            print("🔗 model weights", file=sys.stdout)
            return [_detected_face()]

    monkeypatch.setitem(sys.modules, "deepface", SimpleNamespace(DeepFace=FakeDeepFace))
    face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))
    output.flush()

    assert b"\\U0001f517 model weights" in output.buffer.getvalue()


def test_embedding_generation_checks_detector_quality_and_vector(monkeypatch) -> None:
    class FakeDeepFace:
        result = [{
            "face_confidence": 0.95,
            "facial_area": {"x": 40, "y": 30, "w": 80, "h": 100},
            "embedding": [1.0, 0.0],
        }]

        @classmethod
        def represent(cls, **_kwargs):
            return cls.result

    monkeypatch.setitem(sys.modules, "deepface", SimpleNamespace(DeepFace=FakeDeepFace))
    vector = face._embedding(np.zeros((160, 160, 3), dtype=np.uint8))
    assert np.array_equal(vector, np.asarray([1.0, 0.0], dtype=np.float32))

    FakeDeepFace.result = [{
        "face_confidence": float("nan"),
        "facial_area": {"x": 40, "y": 30, "w": 80, "h": 100},
        "embedding": [1.0, 0.0],
    }]
    with pytest.raises(FaceVerificationError) as low_quality:
        face._embedding(np.zeros((160, 160, 3), dtype=np.uint8))
    assert low_quality.value.code == "FACE_DETECTION_RESULT_INVALID"

    FakeDeepFace.result = [{
        "face_confidence": 0.95,
        "facial_area": {"x": 40, "y": 30, "w": 80, "h": 100},
        "embedding": [float("inf"), 0.0],
    }]
    with pytest.raises(FaceVerificationError) as invalid_vector:
        face._embedding(np.zeros((160, 160, 3), dtype=np.uint8))
    assert invalid_vector.value.code == "FACE_EMBEDDING_INVALID"


def test_encrypted_templates_match_using_computed_cosine_distance(monkeypatch) -> None:
    monkeypatch.setattr(settings, "face_encryption_key", Fernet.generate_key().decode("ascii"))
    monkeypatch.setattr(face, "_read_image", lambda _data: np.zeros((160, 160, 3), dtype=np.uint8))
    monkeypatch.setattr(face, "_real_single_face", lambda _image: None)
    monkeypatch.setattr(face, "_embedding", lambda _image: np.asarray([1.0, 0.0], dtype=np.float32))
    encrypted_profile = face.create_encrypted_embedding(b"live enrollment frame")

    monkeypatch.setattr(
        face,
        "_embedding",
        lambda _image: np.asarray([0.8, 0.6], dtype=np.float32),
    )
    distance = face.compare_encrypted_embedding(b"live verification frame", encrypted_profile)
    assert distance == pytest.approx(0.2)
    assert face.encrypted_embedding_distance(encrypted_profile, encrypted_profile) == pytest.approx(0.0)

    with pytest.raises(FaceVerificationError, match="could not be decrypted"):
        face.compare_encrypted_embedding(b"live verification frame", b"invalid")
