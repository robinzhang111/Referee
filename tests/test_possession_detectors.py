"""Offline visual and ball/player contracts, with real FFmpeg MP4 and tiny ONNX."""

from dataclasses import asdict
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from app.detectors import (DetectorInfo, MediaContext, OnnxPossessionStartDetector,
                           VideoMotionStartDetector, WhistleCandidate, WhistleDetector,
                           default_registry, infer_possession_start_from_tracks,
                           run_detection_pipeline)
from app.detectors import possession_onnx

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def video(tmp_path):
    def make(scenario):
        path = tmp_path / f"真实 合成_{scenario}.mp4"
        yy, xx = np.indices((90, 160))
        frames = []
        for index in range(8 * 20):
            time_sec = index / 20
            phase = max(0, index - 60) if scenario == "resume" else index
            pattern = (((xx - 2 * phase) // 10 + yy // 10) % 2).astype(np.uint8)
            moving = 80 + 50 * pattern
            if scenario == "cut":
                frame = np.full((90, 160), 5) if time_sec < 4 else moving + 90
            else:
                frame = moving
            frames.append(frame.astype(np.uint8).tobytes())
        process = subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
             "-f", "rawvideo", "-pix_fmt", "gray", "-s", "160x90", "-r", "20",
             "-i", "pipe:0", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
            input=b"".join(frames), capture_output=True, timeout=30,
        )
        assert process.returncode == 0, process.stderr.decode(errors="replace")
        return MediaContext(path, 8, fps=20, has_audio=False)
    return make


class FixedWhistle(WhistleDetector):
    info = DetectorInfo("test_whistle", "1", "whistle", "Fixed test whistle")

    def detect(self, ctx, params=None, on_progress=None):
        return [WhistleCandidate(8.0, 0.2, 0.9)]


@pytest.mark.parametrize("scenario,expected,rule", [
    ("cut", 4, "scene_cut"), ("resume", 3, "calm_to_motion"),
])
def test_real_video_boundaries(video, scenario, expected, rule):
    ctx = video(scenario)
    progress = []
    result = VideoMotionStartDetector().detect(ctx, 8, on_progress=lambda p, m: progress.append(p))
    assert abs(result.suggested_start_sec - expected) < 1
    assert result.start_source == "ai_possession" and 0.5 < result.confidence <= 0.95
    assert result.evidence["selected_rule"] == rule
    assert result.evidence["frame_count"] == 32
    assert result.evidence["lookback_start_sec"] == 0
    assert progress[0] == 0 and progress[-1] == 1 and progress == sorted(progress)
    if rule == "scene_cut":
        assert result.evidence["scene_cuts"] == pytest.approx([4], abs=.3)
    else:
        assert result.evidence["calm_segments"]
    json.dumps(asdict(result))


def test_real_continuous_motion_falls_back(video):
    ctx = video("continuous")
    detector = VideoMotionStartDetector()
    result = detector.detect(ctx, 8)
    assert result.suggested_start_sec is None and result.confidence is None
    assert result.evidence["reason"] == "no_clear_visual_boundary"
    assert result.evidence["scene_cuts"] == []
    event, = run_detection_pipeline(ctx, FixedWhistle(), detector, pre_roll_sec=2)
    assert event.start_source == "fallback" and event.suggested_start_sec == 6
    assert event.evidence["raw_possession_evidence"]["reason"] == "no_clear_visual_boundary"


def test_video_window_and_min_lead(video):
    ctx = video("cut")
    result = VideoMotionStartDetector().detect(ctx, 8, {"max_lookback_sec": 3})
    assert result.suggested_start_sec is None
    assert result.evidence["lookback_start_sec"] == 5
    assert result.evidence["frame_count"] == 12
    assert VideoMotionStartDetector().detect(ctx, 8, {"min_lead_sec": 5}).suggested_start_sec is None
    assert VideoMotionStartDetector().detect(ctx, 0).suggested_start_sec is None


PLAYER = [10, 10, 30, 60]
OTHER = [80, 10, 100, 60]
BALL = [18, 25, 22, 29]


def tracks(start=2, end=8, step=.125):
    return [(float(t), [BALL], [PLAYER, OTHER]) for t in np.arange(start, end, step)]


def test_control_start_geometry_and_reordered_player_indices():
    frames = tracks()
    frames = [(time, balls, players if index % 2 else players[::-1])
              for index, (time, balls, players) in enumerate(frames)]
    result = infer_possession_start_from_tracks(frames, 8)
    assert result.suggested_start_sec == 2 and result.start_source == "ai_possession"
    assert result.evidence["selected_rule"] == "sustained_control"
    assert len(result.evidence["control_segments"]) == 1
    assert {s["player_idx"] for s in result.evidence["states"]} == {0, 1}
    json.dumps(asdict(result))


def test_short_missing_ball_bridge_and_long_gap_reset():
    frames = tracks()
    time, _, players = frames[20]
    frames[20] = (time, [], players)
    assert infer_possession_start_from_tracks(frames, 8).suggested_start_sec == 2
    for index in range(20, 25):
        time, _, players = frames[index]
        frames[index] = (time, [], players)
    result = infer_possession_start_from_tracks(frames, 8)
    assert result.suggested_start_sec == frames[25][0]
    assert len(result.evidence["control_segments"]) == 2


@pytest.mark.parametrize("kind", ["contested", "missing", "free", "multiple_balls", "distant_player"])
def test_uncertain_tracks_are_unknown(kind):
    frames = tracks()
    if kind == "contested":
        frames = [(t, b, [PLAYER, [11, 10, 31, 60]]) for t, b, p in frames]
    elif kind == "missing":
        frames = [(t, [], p) for t, b, p in frames]
    elif kind == "free":
        frames = [(t, [[50, 80, 54, 84]], p) for t, b, p in frames]
    elif kind == "multiple_balls":
        frames = [(t, [BALL, BALL], p) for t, b, p in frames]
    else:
        frames = [(t, b, p if i < 20 else [OTHER]) for i, (t, b, p) in enumerate(frames)]
    result = infer_possession_start_from_tracks(frames, 8)
    assert result.suggested_start_sec is None and result.confidence is None
    assert result.evidence["reason"] == "insufficient_control_evidence"


def test_control_duration_lead_time_ratio_and_stale_evidence():
    assert infer_possession_start_from_tracks([], 8).suggested_start_sec is None
    assert infer_possession_start_from_tracks(tracks(7.8), 8).suggested_start_sec is None
    assert infer_possession_start_from_tracks(tracks(2, 4), 8).suggested_start_sec is None
    assert infer_possession_start_from_tracks(tracks(2, 2.25, .09), 2.25).suggested_start_sec is None
    assert infer_possession_start_from_tracks(tracks(7, 8), 8).suggested_start_sec == 7
    assert infer_possession_start_from_tracks(tracks(7, 8), 8,
                                            {"min_lead_sec": 1.5}).suggested_start_sec is None
    frames = [(float(t), [], [PLAYER]) for t in np.arange(0, 6, .125)] + tracks(6)
    assert infer_possession_start_from_tracks(frames, 8).suggested_start_sec is None
    # A final unresolved contest must not resurrect the previous clean control.
    frames = tracks()
    frames[-1] = (7.875, [BALL], [PLAYER, PLAYER])
    assert infer_possession_start_from_tracks(frames, 8).suggested_start_sec is None


def test_geometric_player_change_starts_new_chain():
    frames = tracks()
    frames[24:] = [(t, [[88, 25, 92, 29]], p) for t, b, p in frames[24:]]
    assert infer_possession_start_from_tracks(frames, 8).suggested_start_sec == 5


def tiny_detection_onnx(path):
    """Locally encode a Constant [1,2,6] graph, without an ONNX exporter dependency."""
    def varint(value):
        result = bytearray()
        while value > 127:
            result.append((value & 127) | 128)
            value >>= 7
        return bytes(result + bytes([value]))

    def number(field, value):
        return varint(field << 3) + varint(value)

    def message(field, value):
        value = value.encode() if isinstance(value, str) else value
        return varint((field << 3) | 2) + varint(len(value)) + value

    def value_info(name, dims):
        shape = b"".join(message(1, number(1, d)) for d in dims)
        return message(1, name) + message(2, message(1, number(1, 1) + message(2, shape)))

    tensor = (number(1, 1) + number(1, 2) + number(1, 6) + number(2, 1)
              + message(9, struct.pack("<12f", 18, 25, 22, 29, .9, 1, 10, 10, 30, 60, .9, 0)))
    attribute = message(1, "value") + message(5, tensor) + number(20, 4)
    node = message(2, "boxes") + message(4, "Constant") + message(5, attribute)
    graph = (message(1, node) + message(2, "tiny_detection")
             + message(11, value_info("image", [1, 3, 90, 160]))
             + message(12, value_info("boxes", [1, 2, 6])))
    path.write_bytes(number(1, 8) + message(7, graph) + message(8, number(2, 13)))


def weights(tmp_path, **metadata):
    path = tmp_path / "possession_det.onnx"
    tiny_detection_onnx(path)
    path.with_suffix(".meta.json").write_text(json.dumps(
        {"input_width": 160, "input_height": 90, "ball_class_ids": [1],
         "player_class_ids": [0], "output_format": "xyxy_conf_cls"} | metadata), encoding="utf-8")
    return path


def test_real_ort_and_ffmpeg(video, tmp_path):
    path = weights(tmp_path)
    progress = []
    detector = OnnxPossessionStartDetector()
    result = detector.detect(video("continuous"), 8, {"model_path": str(path)},
                             lambda p, m: progress.append(p))
    assert result.suggested_start_sec == 0 and result.start_source == "ai_possession"
    assert result.evidence["frame_count"] == 64
    assert result.evidence["model_name"] == "onnx_possession_start"
    assert len(result.evidence["model_sha256"]) == 64
    assert str(tmp_path) not in json.dumps(result.evidence)
    assert progress[0] == 0 and progress[-1] == 1 and progress == sorted(progress)
    unknown = detector.detect(video("cut"), 8, {"model_path": str(path), "confidence_threshold": 1})
    assert unknown.suggested_start_sec is None


def test_missing_weights_runtime_and_model_resolution(tmp_path, monkeypatch, client):
    detector = OnnxPossessionStartDetector()
    assert detector.model_path() == ROOT / "models/possession_det.onnx"
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path))
    assert detector.model_path() == tmp_path / "possession_det.onnx"
    assert detector.model_path({"model_path": str(tmp_path / "other.onnx")}) == tmp_path / "other.onnx"
    ctx = MediaContext(tmp_path / "input.mp4", 8)
    with pytest.raises(RuntimeError, match="weights missing.*model_path"):
        detector.detect(ctx, 8)
    weights(tmp_path)
    from app.detectors import whistle_onnx
    real_import = whistle_onnx.importlib.import_module

    def no_runtime(name):
        if name == "onnxruntime":
            raise ImportError(name)
        return real_import(name)

    monkeypatch.setattr(whistle_onnx, "importlib", SimpleNamespace(import_module=no_runtime))
    with pytest.raises(RuntimeError, match="pip install"):
        detector.detect(ctx, 8)
    response = client.get("/api/detectors")
    assert response.status_code == 200
    assert {d["name"] for d in response.json()["possession"]} == {
        "fallback_window", "onnx_possession_start", "video_motion_start"}
    assert default_registry.get("video_motion_start", "possession").info.version == "1.0.0"


def test_fresh_registry_import_without_numpy_or_runtime(tmp_path):
    code = '''
import sys
class Block:
    def find_spec(self, fullname, *args):
        if fullname.split('.')[0] in ('numpy', 'onnxruntime'):
            raise ImportError(fullname)
sys.meta_path.insert(0, Block())
from app.detectors import default_registry
assert default_registry.get('video_motion_start')
assert default_registry.get('onnx_possession_start')
from app.main import create_app
from fastapi.testclient import TestClient
with TestClient(create_app()) as client:
    assert client.get('/api/detectors').status_code == 200
assert 'numpy' not in sys.modules and 'onnxruntime' not in sys.modules
'''
    process = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT / "backend",
        env=os.environ | {"DATA_DIR": str(tmp_path / "data"), "DB_PATH": str(tmp_path / "app.sqlite3")},
        capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert process.returncode == 0, process.stderr


@pytest.mark.parametrize("metadata", [
    {"output_format": "raw_yolo"}, {"input_width": 0}, {"ball_class_ids": [0]},
    {"player_class_ids": []}, {"input_height": True}, {"ball_class_ids": [-1]},
])
def test_invalid_metadata(tmp_path, metadata):
    path = weights(tmp_path, **metadata)
    with pytest.raises(RuntimeError, match="Invalid ONNX possession metadata"):
        OnnxPossessionStartDetector().detect(MediaContext(tmp_path / "media", 8), 8,
                                             {"model_path": str(path)})


@pytest.mark.parametrize("bad_output", [
    np.ones((2, 7)), np.full((1, 6), np.nan), np.array([[0, 0, 1, 1, 2, 0]]),
    np.array([[0, 0, 1, 1, .9, .5]]), np.array([[2, 0, 1, 1, .9, 1]]),
])
def test_invalid_onnx_outputs(video, tmp_path, monkeypatch, bad_output):
    path = weights(tmp_path)
    session = SimpleNamespace(
        get_inputs=lambda: [SimpleNamespace(name="image", shape=[1, 3, 90, 160], type="tensor(float)")],
        get_outputs=lambda: [SimpleNamespace(name="boxes")], run=lambda *args: [bad_output])
    monkeypatch.setattr(possession_onnx, "create_session", lambda *args: session)
    with pytest.raises(RuntimeError):
        OnnxPossessionStartDetector().detect(video("cut"), 8, {"model_path": str(path)})


@pytest.mark.parametrize("params", [
    {"frame_width": 0}, {"sample_fps": 0}, {"max_lookback_sec": -1},
    {"resume_motion_threshold": .01}, {"calm_min_sec": 0}, {"min_lead_sec": float("nan")},
])
def test_video_invalid_params(tmp_path, params):
    with pytest.raises(ValueError):
        VideoMotionStartDetector().detect(MediaContext(tmp_path / "input", 8), 8, params)


@pytest.mark.parametrize("params", [
    {"min_control_frames": 2}, {"max_missing_sec": -.1}, {"association_distance": 0},
    {"max_uncertain_ratio": 2}, {"min_control_sec": 0},
])
def test_tracks_invalid_params(params):
    with pytest.raises(ValueError):
        infer_possession_start_from_tracks([], 8, params)


def test_invalid_tracks_and_decode_errors(tmp_path):
    for frames in ([(2, [BALL], [[1, 1, 0, 0]])], tracks()[:2][::-1]):
        with pytest.raises(ValueError):
            infer_possession_start_from_tracks(frames, 8)
    ctx = MediaContext(tmp_path / "missing.mp4", 8)
    with pytest.raises(RuntimeError, match="ffmpeg video decode failed"):
        VideoMotionStartDetector().detect(ctx, 8)
    with pytest.raises(RuntimeError, match="Could not start ffmpeg"):
        VideoMotionStartDetector(ffmpeg_path=str(tmp_path / "missing_ffmpeg")).detect(ctx, 8)
