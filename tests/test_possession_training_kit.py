"""Offline WO-012 contracts, including a real FFmpeg benchmark."""

import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import numpy as np
import pytest

from scripts import benchmark_possession as benchmark
from training.possession_3090 import dataset_split as dataset
from training.possession_3090 import export_basketball_onnx as exporter

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "training/possession_3090"


def test_disjoint_matches_and_yolo_layout(tmp_path):
    manifest = tmp_path / "manifest.csv"
    rows = ["match_id,image_path,label_path"]
    for i, match in enumerate(("A", "A", "B", "B", "C")):
        (tmp_path / f"{i}.jpg").write_bytes(f"image {i}".encode())
        (tmp_path / f"{i}.txt").write_text(f"{i % 4} 0.5 0.5 0.4 0.4\n")
        rows.append(f"{match},{i}.jpg,{i}.txt")
    manifest.write_text("\n".join(rows), encoding="utf-8")
    source = dataset.read_manifest(manifest)
    split = dataset.split_matches(source, seed=4)
    assert {s.match_id for s in split["train"]}.isdisjoint(s.match_id for s in split["val"])
    with pytest.raises(ValueError, match="at least two"):
        dataset.split_matches(source[:2])
    out = tmp_path / "yolo"
    yaml = dataset.build_dataset(manifest, out, seed=4)
    assert "names:\n  0: ball\n  1: player\n  2: referee\n  3: rim\n" in yaml.read_text()
    audit = json.loads((out / "split.json").read_text())["splits"]
    for part, samples in split.items():
        assert [row["match_id"] for row in audit[part]] == [s.match_id for s in samples]
        for row, sample in zip(audit[part], samples):
            image = out / "images" / part / row["image"]
            label = out / "labels" / part / image.with_suffix(".txt").name
            assert image.read_bytes() == sample.image.read_bytes()
            assert label.read_text() == sample.label.read_text()
    with pytest.raises(FileExistsError):
        dataset.build_dataset(manifest, out)
    (tmp_path / "0.txt").write_text("8 .5 .5 .4 .4")
    with pytest.raises(ValueError, match="class 0–3"):
        dataset.read_manifest(manifest)
    (tmp_path / "0.txt").write_text("")
    (tmp_path / "3.jpg").write_bytes((tmp_path / "0.jpg").read_bytes())
    with pytest.raises(ValueError, match="Duplicate image"):
        dataset.read_manifest(manifest)


def test_sidecar_shapes_class_order_and_parity(tmp_path):
    path = tmp_path / "fixture.onnx"
    path.write_bytes(b"fixture")
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    meta = exporter.model_metadata(path, "yolo", 640, 640)
    assert meta == dict(input_width=640, input_height=640, output_format="xyxy_conf_cls",
                        ball_class_ids=[0], player_class_ids=[1], referee_class_ids=[2],
                        rim_class_ids=[3], sha256=digest)
    assert set(exporter.model_metadata(path, "yolo", 640, 640, profile="wo007")) == {
        "input_width", "input_height", "output_format", "ball_class_ids", "player_class_ids"}
    loadable = exporter.model_metadata(path, "yolo", 640, 640, profile="wo010")
    assert loadable == {key: value for key, value in meta.items() if key != "sha256"}
    assert exporter.model_metadata(path, "wasb", 512, 288) == {
        "input_width": 512, "input_height": 288, "num_frames": 3,
        "heatmap_threshold": .5, "sha256": digest}
    assert exporter.class_remap({0: "player", 1: "Basketball", 2: "rim", 3: "referee"}) == [1, 0, 3, 2]
    with pytest.raises(ValueError, match="precisely"):
        exporter.class_remap(["player", "ball"])
    rows = np.array([[[10., 10., 20., 20., .8, 0.], [0., 0., 0., 0., 0., 0.]]])
    actual = rows.copy()
    actual[0, 0, 0] += .01
    assert exporter.check_parity(rows, actual, "yolo")["detections"] == 1
    actual[0, 0, -1] = 1
    with pytest.raises(ValueError, match="class IDs differ"):
        exporter.check_parity(rows, actual, "yolo")
    heat = np.full((1, 3, 4, 5), .5)
    assert exporter.check_parity(heat, heat, "wasb")["max_abs_error"] == 0
    with pytest.raises(ValueError, match="parity"):
        exporter.check_parity(heat, heat + .01, "wasb")


@pytest.mark.parametrize("name", ["dataset_split.py", "export_basketball_onnx.py", "finetune_basketball.py"])
def test_help_and_ast_without_torch(name, tmp_path):
    path = KIT / name
    compile(ast.parse(path.read_text(encoding="utf-8")), str(path), "exec")
    code = '''
import runpy, sys
from pathlib import Path
class Block:
    def find_spec(self, name, *args):
        if name.split('.')[0] in ('torch', 'torchvision', 'ultralytics', 'onnx', 'onnxruntime'):
            raise AssertionError(name)
sys.meta_path.insert(0, Block())
sys.path.insert(0, str(Path(sys.argv[1]).parent))
sys.argv = [sys.argv[1], '--help']
runpy.run_path(sys.argv[0], run_name='__main__')
'''
    process = subprocess.run([sys.executable, "-B", "-c", code, str(path)], cwd=tmp_path,
                             encoding="utf-8", capture_output=True, timeout=20)
    assert process.returncode == 0, process.stderr
    assert "usage:" in process.stdout


def test_bash_scripts_are_strict_lf():
    paths = sorted(KIT.glob("*.sh"))
    assert [path.name for path in paths] == ["run_export_vision.sh", "run_finetune_vision.sh"]
    for path in paths:
        raw = path.read_bytes()
        assert raw.startswith(b"#!/usr/bin/env bash\nset -euo pipefail\n")
        assert b"\r" not in raw and raw.endswith(b"\n")


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "hard cut.mp4"
    yy, xx = np.indices((90, 160))
    frames = []
    for i in range(200):
        pixels = np.full((90, 160), 5) if i < 80 else 170 + 50 * (((xx - 2 * i) // 10 + yy // 10) % 2)
        frames.append(pixels.astype(np.uint8).tobytes())
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
                    "-f", "rawvideo", "-pix_fmt", "gray", "-s", "160x90", "-r", "20",
                    "-i", "pipe:0", "-an", "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
                   input=b"".join(frames), check=True, capture_output=True, timeout=30)
    return path


@pytest.mark.parametrize("fmt", ["csv", "json"])
def test_benchmark_real_cut_and_reports(video, tmp_path, fmt):
    labels = tmp_path / f"truth.{fmt}"
    labels.write_text(
        'whistle_time_sec,possession_start_sec\n00:08,2.5\n9,1\n1,\n' if fmt == "csv" else
        '[{"whistle_time_sec":8,"possession_start_sec":2.5},'
        '{"whistle_time_sec":9,"possession_start_sec":1},'
        '{"whistle_time_sec":1,"possession_start_sec":null}]', encoding="utf-8")
    md, js = tmp_path / "report.md", tmp_path / "report.json"
    process = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/benchmark_possession.py"),
                              "--media", str(video), "--ground-truth", str(labels),
                              "--detectors", "fallback_window", "video_motion_start",
                              "--pre-roll", "5", "--post-roll", "2",
                              "--output-md", str(md), "--output-json", str(js)],
                             cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=45)
    assert process.returncode == 0, process.stderr
    report = json.loads(js.read_text(encoding="utf-8"))
    assert report["duration_sec"] == 10 and report["post_roll_sec"] == 2
    dets = report["detectors"]
    fixed, motion = dets["fallback_window"], dets["video_motion_start"]
    for result, coverage in ((fixed, 0), (motion, 2 / 3)):
        assert (result["total_events"], result["evaluable_events"]) == (3, 2)
        assert result["ai_coverage_rate"] == coverage
        assert result["fallback_rate"] == pytest.approx(1 - coverage)
        assert result["avg_elapsed_sec_per_event"] == pytest.approx(
            sum(row["elapsed_sec"] for row in result["events"]) / 3)
        assert result["events"][2]["abs_error_sec"] is None
        assert [result["all"][key] for key in ("within_1_5s_rate", "within_3_0s_rate")] == [.5, 1.]
    assert [row["pred_start_sec"] for row in fixed["events"]] == [3, 4, 0]
    assert [row["pred_start_sec"] for row in motion["events"]] == [4, 4, 0]
    assert set(fixed["ai_only"].values()) == {None}
    assert fixed["all"]["mae_sec"] == fixed["all"]["median_abs_error_sec"] == 1.75
    assert motion["all"] == motion["ai_only"]
    assert motion["all"]["mae_sec"] == motion["all"]["median_abs_error_sec"] == 2.25
    assert "gt_start_sec" in md.read_text(encoding="utf-8") and "—" in process.stdout


def test_benchmark_rejects_bad_ground_truth(tmp_path):
    path = tmp_path / "invalid.json"
    for content in ("[]", '[{"whistle_time_sec":1}]',
                    '[{"whistle_time_sec":1,"possession_start_sec":2}]'):
        path.write_text(content)
        with pytest.raises(ValueError):
            benchmark.load_ground_truth(path)


def test_benchmark_onnx_loads_generated_sidecar(video, tmp_path):
    from test_possession_detectors import tiny_detection_onnx

    weights = tmp_path / "possession_det.onnx"
    tiny_detection_onnx(weights)
    profile = ("wo010" if (ROOT / "backend/app/detectors/ball_wasb_onnx.py").is_file()
               else "wo007")
    meta = exporter.model_metadata(weights, "yolo", 160, 90, profile=profile)
    weights.with_suffix(".meta.json").write_text(json.dumps(meta), encoding="utf-8")
    labels = tmp_path / "truth.json"
    labels.write_text('[{"whistle_time_sec":8,"possession_start_sec":4}]', encoding="utf-8")
    result = benchmark.run_benchmark(video, labels, ["onnx_possession_start"], pre_roll=5,
                                     params={"onnx_possession_start": {
                                         "model_path": str(weights), "confidence_threshold": 1}})
    row = result["detectors"]["onnx_possession_start"]["events"][0]
    assert row["start_source"] == "fallback" and row["pred_start_sec"] == 3
    assert row["abs_error_sec"] == 1
