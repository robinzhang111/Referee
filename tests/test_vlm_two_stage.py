"""Coarse-to-fine VLM tests using real JPEG extraction and offline HTTP."""

import base64
import json
import re
import subprocess

import pytest

from app.detectors import (MediaContext, VlmPossessionStartDetector, VlmReportingEndDetector,
                           detect_boundaries_with_vlm)


@pytest.fixture(scope="module")
def media(tmp_path_factory):
    path = tmp_path_factory.mktemp("vlm-two-stage") / "边界 fixture.mp4"
    process = subprocess.run([
        "ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
        "testsrc2=s=160x90:r=24:d=20", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
    ], capture_output=True, timeout=30)
    assert process.returncode == 0, process.stderr.decode(errors="replace")
    return MediaContext(path, 20)


@pytest.fixture(autouse=True)
def credentials(monkeypatch):
    monkeypatch.setenv("VLM_API_KEY", "unit-secret-do-not-store")
    monkeypatch.setenv("VLM_BASE_URL", "http://127.0.0.1:11434/v1")
    monkeypatch.setenv("VLM_MODEL", "vision-fixture")


class Transport:
    def __init__(self, *answers):
        self.answers = iter(answers)
        self.calls = []

    def __call__(self, request, timeout):
        assert request.get_header("Authorization") == "Bearer unit-secret-do-not-store"
        payload = json.loads(request.data)
        content = payload["messages"][0]["content"]
        times = []
        for seconds, image in zip(content[1::2], content[2::2], strict=True):
            times.append(float(re.fullmatch(r"Source time ([0-9.]+)s", seconds["text"])[1]))
            jpeg = base64.b64decode(image["image_url"]["url"].split(",", 1)[1])
            assert jpeg.startswith(b"\xff\xd8") and jpeg.endswith(b"\xff\xd9")
        self.calls.append((content[0]["text"], times))
        answer = next(self.answers)
        if isinstance(answer, Exception):
            raise answer
        return {"choices": [{"message": {"content": json.dumps(answer) if not isinstance(answer, str) else answer}}]}


def test_joint_default_two_stage_dispatches_dense_windows_under_cap(media):
    coarse = {"possession_start_sec": 3.13, "reporting_end_sec": 16.13, "confidence": .61}
    transport = Transport(coarse, {"possession_start_sec": 3.4, "possession_reason": "抢断", "confidence": .91},
                          {"reporting_end_sec": 16.4, "reporting_end_reason": "离台", "confidence": .84})
    progress = []
    start, end = detect_boundaries_with_vlm(media, 10, {"two_stage": True, "sample_fps": 2.},
                                            lambda p, _: progress.append(p), http_send=transport)
    assert progress[0] == 0 and progress[-1] == 1 and progress == sorted(progress)
    assert len(transport.calls) == 3
    prompt, coarse_pts = transport.calls[0]
    assert "Coarse pass" in prompt and coarse_pts == list(range(20))
    for i, (suggestion, seconds, reason_key, reason) in enumerate((
            (start, 3.4, "possession_reason", "抢断"), (end, 16.4, "reporting_end_reason", "离台")), 1):
        fine_prompt, pts = transport.calls[i]
        audit = suggestion.evidence
        assert "0.1 seconds" in fine_prompt and audit["stage_used"] == "fine"
        assert audit["fine_sec"] == seconds and audit[reason_key] == reason
        assert audit["fine_frame_times_sec"] == pytest.approx(pts)
        assert 12 <= len(pts) <= 16
        assert all(abs(t - audit["coarse_sec"]) <= 2.5 for t in pts)
        assert all(t * 24 == pytest.approx(round(t * 24), abs=2e-8) for t in pts)
        assert all(b - a == pytest.approx(1 / 3) for a, b in zip(pts, pts[1:]))
        assert audit["api_calls"] == 3
        assert audit["total_frames_sent"] == sum(len(sent) for _, sent in transport.calls)
    assert (start.suggested_start_sec, end.suggested_end_sec) == (3.4, 16.4)


def test_joint_compacts_when_both_windows_fit(media):
    transport = Transport({"possession_start_sec": 9.7, "reporting_end_sec": 10.3},
                          {"possession_start_sec": 9.6, "reporting_end_sec": 10.4})
    start, end = detect_boundaries_with_vlm(media, 10, {"two_stage": True, "fine_window_radius_sec": 1.},
                                            http_send=transport)
    assert len(transport.calls) == 2 and len(transport.calls[1][1]) <= 16
    assert all(8.7 <= t < 11.3 for t in transport.calls[1][1])
    assert (start.suggested_start_sec, end.suggested_end_sec) == (9.6, 10.4)


def test_null_or_out_of_coarse_window_skips_refinement(media):
    transport = Transport({"possession_start_sec": 2., "reporting_end_sec": None})
    start, end = detect_boundaries_with_vlm(media, 10, {"two_stage": True, "max_lookback_sec": 3.},
                                            http_send=transport)
    assert start.suggested_start_sec is None and end.suggested_end_sec is None
    assert start.evidence["api_calls"] == end.evidence["api_calls"] == 1
    assert not start.evidence["fine_frame_times_sec"] and not end.evidence["fine_frame_times_sec"]


@pytest.mark.parametrize("fine", [
    {"reporting_end_sec": 14., "confidence": .99},
    {"reporting_end_sec": None}, "invalid JSON", RuntimeError("unit-secret-do-not-store"),
])
def test_fine_failure_retains_coarse_boundary_and_evidence(media, fine):
    transport = Transport({"possession_start_sec": None, "reporting_end_sec": 11.,
                           "reporting_end_reason": "粗定位，unit-secret-do-not-store", "confidence": .62}, fine)
    start, end = detect_boundaries_with_vlm(media, 10, {"two_stage": True}, http_send=transport)
    assert len(transport.calls) == 2
    assert start.suggested_start_sec is None and start.evidence["fine_frame_times_sec"] == []
    assert end.suggested_end_sec == 11 and end.confidence == .62
    assert end.evidence["stage_used"] == "coarse_fallback" and end.evidence["coarse_sec"] == 11
    assert end.evidence["fine_sec"] == (fine.get("reporting_end_sec") if isinstance(fine, dict) else None)
    assert end.evidence["reporting_end_reason"] == "粗定位，[redacted]"
    assert all(10 <= t <= 13.5 for t in transport.calls[1][1])
    assert end.evidence["api_calls"] == 2
    assert "unit-secret-do-not-store" not in json.dumps(end.evidence)


@pytest.mark.parametrize(("cls", "key", "seconds", "direction", "attribute"), [
    (VlmPossessionStartDetector, "possession_start_sec", 4, -1, "suggested_start_sec"),
    (VlmReportingEndDetector, "reporting_end_sec", 16, 1, "suggested_end_sec"),
])
def test_directional_plugin_small_frame_cap(media, cls, key, seconds, direction, attribute):
    transport = Transport({key: seconds}, {key: seconds + .1})
    result = cls(http_send=transport).detect(media, 10, {
        "two_stage": True, "coarse_fps": 2., "fine_fps": 4., "max_fine_frames": 4,
    })
    assert getattr(result, attribute) == seconds + .1
    coarse, fine = [pts for _, pts in transport.calls]
    assert all(direction * (t - 10) >= 0 for t in coarse + fine)
    assert len(coarse) == 20 and len(fine) == 4
    assert fine == pytest.approx([seconds - .5, seconds - .25, seconds, seconds + .25])
    assert result.evidence["total_frames_sent"] == 24


def test_single_stage_explicit_false_matches_legacy_request(media):
    response = {"possession_start_sec": 4., "reporting_end_sec": 16., "confidence": .9}
    legacy, explicit = Transport(response), Transport(response)
    params = {"sample_fps": 2.}
    result = detect_boundaries_with_vlm(media, 10, params, http_send=legacy)
    other = detect_boundaries_with_vlm(media, 10, params | {"two_stage": False}, http_send=explicit)
    assert result == other
    assert legacy.calls == explicit.calls and len(legacy.calls) == 1
    assert len(legacy.calls[0][1]) == 40
    assert set(result[0].evidence) == {"frame_times_sec", "model_name", "possession_reason"}
