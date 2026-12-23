import json
from types import SimpleNamespace

import pytest

from app.detectors.schemas import MediaContext, WhistleCandidate
from app.detectors.whistle_hybrid import HybridWhistleDetector
from app.detectors import whistle_onnx
from app.services.analysis_service import _whistle_options
from app.services.pipeline_defaults_service import WEIGHT_FILES, resolve_detector


def test_hybrid_fusion(tmp_path, monkeypatch):
    detector = HybridWhistleDetector()
    weights = tmp_path / "frame_mn10.onnx"
    weights.touch()
    ctx = MediaContext(tmp_path / "match.mp4", 30)
    windows = [(0, 25)]
    progress = []

    def branch(expected, hits):
        def detect(context, params, callback):
            assert context is ctx and params["search_windows"] == windows
            assert all(params[key] == value for key, value in expected.items())
            callback(1, "done")
            return [WhistleCandidate(time, .2, confidence) for time, confidence in hits]
        return detect

    monkeypatch.setattr(detector.baseline, "detect", branch(
        {"whistle_ratio_threshold": .45, "min_snr_db": 5, "min_duration_sec": .08},
        [(2, .5), (5, .88), (7, .87), (12, .98)],
    ))
    monkeypatch.setattr(detector.onnx, "detect", branch(
        {"onset_threshold": .10, "offset_threshold": .05, "min_duration_sec": .06},
        [(2.5, .4), (9, .28), (11.5, .95), (15, .27)],
    ))
    hits = detector.detect(ctx, {"model_path": str(weights), "search_windows": windows},
                           lambda value, _: progress.append(value))
    assert [hit.whistle_time_sec for hit in hits] == [2, 5, 9, 12]
    assert [hit.evidence["fusion"] for hit in hits] == ["both", "narrowband_strong", "onnx_only", "both"]
    assert [hit.confidence for hit in hits] == pytest.approx([.75, .88, .28, .99])
    assert progress == [.5, 1]


def test_missing_weights_keeps_weak_baseline_candidate(tmp_path, monkeypatch):
    detector = HybridWhistleDetector()
    hits = [WhistleCandidate(2, .2, .30)]
    monkeypatch.setattr(detector.baseline, "detect", lambda *_: hits)
    monkeypatch.setattr(detector.onnx, "detect", lambda *_: pytest.fail("Missing model invoked"))
    assert detector.detect(MediaContext(tmp_path / "match.mp4", 10),
                           {"model_path": str(tmp_path / "missing.onnx")}) == hits


@pytest.mark.parametrize(("level", "onset", "offset", "ratio"), [
    ("conservative", .20, .10, .55), ("balanced", .10, .05, .45), ("sensitive", .08, .04, .40),
])
def test_hybrid_presets_reach_both_branches(tmp_path, monkeypatch, level, onset, offset, ratio):
    detector = HybridWhistleDetector()
    weights = tmp_path / "frame_mn10.onnx"
    weights.touch()
    actual = {}
    monkeypatch.setattr(detector.baseline, "detect", lambda _, params, cb: actual.update(base=params) or [])
    monkeypatch.setattr(detector.onnx, "detect", lambda _, params, cb: actual.update(onnx=params) or [])
    params = _whistle_options({"whistle_params": {"model_path": str(weights)}}, "hybrid_whistle", level)
    assert detector.detect(MediaContext(tmp_path / "match.mp4", 10), params) == []
    assert actual["base"]["whistle_ratio_threshold"] == ratio
    assert "min_rms" not in actual["base"]
    assert (actual["onnx"]["onset_threshold"], actual["onnx"]["offset_threshold"]) == (onset, offset)


def test_hybrid_is_first_auto_choice():
    for weights, name in (({"frame_mn10.onnx": True}, "hybrid_whistle"),
                          ({"ced_tiny.onnx": True}, "onnx_ced_tiny"), ({}, "baseline_narrowband")):
        assert resolve_detector("auto", "whistle", dict.fromkeys(WEIGHT_FILES, False) | weights).info.name == name


@pytest.mark.parametrize(("index", "hybrid_thresholds", "onnx_thresholds", "cutoff"), [
    (0, (.45, .22), (.50, .25), .58),
    (396, (.10, .05), (.20, .10), .28),
])
def test_sidecar_controls_index_default_thresholds_and_fusion(
    tmp_path, monkeypatch, index, hybrid_thresholds, onnx_thresholds, cutoff,
):
    weights = tmp_path / "frame_mn10.onnx"
    weights.touch()
    weights.with_suffix(".meta.json").write_text(json.dumps({"target_class_indices": [index]}))
    detector = HybridWhistleDetector()
    ctx = MediaContext(tmp_path / "match.mp4", 10)
    monkeypatch.setattr(detector.baseline, "detect", lambda *_: [])
    node = SimpleNamespace(name="audio", type="tensor(float)")
    monkeypatch.setattr(whistle_onnx, "create_session", lambda *_: SimpleNamespace(
        get_inputs=lambda: [node], get_outputs=lambda: [node],
    ))
    observed = []

    def scan(ctx, window, progress, values, thresholds, spec, session, inp, out, evidence, np, file):
        observed.append((spec.target_class_indices, thresholds["onset_threshold"],
                         thresholds["offset_threshold"], evidence["target_class_indices_source"]))
        return [WhistleCandidate(1, .2, cutoff - .01), WhistleCandidate(2, .2, cutoff)]

    monkeypatch.setattr(detector.onnx, "_scan", scan)
    params = {"model_path": str(weights)}
    assert [hit.whistle_time_sec for hit in detector.detect(ctx, params)] == [2]
    assert observed.pop() == ([index], *hybrid_thresholds, "sidecar")
    detector.onnx.detect(ctx, params)
    assert observed.pop() == ([index], *onnx_thresholds, "sidecar")
    detector.detect(ctx, params | {"target_class_indices": [1], "onset_threshold": .70, "offset_threshold": .40})
    assert observed.pop() == ([1], .70, .40, "params")


@pytest.mark.parametrize(("level", "onnx", "hybrid"), [
    ("conservative", (.65, .35), (.60, .32, .72)),
    ("balanced", (.50, .25), (.45, .22, .58)),
    ("sensitive", (.35, .18), (.32, .16, .48)),
])
def test_single_class_service_presets(tmp_path, level, onnx, hybrid):
    weights = tmp_path / "custom.onnx"
    weights.touch()
    weights.with_suffix(".meta.json").write_text('{"target_class_indices":[0]}')
    options = {"whistle_params": {"model_path": str(weights)}}
    keys = ("onset_threshold", "offset_threshold")
    for name in ("onnx_frame_mn10", "onnx_ced_tiny"):
        params = _whistle_options(options, name, level)
        assert tuple(params[key] for key in keys) == onnx
        assert params.get("min_duration_sec") == (.08 if level == "sensitive" else None)
    params = _whistle_options(options, "hybrid_whistle", level)
    assert tuple(params[key] for key in (*keys, "onnx_only_threshold")) == hybrid
    assert _whistle_options(options | {"onset_threshold": .99}, "hybrid_whistle", level)["onset_threshold"] == .99
