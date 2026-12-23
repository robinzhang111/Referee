"""Offline WO-013 checks with real ONNX Runtime and synthetic H.264 video."""

import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

from app.detectors import (CedTinyWhistleDetector, MediaContext, OnnxPossessionStartDetector,
                           WasbBallDetector, render_possession_overlay)
from app.detectors import possession_onnx
from test_possession_team import constant_onnx
from test_whistle_onnx import tiny_identity_onnx, write_wave

ROOT = Path(__file__).resolve().parents[1]


def write_meta(path, values):
    meta = path.with_suffix(".meta.json")
    meta.write_text(json.dumps(values), encoding="utf-8")


@pytest.mark.parametrize("annotations", [False, True])
def test_wo012_default_visual_sidecars(tmp_path, monkeypatch, annotations):
    main, ball = tmp_path / "possession_det.onnx", tmp_path / "wasb_ball.onnx"
    rows = [[1, 1, 12, 29, .9, 1], [20, 0, 31, 30, .9, 1],
            [0, 0, 6, 29, .95, 2], [8, 10, 12, 14, .95, 3]]
    constant_onnx(main, [1, 3, 32, 32], np.array([rows]))
    heatmaps = np.zeros((1, 3, 8, 8))
    heatmaps[0, -1, 3, 1] = .9
    constant_onnx(ball, [1, 9, 16, 16], heatmaps)
    yolo = {"input_width": 32, "input_height": 32, "output_format": "xyxy_conf_cls",
            "ball_class_ids": [0], "player_class_ids": [1], "referee_class_ids": [2],
            "rim_class_ids": [3], "sha256": hashlib.sha256(main.read_bytes()).hexdigest()}
    wasb = {"input_width": 16, "input_height": 16, "num_frames": 3,
            "heatmap_threshold": .5, "sha256": hashlib.sha256(ball.read_bytes()).hexdigest()}
    if annotations:
        yolo.update(model_name="basketball", export_source="fixture", class_names=["ball", "player", "referee", "rim"])
        wasb.update(model_name="wasb", export_source="fixture", class_names={"0": "ball"})
    write_meta(main, yolo)
    write_meta(ball, wasb)
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path))
    frame = np.zeros((32, 32, 3), dtype=np.uint8)
    frame[:, :13] = [220, 20, 20]
    frame[:, 20:] = [20, 40, 220]
    monkeypatch.setattr(possession_onnx, "iter_video_frames",
                        lambda *args: ((i / 8, frame) for i in range(32)))
    detector = OnnxPossessionStartDetector()
    ctx = MediaContext(tmp_path / "video.mp4", 4)
    trace = []
    result = detector.detect(ctx, 4, on_frame=trace.append)
    assert result.suggested_start_sec == .25 and result.evidence["wasb_frames"] == 30
    assert result.evidence["model_sha256"] == yolo["sha256"]
    assert result.evidence["wasb_model_sha256"] == wasb["sha256"]
    assert trace[0]["referees"] == [[0., 0., 6., 29.]]
    assert {p["team"] for p in trace[0]["players"]} == {"team_a", "team_b"}
    if annotations:
        assert result.evidence["exported_model_name"] == "basketball"
        assert result.evidence["class_names"] == yolo["class_names"]
    write_meta(main, yolo | {"sha256": "0" * 64})
    with pytest.raises(RuntimeError, match=r"SHA-256 mismatch for possession_det.onnx"):
        detector.detect(ctx, 4)
    write_meta(main, yolo)
    write_meta(ball, wasb | {"sha256": "0" * 64})
    with pytest.raises(RuntimeError, match=r"SHA-256 mismatch for wasb_ball.onnx"):
        detector.detect(ctx, 4)
    write_meta(ball, wasb | {"num_frames": 2})
    with pytest.raises(RuntimeError, match="num_frames must be 3"):
        WasbBallDetector().load()


def test_whistle_signature_and_slot_provenance(tmp_path, caplog):
    path = tmp_path / "ced_tiny.onnx"
    tiny_identity_onnx(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    values = {"input_kind": "waveform", "output_activation": "prob",
              "target_class_indices": [0], "sha256": digest}
    write_meta(path, values)
    media = write_wave(tmp_path / "audio.wav", np)
    detector = CedTinyWhistleDetector()
    with caplog.at_level("INFO", logger="app.detectors.whistle_onnx"):
        result, = detector.detect(MediaContext(media, 3),
                                   {"model_path": str(path), "window_sec": 1, "intra_op_num_threads": 1})
    assert result.evidence["target_class_indices_source"] == "sidecar"
    assert "binary export slot 0" in result.evidence["target_class_indices_convention"]
    assert result.evidence["model_sha256"] == digest
    assert "target_class_indices=[0] source=sidecar" in caplog.text
    write_meta(path, values | {"sha256": "0" * 64})
    with pytest.raises(RuntimeError, match="SHA-256 mismatch for ced_tiny.onnx"):
        detector.detect(MediaContext(media, 3), {"model_path": str(path)})


@pytest.mark.parametrize("value", [None, "abc", "Z" * 64, []])
def test_visual_sidecar_rejects_malformed_sha(tmp_path, value):
    path = tmp_path / "possession_det.onnx"
    path.write_bytes(b"not parsed")
    write_meta(path, {"sha256": value})
    with pytest.raises(RuntimeError, match="sha256 must be empty or 64 lowercase hex"):
        OnnxPossessionStartDetector().detect(
            MediaContext(tmp_path / "video.mp4", 4), 4, {"model_path": str(path)})


def run(args):
    result = subprocess.run(args, capture_output=True, timeout=45)
    assert result.returncode == 0, result.stderr.decode(errors="replace")
    return result.stdout


def test_real_overlay_render_and_offline_cli(tmp_path):
    video = tmp_path / "调试 输入.mp4"
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", "color=c=0x303030:s=160x90:r=8:d=6", "-c:v", "libx264", str(video)])
    before = video.read_bytes()
    records = [{"time_sec": i / 8,
                "players": [{"xyxy": [20, 24, 54, 72], "track_id": 1, "team": "team_a"},
                            {"xyxy": [64, 24, 89, 72], "track_id": 2, "team": "team_b"}],
                "referees": [[108, 24, 135, 72]], "balls": [[92, 40, 100, 48]]}
               for i in range(48)]
    timeline = [{"start_sec": 0., "end_sec": 3., "state": "team_a"},
                {"start_sec": 3., "end_sec": 6., "state": "team_b"}]
    out = tmp_path / "overlay.mp4"
    assert render_possession_overlay(video, out, 6, records, team_timeline=timeline,
                                     suggested_start_sec=2, width=160, height=90, fps=8) == out
    info = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(out)], capture_output=True, timeout=15)
    assert b"Video: h264" in info.stderr and b"Duration: 00:00:06.00" in info.stderr
    raw = run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(out),
               "-pix_fmt", "rgb24", "-f", "rawvideo", "pipe:1"])
    first, last = np.frombuffer(raw, dtype=np.uint8).reshape(48, 90, 160, 3)[[0, -1]]
    assert first[2, 120, 0] > 170 and last[2, 120, 2] > 170
    assert first[40, 20, 0] > 150 and first[40, 64, 2] > 150
    assert min(first[40, 108, :2]) > 145
    assert first[44, 96, 0] > 175 and first[44, 96, 2] < 100
    assert min(first[8, 53]) > 160
    assert max(first[82, 100]) < 70
    script = ROOT / "scripts/preview_possession_overlay.py"
    cli = [sys.executable, "-B", str(script)]
    assert b"--trace-json" in run(cli + ["--help"])
    trace = tmp_path / "trace.json"
    trace.write_text(json.dumps({"frame_records": records, "team_timeline": timeline,
                                 "suggested_start_sec": 2, "trace_size": [160, 90]}), encoding="utf-8")
    cli_out = tmp_path / "cli.mp4"
    run(cli + ["--video", str(video), "--trace-json", str(trace), "--whistle-sec", "6",
               "--output", str(cli_out), "--fps", "8", "--width", "160", "--height", "90"])
    assert cli_out.is_file() and video.read_bytes() == before
    with pytest.raises(ValueError, match="separate"):
        render_possession_overlay(video, video, 6, records)
