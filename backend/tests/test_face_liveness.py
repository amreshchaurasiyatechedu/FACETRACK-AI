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


def _fake_mediapipe(
    sequence: list[list[SimpleNamespace] | None],
    processed_images: list[np.ndarray] | None = None,
):
    class FakeFaceMesh:
        def __init__(self, **_kwargs):
            self.index = 0

        def process(self, image):
            if processed_images is not None:
                processed_images.append(image.copy())
            points = sequence[self.index]
            self.index += 1
            return SimpleNamespace(
                multi_face_landmarks=(
                    [SimpleNamespace(landmark=points)] if points is not None else []
                )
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
    processed_images: list[np.ndarray] = []
    bgr_frame = np.zeros((160, 160, 3), dtype=np.uint8)
    bgr_frame[0, 0] = [10, 100, 200]
    monkeypatch.setitem(
        __import__("sys").modules,
        "mediapipe",
        _fake_mediapipe(sequence, processed_images),
    )
    monkeypatch.setattr(face, "_read_image", lambda _data: bgr_frame)
    monkeypatch.setattr(face, "_real_single_face", lambda _image: None)

    assert face.verify_liveness_challenge(
        _frames(len(sequence)), ["blink", "turn_head"]
    ) == b"frame-3"
    assert np.array_equal(processed_images[0][0, 0], np.asarray([200, 100, 10]))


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

    verification_frame = face.verify_liveness_challenge(
        _frames(len(sequence)),
        ["turn_head", "blink"],
    )
    assert verification_frame == b"frame-12"


def test_liveness_accepts_twelve_samples_per_prompt_and_reports_model_status(monkeypatch) -> None:
    blink_frames = [
        *[_landmarks(0.30, 0.50) for _ in range(4)],
        _landmarks(0.05, 0.50),
        *[_landmarks(0.30, 0.50) for _ in range(7)],
    ]
    turn_frames = [
        _landmarks(0.30, nose_x)
        for nose_x in (0.50, 0.50, 0.52, 0.56, 0.62, 0.62, 0.62, 0.56, 0.52, 0.50, 0.50, 0.50)
    ]
    monkeypatch.setitem(
        __import__("sys").modules,
        "mediapipe",
        _fake_mediapipe([*blink_frames, *turn_frames]),
    )
    monkeypatch.setattr(
        face,
        "_read_image",
        lambda _data: np.zeros((160, 160, 3), dtype=np.uint8),
    )
    monkeypatch.setattr(
        face,
        "_real_single_face",
        lambda _image: {"confidence": 0.95},
    )
    diagnostics: dict[str, int | float | bool | str | None] = {}

    verification_frame = face.verify_liveness_challenge(
        _frames(24),
        ["blink", "turn_head"],
        diagnostics=diagnostics,
    )

    assert verification_frame == b"frame-6"
    assert diagnostics["frames_per_action"] == 12
    assert diagnostics["face_detector"] == "MediaPipe Face Mesh"
    assert diagnostics["identity_detector"] == "RetinaFace"
    assert diagnostics["face_landmark_model_status"] == "ready"
    assert diagnostics["retinaface_model_status"] == "pending_identity_check"
    assert diagnostics["anti_spoof_model_status"] == "pending_identity_check"
    assert diagnostics["blink_detected"] is True
    assert isinstance(diagnostics["processing_ms"], float)


def test_liveness_recovers_from_isolated_face_mesh_misses_and_reports_counts(monkeypatch) -> None:
    blink_frames = [
        _landmarks(0.30, 0.50),
        None,
        *[_landmarks(0.30, 0.50) for _ in range(2)],
        _landmarks(0.05, 0.50),
        *[_landmarks(0.30, 0.50) for _ in range(3)],
    ]
    turn_frames = [
        _landmarks(0.30, nose_x)
        for nose_x in (0.50, 0.50, 0.52, 0.56, 0.62, 0.62, 0.56, 0.50)
    ]
    sequence = [*blink_frames, *turn_frames]
    monkeypatch.setitem(__import__("sys").modules, "mediapipe", _fake_mediapipe(sequence))
    monkeypatch.setattr(face, "_read_image", lambda _data: np.zeros((160, 160, 3), dtype=np.uint8))
    monkeypatch.setattr(face, "_real_single_face", lambda _image: None)
    diagnostics: dict[str, int | float | bool | str | None] = {}

    frame = face.verify_liveness_challenge(
        _frames(16),
        ["blink", "turn_head"],
        diagnostics=diagnostics,
    )

    assert frame == b"frame-5"
    assert diagnostics["frames_received"] == 16
    assert diagnostics["frames_decoded"] == 16
    assert diagnostics["frames_with_face"] == 15
    assert diagnostics["frames_without_face"] == 1
    assert diagnostics["frames_with_both_eyes"] == 15
    assert diagnostics["blink_detected"] is True
    assert diagnostics["head_turn_detected"] is True


def test_liveness_rejects_face_detection_below_required_sequence_coverage(monkeypatch) -> None:
    blink_frames = [
        _landmarks(0.30, 0.50),
        None,
        None,
        None,
        _landmarks(0.05, 0.50),
        None,
        _landmarks(0.30, 0.50),
        None,
    ]
    turn_frames = [
        _landmarks(0.30, nose_x)
        for nose_x in (0.50, 0.50, 0.52, 0.56, 0.62, 0.62, 0.56, 0.50)
    ]
    monkeypatch.setitem(
        __import__("sys").modules,
        "mediapipe",
        _fake_mediapipe([*blink_frames, *turn_frames]),
    )
    monkeypatch.setattr(face, "_read_image", lambda _data: np.zeros((160, 160, 3), dtype=np.uint8))
    diagnostics: dict[str, int | float | bool | str | None] = {}

    with pytest.raises(FaceVerificationError, match="Face detection was unstable") as error:
        face.verify_liveness_challenge(
            _frames(16),
            ["blink", "turn_head"],
            diagnostics=diagnostics,
        )

    assert error.value.code == "NO_FACE_DETECTED"
    assert error.value.diagnostics["frames_with_face"] == 11
    assert diagnostics["face_detection_status"] == "unstable"


def test_blink_thresholds_adapt_to_open_eye_baseline(monkeypatch) -> None:
    blink_frames = [
        *[_landmarks(0.20, 0.50) for _ in range(3)],
        _landmarks(0.13, 0.50),
        *[_landmarks(0.20, 0.50) for _ in range(4)],
    ]
    turn_frames = [
        _landmarks(0.20, nose_x)
        for nose_x in (0.50, 0.50, 0.52, 0.56, 0.62, 0.62, 0.56, 0.50)
    ]
    monkeypatch.setitem(
        __import__("sys").modules,
        "mediapipe",
        _fake_mediapipe([*blink_frames, *turn_frames]),
    )
    monkeypatch.setattr(face, "_read_image", lambda _data: np.zeros((160, 160, 3), dtype=np.uint8))
    monkeypatch.setattr(face, "_real_single_face", lambda _image: None)
    diagnostics: dict[str, int | float | bool | str | None] = {}

    face.verify_liveness_challenge(
        _frames(16),
        ["blink", "turn_head"],
        diagnostics=diagnostics,
    )

    assert diagnostics["blink_detected"] is True
    assert diagnostics["ear_baseline"] == pytest.approx(0.4)
    assert diagnostics["ear_minimum"] == pytest.approx(0.26, abs=1e-5)


def test_liveness_rejects_challenge_without_a_front_facing_blink_frame(monkeypatch) -> None:
    blink_frames = [
        *[_landmarks(0.30, 0.8) for _ in range(4)],
        _landmarks(0.05, 0.8),
        *[_landmarks(0.30, 0.8) for _ in range(3)],
    ]
    turn_frames = [
        _landmarks(0.30, nose_x)
        for nose_x in (0.50, 0.50, 0.52, 0.56, 0.62, 0.62, 0.56, 0.50)
    ]
    sequence = [*blink_frames, *turn_frames]
    monkeypatch.setitem(__import__("sys").modules, "mediapipe", _fake_mediapipe(sequence))
    monkeypatch.setattr(face, "_read_image", lambda _data: np.zeros((160, 160, 3), dtype=np.uint8))
    monkeypatch.setattr(face, "_real_single_face", lambda _image: None)

    with pytest.raises(FaceVerificationError, match="No clear, front-facing frame") as error:
        face.verify_liveness_challenge(_frames(16), ["blink", "turn_head"])
    assert error.value.status == "inconclusive"
    assert error.value.code == "LIVENESS_FACE_FRAME_UNAVAILABLE"


def test_liveness_defers_identity_detection_and_anti_spoof_until_matching(monkeypatch) -> None:
    sequence = [
        *[_landmarks(0.30, 0.50) for _ in range(4)],
        _landmarks(0.05, 0.50),
        *[_landmarks(0.30, 0.50) for _ in range(3)],
        *[
            _landmarks(0.30, nose_x)
            for nose_x in (0.50, 0.50, 0.52, 0.56, 0.62, 0.62, 0.56, 0.50)
        ],
    ]
    monkeypatch.setitem(__import__("sys").modules, "mediapipe", _fake_mediapipe(sequence))
    monkeypatch.setattr(face, "_read_image", lambda _data: np.zeros((160, 160, 3), dtype=np.uint8))

    diagnostics: dict[str, int | float | bool | str | None] = {}
    face.verify_liveness_challenge(
        _frames(16),
        ["blink", "turn_head"],
        diagnostics=diagnostics,
    )
    assert diagnostics["face_landmark_model_status"] == "ready"
    assert diagnostics["retinaface_model_status"] == "pending_identity_check"
    assert diagnostics["anti_spoof_model_status"] == "pending_identity_check"


def test_liveness_requires_enough_frames_for_every_action() -> None:
    with pytest.raises(FaceVerificationError, match="8 camera frames for each") as incomplete:
        face.verify_liveness_challenge([b"frame"] * 10, ["blink", "turn_head"])
    assert incomplete.value.code == "LIVENESS_CAPTURE_INCOMPLETE"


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
    assert failed.value.code == "BLINK_CHALLENGE_FAILED"

    class MultipleFaces:
        def __init__(self, **_kwargs):
            pass

        def process(self, _image):
            second_face = [
                SimpleNamespace(x=point.x * 0.5, y=point.y)
                for point in sequence[0]
            ]
            return SimpleNamespace(
                multi_face_landmarks=[
                    SimpleNamespace(landmark=sequence[0]),
                    SimpleNamespace(landmark=second_face),
                ]
            )

        def close(self):
            return None

    monkeypatch.setitem(
        __import__("sys").modules,
        "mediapipe",
        SimpleNamespace(solutions=SimpleNamespace(face_mesh=SimpleNamespace(FaceMesh=MultipleFaces))),
    )
    with pytest.raises(FaceVerificationError, match="More than one face") as inconclusive:
        face.verify_liveness_challenge(_frames(16), ["blink", "turn_head"])
    assert inconclusive.value.status == "inconclusive"
    assert inconclusive.value.code == "MULTIPLE_FACES_DETECTED"


def test_liveness_rejects_replayed_identical_frames() -> None:
    with pytest.raises(FaceVerificationError, match="Repeated camera frames") as replay:
        face.verify_liveness_challenge([b"same-frame"] * 16, ["blink", "turn_head"])
    assert replay.value.status == "failed"
    assert replay.value.code == "LIVENESS_REPLAYED_FRAMES"
