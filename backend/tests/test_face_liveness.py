from types import SimpleNamespace

import numpy as np
import pytest

from app.services import face
from app.services.face import FaceVerificationError


def _landmarks(ear: float, nose_x: float) -> list[SimpleNamespace]:
    points = [SimpleNamespace(x=0.5, y=0.5) for _ in range(478)]

    def set_point(index: int, x: float, y: float) -> None:
        points[index] = SimpleNamespace(x=x, y=y)

    set_point(33, 0.3, 0.5)
    set_point(133, 0.4, 0.5)
    set_point(263, 0.7, 0.5)
    set_point(362, 0.6, 0.5)
    half_height = ear * 0.1
    for upper_index, lower_index in ((160, 144), (158, 153), (385, 380), (387, 373)):
        set_point(upper_index, 0.5, 0.5 - half_height)
        set_point(lower_index, 0.5, 0.5 + half_height)
    set_point(1, nose_x, 0.55)
    return points


def _fake_mediapipe(sequence: list[list[SimpleNamespace]]):
    class FakeFaceMesh:
        def __init__(self, **_kwargs):
            self.index = 0

        def process(self, _image):
            points = sequence[self.index]
            self.index += 1
            return SimpleNamespace(
                multi_face_landmarks=[SimpleNamespace(landmark=points)]
            )

        def close(self):
            return None

    return SimpleNamespace(
        solutions=SimpleNamespace(
            face_mesh=SimpleNamespace(FaceMesh=FakeFaceMesh)
        )
    )


def _frames(count: int) -> list[bytes]:
    return [f"frame-{index}".encode("ascii") for index in range(count)]


def test_liveness_requires_requested_blink_and_head_turn(monkeypatch) -> None:
    sequence = [
        *[_landmarks(0.30, 0.50) for _ in range(4)],
        _landmarks(0.05, 0.50),
        *[_landmarks(0.30, 0.50) for _ in range(3)],
        _landmarks(0.30, 0.50),
        _landmarks(0.30, 0.50),
        _landmarks(0.30, 0.52),
        _landmarks(0.30, 0.56),
        _landmarks(0.30, 0.62),
        _landmarks(0.30, 0.62),
        _landmarks(0.30, 0.56),
        _landmarks(0.30, 0.50),
    ]
    monkeypatch.setitem(__import__("sys").modules, "mediapipe", _fake_mediapipe(sequence))
    monkeypatch.setattr(face, "_read_image", lambda _data: np.zeros((160, 160, 3), dtype=np.uint8))
    monkeypatch.setattr(face, "_real_single_face", lambda _image: None)

    face.verify_liveness_challenge(_frames(len(sequence)), ["blink", "turn_head"])


def test_liveness_checks_each_randomized_action_in_its_own_frame_segment(monkeypatch) -> None:
    turn_frames = [
        _landmarks(0.30, nose_x)
        for nose_x in (0.50, 0.50, 0.52, 0.56, 0.62, 0.62, 0.56, 0.50)
    ]
    blink_frames = [
        *[_landmarks(0.30, 0.50) for _ in range(3)],
        _landmarks(0.05, 0.50),
        *[_landmarks(0.30, 0.50) for _ in range(4)],
    ]
    sequence = [*turn_frames, *blink_frames]
    monkeypatch.setitem(__import__("sys").modules, "mediapipe", _fake_mediapipe(sequence))
    monkeypatch.setattr(face, "_read_image", lambda _data: np.zeros((160, 160, 3), dtype=np.uint8))
    monkeypatch.setattr(face, "_real_single_face", lambda _image: None)

    face.verify_liveness_challenge(
        _frames(len(sequence)),
        ["turn_head", "blink"],
    )


def test_liveness_requires_enough_frames_for_every_action() -> None:
    with pytest.raises(FaceVerificationError, match="8 camera frames for each"):
        face.verify_liveness_challenge([b"frame"] * 10, ["blink", "turn_head"])


def test_liveness_rejects_missing_blink_and_multiple_faces(monkeypatch) -> None:
    sequence = [
        *[_landmarks(0.30, 0.50) for _ in range(8)],
        *[_landmarks(0.30, 0.50) for _ in range(4)],
        *[_landmarks(0.30, nose_x) for nose_x in (0.50, 0.52, 0.56, 0.62, 0.62, 0.56, 0.52, 0.50)],
    ]
    monkeypatch.setitem(__import__("sys").modules, "mediapipe", _fake_mediapipe(sequence))
    monkeypatch.setattr(face, "_read_image", lambda _data: np.zeros((160, 160, 3), dtype=np.uint8))
    monkeypatch.setattr(face, "_real_single_face", lambda _image: None)

    with pytest.raises(FaceVerificationError, match="Blink challenge") as failed:
        face.verify_liveness_challenge(_frames(16), ["blink", "turn_head"])
    assert failed.value.status == "failed"

    class MultipleFaces:
        def __init__(self, **_kwargs):
            pass

        def process(self, _image):
            return SimpleNamespace(
                multi_face_landmarks=[
                    SimpleNamespace(landmark=sequence[0]),
                    SimpleNamespace(landmark=sequence[0]),
                ]
            )

        def close(self):
            return None

    monkeypatch.setitem(
        __import__("sys").modules,
        "mediapipe",
        SimpleNamespace(solutions=SimpleNamespace(face_mesh=SimpleNamespace(FaceMesh=MultipleFaces))),
    )
    with pytest.raises(FaceVerificationError, match="exactly one face") as inconclusive:
        face.verify_liveness_challenge(_frames(16), ["blink", "turn_head"])
    assert inconclusive.value.status == "inconclusive"


def test_liveness_rejects_replayed_identical_frames() -> None:
    with pytest.raises(FaceVerificationError, match="Repeated camera frames") as replay:
        face.verify_liveness_challenge([b"same-frame"] * 16, ["blink", "turn_head"])
    assert replay.value.status == "failed"
