import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import wave

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.detectors import whistle_onnx
from scripts import tune_whistle_threshold as tuner


def test_tuning_cli_infers_once_and_reports_top_five(tmp_path, monkeypatch, capsys):
    import numpy as np

    model = tmp_path / "frame_mn10.onnx"
    model.write_bytes(b"stub weights")
    model.with_suffix(".meta.json").write_text(json.dumps({
        "input_kind": "waveform", "sample_rate": 16000,
        "fmax": 8000, "frame_step_sec": .1, "target_class_indices": [0],
    }), encoding="utf-8")
    media = tmp_path / "fixture.wav"
    with wave.open(str(media), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        stream.writeframes(bytes(32000 * 3))
    truth = tmp_path / "truth.csv"
    truth.write_text("time_sec\n0.3\n2.0\n", encoding="utf-8")
    probabilities = np.full(30, .02, dtype=np.float32)
    probabilities[3:6] = .9
    probabilities[10:13] = .6
    probabilities[20:23] = .85
    counts = {"sessions": 0, "forward": 0}

    class Session:
        def get_inputs(self):
            return [SimpleNamespace(name="audio", type="tensor(float)", shape=[None, None])]

        def get_outputs(self):
            return [SimpleNamespace(name="scores", shape=[1, None, 1])]

        def run(self, names, feed):
            assert names == ["scores"] and feed["audio"].shape == (1, 48000)
            counts["forward"] += 1
            return [np.log(probabilities / (1 - probabilities)).reshape(1, -1, 1)]

    def open_session(path, threads):
        assert path == model
        counts["sessions"] += 1
        return Session()

    monkeypatch.setattr(whistle_onnx, "create_session", open_session)
    md, output = tmp_path / "report.md", tmp_path / "report.json"
    decoder = whistle_onnx.hysteresis_candidates
    assert tuner.main(["--media", str(media), "--ground-truth", str(truth),
                       "--detector", "onnx_frame_mn10",
                       "--params-json", json.dumps({"model_path": str(model), "chunk_sec": 3}),
                       "--output-md", str(md), "--output-json", str(output)]) == 0
    assert counts == {"sessions": 1, "forward": 1}
    assert whistle_onnx.hysteresis_candidates is decoder
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["grid_combinations"] == 84 and report["probability_samples"] == 30
    assert report["inference_passes"] == 1 and len(report["top_5"]) == 5
    best = report["top_5"][0]
    assert (best["f1"], best["fp_per_hour"], best["tp"], best["fp"], best["fn"]) == (1, 0, 2, 0, 0)
    assert best["mean_abs_error_sec"] == pytest.approx(0)
    params = best["params_json"]["onnx_frame_mn10"]
    assert params["onset_threshold"] == .65 and params["offset_threshold"] == pytest.approx(.26)
    assert params["model_path"] == str(model)
    assert json.dumps(best["params_json"], ensure_ascii=False) in md.read_text(encoding="utf-8")
    assert capsys.readouterr().out == md.read_text(encoding="utf-8")


def test_grid_matches_full_decoder_with_merge_and_tail(monkeypatch):
    times = [index / 10 for index in range(11)]
    probabilities = [.1, .7, .75, .4, .19, .7, .2, .1, .75, .5, .3]
    ctx = SimpleNamespace(duration_sec=1.1)
    detector = tuner.default_registry.get("onnx_frame_mn10", "whistle")
    grids = {"onset_thresholds": (.7,), "offset_ratios": (.4, .6),
             "min_durations": (.2,), "merge_gaps": (0, .11)}
    monkeypatch.setattr(tuner, "capture_probability_curve", lambda *_: (times, probabilities, 1.1, .1))
    report = tuner.tune(detector, ctx, [.1, .8], grids)
    for row in report["top_5"]:
        params = row["params_json"][detector.info.name]
        direct = tuner.hysteresis_candidates(times, probabilities, 1.1, sample_step_sec=.1, **params)
        metrics = tuner.compute_metrics([.1, .8], [hit.whistle_time_sec for hit in direct], 1.1)
        assert all(row[key] == metrics[key] for key in ("f1", "fp_per_hour", "mean_abs_error_sec"))


def test_tuning_help():
    result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/tune_whistle_threshold.py"), "--help"],
                            cwd=ROOT, capture_output=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert all(flag in result.stdout for flag in (b"--detector", b"--ground-truth", b"--output-json"))


def test_real_uvicorn_m5_m6():
    result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/e2e_smoke.py")],
                            cwd=ROOT, capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["status"] == "passed" and summary["uvicorn_exit_code"] == 0
    assert summary["workspace_removed"] and not Path(summary["workspace"]).exists()
    assert len(summary["checks"]) == 8
    assert summary["checks_v2"] == [
        "targeted_whistle_search", "refine_boundaries_and_clip", "clip_recut_preserve_review",
        "batch_review_and_zip_package", "maintenance_endpoints",
    ]
