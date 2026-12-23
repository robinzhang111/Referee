"""Offline WO-019 coverage with real bounded PCM, H.264 and JPEG extraction."""

import base64
from dataclasses import asdict
import json
import subprocess
from types import SimpleNamespace
import wave

import numpy as np
import pytest

from app.detectors import (CedTinyWhistleDetector, DetectorInfo, FallbackReportingEndDetector,
                           MediaContext, NarrowbandWhistleDetector, OnnxReportingEndDetector,
                           VideoReportingEndDetector, VlmPossessionStartDetector, VlmReportingEndDetector,
                           WhistleCandidate, WhistleDetector, default_registry,
                           detect_boundaries_with_vlm, run_detection_pipeline)
from app.detectors import reporting_end, vlm_boundary, whistle_onnx


@pytest.fixture
def audio(tmp_path):
    path = tmp_path / "twenty.wav"
    samples = np.zeros(20 * 16000, dtype="<i2")
    for start in (3, 15):
        samples[start * 16000:start * 16000 + 6400] = (
            15000 * np.sin(2 * np.pi * 3200 * np.arange(6400) / 16000)).astype("<i2")
    with wave.open(str(path), "wb") as output:
        output.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        output.writeframes(samples.tobytes())
    return MediaContext(path, 20)


def test_baseline_seek_merge_and_pipeline_absolute(audio, monkeypatch):
    real = subprocess.Popen
    commands = []

    def popen(command, *args, **kwargs):
        commands.append(command)
        return real(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", popen)
    progress = []
    detector = NarrowbandWhistleDetector()
    event, = run_detection_pipeline(audio, detector, search_windows=[(15.5, 17), (13, 16)],
                                    on_progress=lambda fraction, _: progress.append(fraction))
    assert event.whistle_time_sec == pytest.approx(15, abs=.25)
    assert len(commands) == 1
    assert float(commands[0][commands[0].index("-ss") + 1]) == 13
    assert float(commands[0][commands[0].index("-to") + 1]) == 17
    assert progress == sorted(progress) and progress[-1] == 1
    hits = detector.detect(audio, {"search_windows": [(-1, 5), (13, 25)]})
    assert [hit.whistle_time_sec for hit in hits] == pytest.approx([3, 15], abs=.25)
    assert detector.detect(audio, {"search_windows": [(30, 40)]}) == []
    with pytest.raises(ValueError, match="window end_sec"):
        detector.detect(audio, {"search_windows": [(4, 4)]})


def test_onnx_seek_restores_all_evidence_times(audio, tmp_path, monkeypatch):
    path = tmp_path / "whistle.onnx"
    path.write_bytes(b"stub session")
    path.with_suffix(".meta.json").write_text(json.dumps({"input_kind": "waveform",
        "output_activation": "prob", "target_class_indices": [0]}))
    sessions = []
    session = SimpleNamespace(
        get_inputs=lambda: [SimpleNamespace(name="audio", type="tensor(float)", shape=[1, 8000])],
        get_outputs=lambda: [SimpleNamespace(name="score")],
        run=lambda names, feed: [np.array([[.9 if np.max(np.abs(feed["audio"])) > .2 else 0]])],
    )
    monkeypatch.setattr(whistle_onnx, "create_session", lambda *a: sessions.append(session) or session)
    detector = CedTinyWhistleDetector()
    params = {"model_path": str(path), "search_windows": [(13, 17), (18, 20)],
              "window_sec": .5, "hop_sec": .1}
    hit, = detector.detect(audio, params)
    assert hit.whistle_time_sec == pytest.approx(15, abs=.25)
    assert hit.evidence["segment_start_sec"] == hit.whistle_time_sec
    assert hit.evidence["segment_end_sec"] <= 17
    assert len(sessions) == 1


@pytest.fixture
def video(tmp_path):
    def make(scene, duration=16):
        yy, xx = np.indices((90, 160))
        texture = (xx // 10 + yy // 10) % 2
        table = (xx >= 40) & (xx < 120) & (yy >= 59)
        frames = []
        for i in range(duration * 12):
            time = i / 12
            frame = np.full((90, 160), 60, dtype=np.uint8)
            if scene == "table" and 4.5 <= time < 9.5:
                frame[table] = (70 + 135 * (texture ^ (i // 4 % 2)))[table]
            if scene == "resume" and time >= 9:
                frame = (70 + 130 * (texture ^ (i // 4 % 2))).astype(np.uint8)
            if scene == "cut" and time >= 8:
                frame[:] = 205
            frames.append(frame.tobytes())
        path = tmp_path / f"{scene}.mp4"
        result = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "gray", "-s", "160x90", "-r", "12",
            "-i", "pipe:0", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
            input=b"".join(frames), capture_output=True, timeout=35)
        assert result.returncode == 0, result.stderr.decode(errors="replace")
        return MediaContext(path, duration, has_audio=False)
    return make


class FixedWhistle(WhistleDetector):
    info = DetectorInfo("test_whistle", "1", "whistle", "Fixed whistle")

    def detect(self, ctx, params=None, on_progress=None):
        return [WhistleCandidate(4., .2, .9)]


@pytest.mark.parametrize(("scene", "when", "rule"), [
    ("table", 9.5, "table_activity_ended"), ("resume", 9, "play_resumed"), ("cut", 8, "scene_cut"),
])
def test_real_video_reporting_end(video, scene, when, rule):
    ctx = video(scene)
    event, = run_detection_pipeline(ctx, FixedWhistle(), reporting_end_detector=VideoReportingEndDetector())
    assert event.end_source == "ai_reporting"
    assert "end_source" not in asdict(event)  # Legacy ORM consumes this projection.
    assert event.suggested_end_sec == pytest.approx(when, abs=.55)
    assert event.end_offset_sec == pytest.approx(event.suggested_end_sec - 4)
    assert event.evidence["reporting_end_evidence"]["selected_rule"] == rule


def test_unknown_reporting_falls_back_and_registry_remains_compatible(video):
    detector = VideoReportingEndDetector()
    ctx = video("still", 32)
    unknown = detector.detect(ctx, 4)
    assert unknown.suggested_end_sec is None and unknown.evidence["lookahead_end_sec"] == 29
    event, = run_detection_pipeline(ctx, FixedWhistle(), reporting_end_detector=detector, post_roll_sec=7)
    assert (event.suggested_end_sec, event.end_source) == (11, "fallback")
    assert event.evidence["reporting_end_fallback_reason"] == "unknown"
    fallback = FallbackReportingEndDetector().detect(ctx, 30)
    assert (fallback.suggested_end_sec, fallback.end_source) == (32, "fallback")
    assert [d.name for d in default_registry.list("possession")] == [
        "fallback_window", "onnx_possession_start", "video_motion_start"]
    assert [d.name for d in default_registry.list("reporting_end")] == [
        "fallback_end_window", "onnx_reporting_end", "video_reporting_end", "vlm_reporting_end"]
    assert isinstance(default_registry.get("vlm_possession_start", "possession"), VlmPossessionStartDetector)
    assert default_registry.list("possession", include_on_demand=True)[-1].name == "vlm_possession_start"


@pytest.mark.parametrize("postprocessed", [False, True])
def test_pose_tracks_raised_wrist_then_away(tmp_path, monkeypatch, postprocessed):
    detector = OnnxReportingEndDetector()
    ctx = MediaContext(tmp_path / "unused.mp4", 12)
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path))
    with pytest.raises(RuntimeError, match="pose weights missing"):
        detector.detect(ctx, 4)
    weights = tmp_path / "referee_pose.onnx"
    weights.write_bytes(b"pose fixture")
    weights.with_suffix(".meta.json").write_text('{"input_width":32,"input_height":32}')
    times = iter(range(12))

    def infer(*args):
        i = next(times)
        y = 26 if i < 4 else max(15, 26 - (i - 3) * 2)
        points = np.zeros((17, 3))
        points[[5, 6]] = [21, y - 5, .9]
        points[[9, 10]] = [21, y - (8 if i < 4 else 1), .9]
        box = [17, y - 7, 25, y + 7, .9, 0] if postprocessed else [21, y, 8, 14, .9]
        # Staff member is nearer the table center, but never raises an arm.
        staff = np.zeros((17, 3))
        staff[[5, 6]] = [16, 21, .9]
        staff[[9, 10]] = [16, 25, .9]
        staff_box = [12, 19, 20, 33, .9, 0] if postprocessed else [16, 26, 8, 14, .9]
        rows = np.array([[*box, *points.ravel()], [*staff_box, *staff.ravel()]])
        return [rows[None] if postprocessed else rows.T[None]]

    session = SimpleNamespace(
        get_inputs=lambda: [SimpleNamespace(name="image", type="tensor(float)", shape=[1, 3, 32, 32])],
        get_outputs=lambda: [SimpleNamespace(name="pose")], run=infer,
    )
    monkeypatch.setattr(reporting_end, "create_session", lambda *a: session)
    monkeypatch.setattr(reporting_end, "iter_video_frames",
                        lambda *a: ((4 + i / 3, np.zeros((32, 32, 3), np.uint8)) for i in range(12)))
    result = detector.detect(ctx, 4)
    assert result.end_source == "ai_reporting" and result.suggested_end_sec == 6
    assert result.evidence["selected_rule"] == "pose_reporting_ended"


def test_vlm_combined_vision_request_and_directional_plugins(video, monkeypatch):
    ctx = video("still", 7)
    monkeypatch.setenv("VLM_API_KEY", "test-secret-never-store")
    monkeypatch.setenv("VLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("VLM_MODEL", "vision-fixture")
    data = {"possession_start_sec": 2.25, "possession_reason": "蓝队抢断后推进",
            "reporting_end_sec": 5.75, "reporting_end_reason": "裁判转身离开记录台", "confidence": .82}
    requests = []

    def send(request, timeout):
        assert request.full_url == "http://127.0.0.1:11434/v1/chat/completions"
        assert request.get_header("Authorization") == "Bearer test-secret-never-store"
        assert timeout > 0
        body = json.loads(request.data)
        assert body["model"] == "vision-fixture"
        content = body["messages"][0]["content"]
        assert "Whistle at source video time 4.000000000s" in content[0]["text"]
        images = [base64.b64decode(part["image_url"]["url"].split(",")[1])
                  for part in content if part["type"] == "image_url"]
        assert images and all(image.startswith(b"\xff\xd8") and image.endswith(b"\xff\xd9") for image in images)
        requests.append(len(images))
        return {"choices": [{"message": {"content": json.dumps(data, ensure_ascii=False)}}]}

    params = {"max_lookback_sec": 2, "max_lookahead_sec": 2}
    start, end = detect_boundaries_with_vlm(ctx, 4, params, http_send=send)
    assert requests == [4]
    assert start.start_source == "ai_possession" and start.suggested_start_sec == 2.25
    assert end.end_source == "vlm_reporting" and end.suggested_end_sec == 5.75
    assert start.evidence["frame_times_sec"] == [2., 3., 4., 5.]
    assert start.evidence["possession_reason"] == "蓝队抢断后推进"
    assert end.evidence["reporting_end_reason"] == "裁判转身离开记录台"
    assert VlmPossessionStartDetector(http_send=send).detect(ctx, 4, params).suggested_start_sec == 2.25
    assert VlmReportingEndDetector(http_send=send).detect(ctx, 4, params).suggested_end_sec == 5.75
    assert requests == [4, 2, 2]
    data.update(possession_start_sec=True, reporting_end_sec=6.01,
                reporting_end_reason="证据不足 test-secret-never-store")
    start, end = detect_boundaries_with_vlm(ctx, 4, params, http_send=send)
    assert start.suggested_start_sec is None and end.suggested_end_sec is None
    assert end.evidence["reporting_end_reason"] == "证据不足 [redacted]"
    assert "test-secret-never-store" not in json.dumps(end.evidence)

    def failed_send(*args):
        raise RuntimeError("test-secret-never-store")

    with pytest.raises(RuntimeError, match="VLM request failed") as failure:
        detect_boundaries_with_vlm(ctx, 4, params, http_send=failed_send)
    assert "test-secret-never-store" not in str(failure.value)


def test_vlm_missing_key_exits_before_frames(tmp_path, monkeypatch):
    monkeypatch.delenv("VLM_API_KEY", raising=False)
    ctx = MediaContext(tmp_path / "missing.mp4", 8)
    with pytest.raises(RuntimeError, match="VLM_API_KEY is required"):
        detect_boundaries_with_vlm(ctx, 4, http_send=lambda *args: pytest.fail("Unexpected HTTP"))


def test_unknown_reporting_fallback_is_capped_by_plugin_lookahead(video):
    ctx = video("still", 45)
    event, = run_detection_pipeline(ctx, FixedWhistle(), post_roll_sec=40,
                                    reporting_end_detector=VideoReportingEndDetector())
    assert (event.suggested_end_sec, event.end_offset_sec, event.end_source) == (29., 25., "fallback")


def test_vlm_frame_labels_use_source_pts_at_non_frame_aligned_seek(tmp_path):
    path = tmp_path / "pts.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=64x36:r=4:d=4",
                    "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
                   capture_output=True, check=True, timeout=35)
    frames = vlm_boundary._jpeg_frames(path, 1.1, 3.6, 1., "ffmpeg")
    assert [time for time, _ in frames] == [1.25, 2.25, 3.25]
