"""Offline plugin contracts; tiny ONNX bytes are generated locally without onnx/torch."""

from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import wave

import pytest

from app.detectors import (CedTinyWhistleDetector, FrameMN10WhistleDetector,
                           MediaContext, OnnxModelSpec, SubprocessWhistleDetector,
                           default_registry, run_detection_pipeline)
from app.detectors import onnx_audio, whistle_onnx
from app.detectors.onnx_audio import hysteresis_candidates, iter_audio_chunks, log_mel
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts import benchmark_whistle, prepare_whistle_onnx
from backend.app.detectors import whistle_onnx as benchmark_onnx


@pytest.fixture
def np():
    return pytest.importorskip("numpy", reason="Optional ONNX extra is not installed")


def write_wave(path, np, duration=3.0, rate=16000):
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        stream.writeframes(np.full(round(duration * rate), 24576, dtype="<i2").tobytes())
    return path


def weights(tmp_path, detector, **metadata):
    path = tmp_path / detector.default_filename
    path.write_bytes(b"stub weights")
    path.with_suffix(".meta.json").write_text(json.dumps(metadata), encoding="utf-8")
    return path


class StubSession:
    def __init__(self, infer, shape, output_shape=None):
        self.infer = infer
        self.inputs = [SimpleNamespace(name="audio", type="tensor(float)", shape=shape)]
        self.outputs = [SimpleNamespace(name="scores", type="tensor(float)", shape=output_shape)]
        self.feeds = []

    def get_inputs(self):
        return self.inputs

    def get_outputs(self):
        return self.outputs

    def run(self, names, feed):
        assert names == ["scores"]
        tensor = feed["audio"]
        assert str(tensor.dtype) == "float32"
        self.feeds.append(tensor)
        return [self.infer(tensor, len(self.feeds) - 1)]


@pytest.mark.parametrize("detector", [FrameMN10WhistleDetector(), CedTinyWhistleDetector()])
def test_features_dimensions_finite_and_tonal_energy(np, detector):
    spec = detector.spec
    t = np.arange(spec.sample_rate) / spec.sample_rate
    high = log_mel(0.5 * np.sin(2 * np.pi * 3200 * t), spec)
    low = log_mel(0.5 * np.sin(2 * np.pi * 200 * t), spec)
    silence = log_mel(np.zeros(spec.sample_rate), spec)
    assert high.shape == (spec.n_mels, spec.sample_rate // spec.hop_length + 1)
    assert high.dtype == np.float32 and np.isfinite(high).all()
    assert np.isfinite(silence).all()
    high_bins = high.max(axis=1).argsort()[-3:]
    assert high_bins.mean() > spec.n_mels / 2
    assert high[high_bins, 5:-5].mean() > low[high_bins, 5:-5].mean() + 10
    assert high[high_bins, 5:-5].mean() > silence[high_bins].mean() + 10


def test_hysteresis_jitter_merge_filter_and_tail():
    times = [i / 10 for i in range(20)]
    probs = [0, .8, .3, .4, .09, .9, .5, .09, 0, 0, 0, .8, .09, 0, 0, 0, 0, .7, .6, .6]
    candidates = hysteresis_candidates(times, probs, 1.95, sample_step_sec=.1,
                                        min_duration_sec=.2, merge_gap_sec=.11)
    assert [c.whistle_time_sec for c in candidates] == [.1, 1.7]
    assert candidates[0].duration_sec == pytest.approx(.6)
    assert candidates[0].confidence == .9
    assert candidates[0].evidence["mean_prob"] == pytest.approx(sum(probs[1:7]) / 6)
    assert candidates[1].duration_sec == pytest.approx(.25)
    assert candidates[1].evidence["segment_end_sec"] == 1.95
    assert hysteresis_candidates([0, .1, .2], [.8, .8, .8], .3,
                                  max_duration_sec=.15, sample_step_sec=.1) == []
    assert hysteresis_candidates([], [], 1) == []


@pytest.mark.parametrize("kwargs", [dict(offset_threshold=.5, onset_threshold=.4),
    dict(onset_threshold=0), dict(merge_gap_sec=-1), dict(min_duration_sec=0),
    dict(max_duration_sec=.01), dict(onset_threshold=float("nan")), dict(sample_step_sec=0)])
def test_invalid_hysteresis_parameters(kwargs):
    with pytest.raises(ValueError):
        hysteresis_candidates([0, .1], [.8, 0], 1, **kwargs)


@pytest.mark.parametrize("times,probs", [([.2, .1], [.8, 0]), ([0], [2]),
    ([0], [float("nan")]), ([2], [.8]), ([0], [])])
def test_invalid_probability_series(times, probs):
    with pytest.raises(ValueError):
        hysteresis_candidates(times, probs, 1)


def test_pcm_stream_overlap_partial_tail_and_errors(np, tmp_path):
    media = write_wave(tmp_path / "中文 音频.wav", np, duration=2.3)
    original = media.read_bytes()
    chunks = list(iter_audio_chunks(media, 16000, 1, .25, 2.3))
    assert [offset for offset, _ in chunks] == [0, 12000, 24000]
    assert [len(samples) for _, samples in chunks] == [16000, 16000, 12800]
    assert all(np.allclose(samples, .75) for _, samples in chunks)
    assert np.array_equal(chunks[0][1][-4000:], chunks[1][1][:4000])
    assert media.read_bytes() == original
    with pytest.raises(RuntimeError, match="ffmpeg exited"):
        list(iter_audio_chunks(tmp_path / "missing.wav", 16000, 1, 0, 1))
    with pytest.raises(RuntimeError, match="Could not start ffmpeg"):
        list(iter_audio_chunks(media, 16000, 1, 0, 1, str(tmp_path / "missing.exe")))
    with pytest.raises(ValueError, match="overlap"):
        list(iter_audio_chunks(media, 16000, 1, 1, 1))


@pytest.mark.parametrize("layout", ["BTC", "BCT"])
@pytest.mark.parametrize("input_kind,input_layout", [("waveform", "B1FT"),
    ("log_mel", "B1FT"), ("log_mel", "BFT"), ("log_mel", "BTF"), ("log_mel", "B1TF")])
def test_frame_chunks_seam_timing_and_evidence(np, tmp_path, monkeypatch, layout, input_kind, input_layout):
    detector = FrameMN10WhistleDetector()
    path = weights(tmp_path, detector, input_kind=input_kind, input_layout=input_layout,
        sample_rate=100, n_fft=16, win_length=16, hop_length=10, n_mels=4,
        fmax=50, frame_step_sec=.1, target_class_indices=[0, 1], output_layout=layout)
    starts = [0, 8, 16]

    def infer(tensor, index):
        time = starts[index] + np.arange(100) / 10
        logits = np.full((1, 100, 2), -1000.0)
        logits[0, (time >= 8.6) & (time < 9.6), 1] = 1000
        logits[0, time >= 24.8, 0] = 1
        return logits.transpose(0, 2, 1) if layout == "BCT" else logits

    rank = 2 if input_kind == "waveform" else (4 if input_layout.startswith("B1") else 3)
    session = StubSession(infer, [None] * rank)
    monkeypatch.setattr(whistle_onnx, "create_session", lambda *a: session)
    monkeypatch.setattr(whistle_onnx, "iter_audio_chunks", lambda *a: (pair for pair in
        [(0, np.ones(1000)), (800, np.ones(1000)), (1600, np.ones(900))]))
    progress = []
    result = detector.detect(MediaContext(tmp_path / "input.mp4", 25),
        {"model_path": str(path), "chunk_overlap_sec": 2, "gain": 2},
        lambda p, m: progress.append(p))
    assert len(result) == 2
    assert [r.whistle_time_sec for r in result] == pytest.approx([8.6, 24.8])
    assert [r.duration_sec for r in result] == pytest.approx([1.0, .2])
    assert result[0].confidence == 1
    assert result[0].evidence == {"model_name": "onnx_frame_mn10", "model_version": "1.0.0",
        "model_path_name": path.name, "model_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "input_kind": input_kind, "output_layout": layout, "target_class_indices": [0, 1],
        "onset_threshold": .20, "offset_threshold": .10, "peak_prob": 1.0, "mean_prob": 1.0,
        "segment_start_sec": pytest.approx(8.6), "segment_end_sec": pytest.approx(9.6)}
    assert str(tmp_path) not in json.dumps(result[0].evidence)
    assert progress[0] == 0 and progress[-1] == 1 and progress == sorted(progress)
    assert len(session.feeds) == 3
    if input_kind == "waveform":
        assert session.feeds[0].shape == (1, 1000)
        assert np.all(session.feeds[0] == 2)
        assert np.all(session.feeds[-1][0, -100:] == 0)
    else:
        expected = {"B1FT": (1, 1, 4, 101), "BFT": (1, 4, 101),
                    "BTF": (1, 101, 4), "B1TF": (1, 1, 101, 4)}
        assert session.feeds[0].shape == expected[input_layout]


def test_ced_short_window_and_frame_sidecar(np, tmp_path, monkeypatch):
    detector = CedTinyWhistleDetector()
    path = weights(tmp_path, detector, input_kind="waveform", output_activation="prob", target_class_indices=[0])
    session = StubSession(lambda tensor, index: np.array([[.8]]), [1, 32000])
    monkeypatch.setattr(whistle_onnx, "create_session", lambda *a: session)
    media = write_wave(tmp_path / "media.wav", np)
    result = detector.detect(MediaContext(media, 3), {"model_path": str(path)})
    assert len(result) == 1 and result[0].whistle_time_sec == 1
    assert result[0].evidence["segment_end_sec"] == 3
    assert len(session.feeds) == 5
    path.with_suffix(".meta.json").write_text(json.dumps({"input_kind": "waveform",
        "output_layout": "BCT", "frame_step_sec": .1, "target_class_indices": [0]}), encoding="utf-8")
    session = StubSession(lambda t, i: np.ones((1, 1, 100)), [1, 160000])
    result = detector.detect(MediaContext(media, 3), {"model_path": str(path)})
    assert len(result) == 1 and result[0].whistle_time_sec == 0
    assert result[0].duration_sec == 3


def test_model_resolution_metadata_and_params(tmp_path, monkeypatch):
    detector = FrameMN10WhistleDetector()
    assert detector.model_path() == ROOT / "models/frame_mn10.onnx"
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path))
    assert detector.model_path() == tmp_path / "frame_mn10.onnx"
    explicit = tmp_path / "explicit.onnx"
    assert detector.model_path({"model_path": str(explicit)}) == explicit
    assert detector.info.default_params["target_class_indices"] == [396]
    assert CedTinyWhistleDetector().info.default_params["window_sec"] == 2
    ctx = MediaContext(tmp_path / "media", 1)
    for params in ({"gain": -1}, {"chunk_sec": 1, "chunk_overlap_sec": 1},
                   {"intra_op_num_threads": .5}, {"onset_threshold": .2, "offset_threshold": .3}):
        with pytest.raises(ValueError):
            detector.detect(ctx, params)
    path = weights(tmp_path, detector, unsupported=True)
    with pytest.raises(RuntimeError, match="Invalid ONNX metadata"):
        detector.detect(ctx)
    path.with_suffix(".meta.json").write_text('{"sha256": "' + '0' * 64 + '"}')
    with pytest.raises(RuntimeError, match="SHA-256 mismatch"):
        detector.detect(ctx)


@pytest.mark.parametrize("kwargs", [dict(input_kind="unknown"), dict(input_layout="NCHW"),
    dict(output_layout="TC"), dict(output_activation="softmax"), dict(mel_scale="slaney"),
    dict(target_class_indices=[]), dict(target_class_indices=[True]), dict(n_fft=0),
    dict(fmax=32000), dict(win_length=2048), dict(frame_step_sec=0)])
def test_invalid_model_metadata(kwargs):
    with pytest.raises(ValueError):
        OnnxModelSpec(**kwargs)


def test_missing_models_and_lazy_dependencies(tmp_path, monkeypatch, client):
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path))
    real_import = whistle_onnx.importlib.import_module

    def no_optional(name, *args, **kwargs):
        if name in ("numpy", "onnxruntime"):
            raise ModuleNotFoundError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(whistle_onnx, "importlib", SimpleNamespace(import_module=no_optional))
    response = client.get("/api/detectors")
    assert response.status_code == 200
    assert {d["name"] for d in response.json()["whistle"]} >= {"onnx_frame_mn10", "onnx_ced_tiny"}
    for detector in (FrameMN10WhistleDetector(), CedTinyWhistleDetector()):
        with pytest.raises(RuntimeError, match="weights missing.*model_path"):
            detector.detect(MediaContext(tmp_path / "media", 1))
        weights(tmp_path, detector)
        with pytest.raises(RuntimeError, match="pip install.*backend\\[onnx\\]"):
            detector.detect(MediaContext(tmp_path / "media", 1))
    monkeypatch.setattr(onnx_audio, "importlib", SimpleNamespace(import_module=no_optional))
    with pytest.raises(RuntimeError, match="pip install"):
        onnx_audio.numpy_module()


def test_fresh_import_and_api_without_optional_modules(tmp_path):
    code = '''
import sys
class Block:
    def find_spec(self, fullname, *args):
        if fullname.split('.')[0] in ('numpy', 'onnxruntime'):
            raise ImportError(fullname)
sys.meta_path.insert(0, Block())
import app.detectors
assert 'numpy' not in sys.modules and 'onnxruntime' not in sys.modules
from app.main import create_app
from fastapi.testclient import TestClient
with TestClient(create_app()) as client:
    assert client.get('/api/detectors').status_code == 200
assert 'numpy' not in sys.modules and 'onnxruntime' not in sys.modules
'''
    import os
    process = subprocess.run([sys.executable, "-B", "-c", code], cwd=ROOT / "backend",
        env=os.environ | {"DATA_DIR": str(tmp_path / "data"), "DB_PATH": str(tmp_path / "app.sqlite3")},
        capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert process.returncode == 0, process.stderr


@pytest.mark.parametrize("name", ["onnx_frame_mn10", "onnx_ced_tiny"])
def test_pipeline_and_benchmark_by_registered_name(np, tmp_path, monkeypatch, name):
    assert benchmark_whistle.default_registry.get(name).info.name == name
    detector = default_registry.get(name)
    path = weights(tmp_path, detector, input_kind="waveform", output_layout="BC", output_activation="prob")
    session = StubSession(lambda t, i: np.full((1, 527), .9), [1, 16000 if "ced" in name else 32000])
    monkeypatch.setattr(whistle_onnx, "create_session", lambda *a: session)
    monkeypatch.setattr(benchmark_onnx, "create_session", lambda *a: session)
    media = write_wave(tmp_path / "media.wav", np, duration=2)
    params = {"model_path": str(path), "window_sec": 1.0, "hop_sec": .25}
    events = run_detection_pipeline(MediaContext(media, 2), detector, whistle_params=params)
    assert len(events) == 1 and events[0].start_source == "fallback"
    assert events[0].suggested_start_sec == 0
    assert events[0].evidence["model_name"] == name
    gt = tmp_path / "gt.json"
    gt.write_text("[0.5]", encoding="utf-8")
    report = benchmark_whistle.run_benchmark(media, gt, [name], params={name: params})
    result = report["detectors"][name]
    assert (result["tp"], result["fp"], result["fn"], result["f1"]) == (1, 0, 0, 1)


def tiny_identity_onnx(path, samples=16000):
    """Encode ModelProto/GraphProto/ValueInfoProto wire fields for Identity, opset 13.

    Keeping this tiny fixture in stdlib avoids adding the ONNX exporter as a runtime dependency.
    ORT parses and validates these bytes in the integration tests below.
    """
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

    shape = message(1, number(1, 1)) + message(1, number(1, samples))
    tensor_type = number(1, 1) + message(2, shape)

    def value_info(name):
        return message(1, name) + message(2, message(1, tensor_type))

    node = message(1, "audio") + message(2, "scores") + message(4, "Identity")
    graph = (message(1, node) + message(2, "tiny_identity")
             + message(11, value_info("audio")) + message(12, value_info("scores")))
    path.write_bytes(number(1, 8) + message(7, graph) + message(8, number(2, 13)))


@pytest.fixture
def real_model(tmp_path):
    pytest.importorskip("onnxruntime", reason="Optional ONNX runtime is not installed")
    detector = CedTinyWhistleDetector()
    path = weights(tmp_path, detector, input_kind="waveform", output_activation="prob", target_class_indices=[0])
    tiny_identity_onnx(path)
    return path


def test_real_ort_pipeline_cli_and_worker(np, real_model, tmp_path):
    media = write_wave(tmp_path / "真实 中文.wav", np)
    params = {"model_path": str(real_model), "window_sec": 1, "hop_sec": .25,
              "target_class_indices": [0]}
    result = CedTinyWhistleDetector().detect(MediaContext(media, 3), params)
    assert len(result) == 1 and result[0].whistle_time_sec == .5
    assert result[0].confidence == .75
    assert result[0].evidence["segment_end_sec"] == 3
    inspected = prepare_whistle_onnx.inspect_model(real_model, CedTinyWhistleDetector(), True)
    assert inspected["inputs"][0]["shape"] == [1, 16000]
    assert inspected["metadata"]["input_kind"] == "waveform"
    assert inspected["metadata"]["output_layout"] == "BC"
    assert json.loads(real_model.with_suffix(".meta.json").read_text())["sha256"] == hashlib.sha256(real_model.read_bytes()).hexdigest()
    adapter = SubprocessWhistleDetector([sys.executable, "-B", str(ROOT / "scripts/onnx_whistle_worker.py"),
        "--detector", "onnx_ced_tiny"], info=CedTinyWhistleDetector().info, timeout_sec=30)
    # The adapter forwards its advertised defaults as explicit parameters.
    # Use the same operative thresholds to compare the transport paths.
    thresholds = {key: result[0].evidence[key] for key in ("onset_threshold", "offset_threshold")}
    bridged = adapter.detect(MediaContext(media, 3), params | thresholds)
    assert [asdict(c) for c in bridged] == [asdict(c) for c in result]
    process = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/prepare_whistle_onnx.py"),
        "inspect", "--model", str(real_model), "--preset", "onnx_ced_tiny", "--write-meta"],
        capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert process.returncode == 0, process.stderr
    assert json.loads(process.stdout)["metadata"]["sha256"] == inspected["metadata"]["sha256"]


@pytest.mark.parametrize("command", ["verify-presets", "export-guide"])
def test_cli_missing_models_is_offline_success(tmp_path, command):
    arguments = [sys.executable, "-B", str(ROOT / "scripts/prepare_whistle_onnx.py"), command]
    if command == "verify-presets":
        arguments.extend(["--models-dir", str(tmp_path)])
    process = subprocess.run(arguments, cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=30)
    assert process.returncode == 0, process.stderr
    if command == "verify-presets":
        assert process.stdout.count("MISSING") == 2
        assert "--detectors baseline_narrowband onnx_frame_mn10 onnx_ced_tiny" in process.stdout
    else:
        assert "frame_mn10" in process.stdout and "CED-Tiny" in process.stdout
        assert "396" in process.stdout and "torch" in process.stdout


def test_cli_valid_and_invalid_sidecars(real_model, tmp_path, capsys):
    assert prepare_whistle_onnx.main(["verify-presets", "--models-dir", str(tmp_path)]) == 0
    assert "metadata valid" in capsys.readouterr().out
    real_model.with_suffix(".meta.json").write_text('{"output_layout": "TC"}')
    with pytest.raises(SystemExit) as exc:
        prepare_whistle_onnx.main(["verify-presets", "--models-dir", str(tmp_path)])
    assert exc.value.code == 2


@pytest.mark.parametrize("failure", ["shape", "classes", "nan", "prob"])
def test_output_contract_errors(np, tmp_path, monkeypatch, failure):
    detector = CedTinyWhistleDetector()
    path = weights(tmp_path, detector, input_kind="waveform", target_class_indices=[0], output_activation="prob")
    outputs = {"shape": np.ones((1, 1, 1)), "classes": np.ones((1, 0)),
               "nan": np.array([[np.nan]]), "prob": np.array([[1.1]])}
    session = StubSession(lambda t, i: outputs[failure], [1, 32000])
    monkeypatch.setattr(whistle_onnx, "create_session", lambda *a: session)
    monkeypatch.setattr(whistle_onnx, "iter_audio_chunks", lambda *a: (pair for pair in [(0, np.ones(32000))]))
    with pytest.raises(RuntimeError):
        detector.detect(MediaContext(tmp_path / "media", 2), {"model_path": str(path)})
