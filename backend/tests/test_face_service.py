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
    with pytest.raises(FaceVerificationError, match="not a valid image"):
        face._read_image(b"not an image")

    with pytest.raises(FaceVerificationError, match="resolution is too low"):
        face._read_image(_encoded(np.full((120, 160, 3), 120, dtype=np.uint8)))

    with pytest.raises(FaceVerificationError, match="lighting is too low"):
        face._read_image(_encoded(np.full((200, 200, 3), 10, dtype=np.uint8)))

    with pytest.raises(FaceVerificationError, match="too blurry"):
        face._read_image(_encoded(np.full((200, 200, 3), 120, dtype=np.uint8)))

    face._read_image(_encoded(_texture()))


def test_deepface_detector_requires_one_real_face(monkeypatch) -> None:
    calls: list[dict[str, object]] = []

    class FakeDeepFace:
        @staticmethod
        def extract_faces(**kwargs):
            calls.append(kwargs)
            return [{"is_real": True}]

    monkeypatch.setitem(sys.modules, "deepface", SimpleNamespace(DeepFace=FakeDeepFace))
    face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))

    assert calls[0]["detector_backend"] == "retinaface"
    assert calls[0]["anti_spoofing"] is True

    FakeDeepFace.extract_faces = staticmethod(lambda **_kwargs: [{"is_real": False}])
    with pytest.raises(FaceVerificationError, match="Liveness verification failed"):
        face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))

    FakeDeepFace.extract_faces = staticmethod(lambda **_kwargs: [{"is_real": True}, {"is_real": True}])
    with pytest.raises(FaceVerificationError, match="Exactly one face"):
        face._real_single_face(np.zeros((160, 160, 3), dtype=np.uint8))


def test_embedding_generation_checks_detector_quality_and_vector(monkeypatch) -> None:
    class FakeDeepFace:
        result = [{"face_confidence": 0.95, "embedding": [1.0, 0.0]}]

        @classmethod
        def represent(cls, **_kwargs):
            return cls.result

    monkeypatch.setitem(sys.modules, "deepface", SimpleNamespace(DeepFace=FakeDeepFace))
    vector = face._embedding(np.zeros((160, 160, 3), dtype=np.uint8))
    assert np.array_equal(vector, np.asarray([1.0, 0.0], dtype=np.float32))

    FakeDeepFace.result = [{"face_confidence": float("nan"), "embedding": [1.0, 0.0]}]
    with pytest.raises(FaceVerificationError, match="quality is too low"):
        face._embedding(np.zeros((160, 160, 3), dtype=np.uint8))

    FakeDeepFace.result = [{"face_confidence": 0.95, "embedding": [float("inf"), 0.0]}]
    with pytest.raises(FaceVerificationError, match="embedding was invalid"):
        face._embedding(np.zeros((160, 160, 3), dtype=np.uint8))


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
