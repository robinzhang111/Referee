"""Optional CPU ONNX plugins. Importing/registering never loads NumPy, ORT or weights."""

from dataclasses import asdict, dataclass, field, replace
import hashlib
import importlib
import json
import logging
import os
from pathlib import Path

from .audio_windows import normalize_search_windows, scan_audio_windows
from .base import WhistleDetector
from .onnx_audio import (hysteresis_candidates, iter_audio_chunks, log_mel,
                         numpy_module, validate_hysteresis)
from .schemas import DetectorInfo, _validate_number
from .whistle_cache import cache_path, load_curve, save_curve

PROJECT_ROOT = Path(__file__).resolve().parents[3]
SIDECAR_FIELDS = {"sha256", "model_name", "export_source", "class_names"}
LOGGER = logging.getLogger(__name__)
SLOT_CONVENTIONS = {
    396: "WO-009 pretrained export slot 396",
    402: "original AudioSet index 402 (Whistle)",
    0: "fine-tuned binary export slot 0",
}


def validate_sha256(value):
    if not isinstance(value, str) or (value and
            (len(value) != 64 or any(c not in "0123456789abcdef" for c in value))):
        raise ValueError("sha256 must be empty or 64 lowercase hex characters")


@dataclass(frozen=True)
class OnnxModelSpec:
    model_name: str = "onnx_frame_mn10"
    input_kind: str = "log_mel"
    input_layout: str = "B1FT"
    output_layout: str = "BTC"
    output_activation: str = "sigmoid"
    sample_rate: int = 32000
    n_fft: int = 1024
    win_length: int = 800
    hop_length: int = 320
    n_mels: int = 128
    fmin: float = 0.0
    fmax: float = 15000.0
    mel_scale: str = "htk"
    frame_step_sec: float | None = 0.04
    target_class_indices: list[int] = field(default_factory=lambda: [396])
    sha256: str = ""
    input_name: str = ""
    output_name: str = ""

    def __post_init__(self):
        for name in ("sample_rate", "n_fft", "win_length", "hop_length", "n_mels"):
            value = getattr(self, name)
            if type(value) is not int or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if self.win_length > self.n_fft:
            raise ValueError("win_length must not exceed n_fft")
        if self.input_kind not in ("waveform", "log_mel"):
            raise ValueError("input_kind must be waveform or log_mel")
        if self.input_layout not in ("B1FT", "BFT", "BTF", "B1TF"):
            raise ValueError("Unsupported input_layout")
        if self.output_layout not in ("BTC", "BCT", "BC"):
            raise ValueError("Unsupported output_layout")
        if self.output_activation not in ("sigmoid", "prob"):
            raise ValueError("output_activation must be sigmoid or prob")
        if self.mel_scale != "htk":
            raise ValueError("Only HTK mel_scale is supported")
        _validate_number(self.fmin, "fmin")
        _validate_number(self.fmax, "fmax")
        if not self.fmin < self.fmax <= self.sample_rate / 2:
            raise ValueError("Require 0 <= fmin < fmax <= Nyquist")
        if self.frame_step_sec is not None:
            _validate_number(self.frame_step_sec, "frame_step_sec")
            if self.frame_step_sec == 0:
                raise ValueError("frame_step_sec must be positive or null (infer from output length)")
        if (not isinstance(self.target_class_indices, list) or not self.target_class_indices
                or any(type(i) is not int or i < 0 for i in self.target_class_indices)):
            raise ValueError("target_class_indices must be a non-empty list of nonnegative integers")
        validate_sha256(self.sha256)
        for name in ("model_name", "input_name", "output_name"):
            if not isinstance(getattr(self, name), str):
                raise ValueError(f"{name} must be a string")


def model_sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def checked_model_sha256(path, expected=""):
    try:
        digest = model_sha256(path)
    except OSError as exc:
        raise RuntimeError(f"Could not read ONNX weights {Path(path).name}: {exc}") from exc
    if expected and expected != digest:
        raise RuntimeError(f"ONNX SHA-256 mismatch for {Path(path).name}; verify weights and metadata")
    return digest


def read_model_sidecar(path):
    meta = Path(path).with_suffix(".meta.json")
    if not meta.exists():
        return {}
    try:
        values = json.loads(meta.read_text(encoding="utf-8"))
        if not isinstance(values, dict):
            raise ValueError("metadata must be a JSON object")
        validate_sha256(values.get("sha256", ""))
        for key in ("model_name", "export_source"):
            if key in values and not isinstance(values[key], str):
                raise ValueError(f"{key} must be a string")
        if "class_names" in values:
            names = values["class_names"]
            if isinstance(names, dict) and all(k.isascii() and k.isdecimal() for k in names):
                names = list(names.values())
            if not isinstance(names, list) or any(not isinstance(name, str) for name in names):
                raise ValueError("class_names must be a list of strings or an index-to-name object")
        return values
    except (OSError, TypeError, ValueError) as exc:
        raise RuntimeError(f"Invalid ONNX metadata {meta.name}: {exc}") from exc


def _apply_model_spec(path, preset, values):
    try:
        return replace(preset, **{k: v for k, v in values.items() if k not in ("export_source", "class_names")})
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Invalid ONNX metadata {Path(path).with_suffix('.meta.json').name}: {exc}") from exc


def load_model_spec(path, preset):
    return _apply_model_spec(path, preset, read_model_sidecar(path))


ONNX_SENSITIVITY = {
    "conservative": {"onset_threshold": 0.35, "offset_threshold": 0.18},
    "balanced": {"onset_threshold": 0.20, "offset_threshold": 0.10},
    "sensitive": {"onset_threshold": 0.10, "offset_threshold": 0.05, "min_duration_sec": 0.08},
}
FINETUNED_ONNX_SENSITIVITY = {
    "conservative": {"onset_threshold": 0.65, "offset_threshold": 0.35},
    "balanced": {"onset_threshold": 0.50, "offset_threshold": 0.25},
    "sensitive": {"onset_threshold": 0.35, "offset_threshold": 0.18, "min_duration_sec": 0.08},
}


def is_single_class_sidecar(metadata):
    return metadata.get("target_class_indices") == [0]


def create_session(path, threads=0):
    try:
        ort = importlib.import_module("onnxruntime")
    except ImportError as exc:
        raise RuntimeError('Install ONNX dependencies: python -m pip install "./backend[onnx]"; '
                           'or run scripts/onnx_whistle_worker.py in a Python 3.11+ '
                           'environment with onnxruntime numpy') from exc
    options = ort.SessionOptions()
    options.intra_op_num_threads = threads or max(1, min(4, (os.cpu_count() or 2) // 2))
    LOGGER.info("%s ORT intra_op_num_threads=%s", Path(path).name, options.intra_op_num_threads)
    try:
        return ort.InferenceSession(str(path), sess_options=options,
                                    providers=["CPUExecutionProvider"])
    except Exception as exc:
        raise RuntimeError(f"Could not load ONNX model {Path(path).name}: {exc}") from exc


class OnnxWhistleDetector(WhistleDetector):
    def __init__(self, spec: OnnxModelSpec, default_filename: str, *, ffmpeg_path="ffmpeg"):
        self.spec = spec
        self.default_filename = default_filename
        self.ffmpeg_path = ffmpeg_path

    @property
    def info(self):
        defaults = {"model_path": "", "onset_threshold": 0.20, "offset_threshold": 0.10,
                    "min_duration_sec": 0.12, "max_duration_sec": 3.0, "merge_gap_sec": 0.35,
                    "chunk_sec": 10.0, "chunk_overlap_sec": 1.0,
                    "target_class_indices": list(self.spec.target_class_indices),
                    "intra_op_num_threads": 0, "gain": 1.0, "search_windows": None}
        if self.spec.output_layout == "BC":
            defaults.update(window_sec=2.0, hop_sec=0.25)
        return DetectorInfo(self.spec.model_name, "1.0.0", "whistle",
                            "Optional CPU ONNX whistle detector; requires local weights and metadata",
                            defaults)

    def model_path(self, params=None):
        explicit = (params or {}).get("model_path")
        return (Path(explicit).expanduser() if explicit else
                Path(os.environ.get("REFEREE_MODELS_DIR") or PROJECT_ROOT / "models") / self.default_filename)

    def is_single_class(self, params):
        path = self.model_path(params)
        return path.is_file() and is_single_class_sidecar(read_model_sidecar(path))

    def sensitivity_params(self, level, params):
        presets = FINETUNED_ONNX_SENSITIVITY if self.is_single_class(params) else ONNX_SENSITIVITY
        return presets.get(level, {})

    def detect(self, ctx, params=None, on_progress=None):
        if params is not None and not isinstance(params, dict):
            raise ValueError("params must be an object")
        params = params or {}
        values = self.info.default_params | params
        windows = normalize_search_windows(values["search_windows"], ctx.duration_sec)
        path = self.model_path(values)
        metadata = read_model_sidecar(path) if windows != [] and path.is_file() else {}
        if is_single_class_sidecar(metadata):
            values.update(FINETUNED_ONNX_SENSITIVITY["balanced"] | params)
        thresholds = {key: values[key] for key in ("onset_threshold", "offset_threshold",
                      "min_duration_sec", "max_duration_sec", "merge_gap_sec")}
        validate_hysteresis(**thresholds)
        for key in ("gain", "chunk_sec", "chunk_overlap_sec", "window_sec", "hop_sec"):
            if key in values:
                _validate_number(values[key], key)
                if key not in ("chunk_overlap_sec", "gain") and values[key] == 0:
                    raise ValueError(f"{key} must be positive")
        threads = values["intra_op_num_threads"]
        if type(threads) is not int or threads < 0:
            raise ValueError("intra_op_num_threads must be a nonnegative integer")
        if values["chunk_overlap_sec"] >= values["chunk_sec"]:
            raise ValueError("chunk_overlap_sec must be smaller than chunk_sec")
        if values.get("hop_sec", 0.25) > values.get("window_sec", 2.0):
            raise ValueError("hop_sec must not exceed window_sec")
        if windows == []:
            return scan_audio_windows(ctx, windows, None, on_progress)
        if not path.is_file():
            raise RuntimeError(f"ONNX weights missing: place {self.default_filename} at {path} "
                               "or set model_path / REFEREE_MODELS_DIR")
        spec = _apply_model_spec(path, self.spec, metadata)
        source = "sidecar" if "target_class_indices" in metadata else "preset"
        if params and "target_class_indices" in params:
            spec = replace(spec, target_class_indices=params["target_class_indices"])
            source = "params"
        digest = checked_model_sha256(path, spec.sha256)
        convention = SLOT_CONVENTIONS.get(spec.target_class_indices[0]) if len(spec.target_class_indices) == 1 else None
        LOGGER.info("%s target_class_indices=%s source=%s convention=%s", path.name,
                    spec.target_class_indices, source, convention)
        if not ctx.has_audio or ctx.duration_sec == 0:
            if on_progress:
                on_progress(1.0, "No audio to detect")
            return []
        evidence = {"model_name": self.info.name, "model_version": self.info.version,
                    "model_path_name": path.name, "model_sha256": digest,
                    "input_kind": spec.input_kind, "output_layout": spec.output_layout,
                    "target_class_indices": list(spec.target_class_indices)}
        # Keep the historical multi-slot evidence shape for existing consumers.
        if len(spec.target_class_indices) == 1:
            evidence["target_class_indices_source"] = source
            if convention:
                evidence["target_class_indices_convention"] = convention

        normalized = None if windows is None else [tuple(map(float, pair)) for pair in windows]
        inference = dict(model_sha256=digest, detector_name=self.info.name,
                         target_class_indices=spec.target_class_indices, normalized_search_windows=normalized,
                         duration_sec=float(ctx.duration_sec), spec=asdict(spec), ffmpeg=str(self.ffmpeg_path),
                         preprocessing={key: float(values[key]) for key in
                                        ("gain", "chunk_sec", "chunk_overlap_sec", "window_sec", "hop_sec")
                                        if key in values})
        session = np = input_node = output_node = None

        def scan(local, window, progress):
            nonlocal session, np, input_node, output_node
            cached_at = cache_path(ctx.media_path, window=None if window is None else tuple(map(float, window)),
                                   **inference)
            curve = load_curve(cached_at, local.duration_sec)
            if curve is None and session is None:
                session = create_session(path, threads)
                np = numpy_module()
                inputs, outputs = session.get_inputs(), session.get_outputs()
                if len(inputs) != 1:
                    raise RuntimeError("ONNX graph must have exactly one audio input")
                input_node = inputs[0]
                output_node = next((node for node in outputs if not spec.output_name or node.name == spec.output_name), None)
                if (output_node is None or (spec.input_name and spec.input_name != input_node.name)
                        or input_node.type != "tensor(float)"):
                    raise RuntimeError("ONNX I/O names/type disagree with metadata; require float32 audio input")
            if progress:
                progress(0.0, f"Decoding {self.info.name}" if curve is None else "Loaded cached whistle scores")
            cache_args = {"curve": curve, "cache_file": cached_at} if cached_at is not None else {}
            return self._scan(local, window, progress, values, thresholds, spec, session,
                              input_node, output_node, evidence, np, path.name, **cache_args)

        return scan_audio_windows(ctx, windows, scan, on_progress)

    def _scan(self, ctx, search_window, on_progress, values, thresholds, spec, session,
              input_node, output_node, evidence, np, filename, *, curve=None, cache_file=None):
        if curve is None:
            curve = self._infer_curve(ctx, search_window, on_progress, values, spec, session,
                                      input_node, output_node, np, filename)
            save_curve(cache_file, *curve[:2], ctx.duration_sec, curve[2])
        times, probabilities, tail_step = curve
        candidates = hysteresis_candidates(times, probabilities, ctx.duration_sec,
                                           sample_step_sec=tail_step, evidence=evidence, **thresholds)
        if on_progress:
            on_progress(1.0, f"Completed {self.info.name}")
        return candidates

    def _infer_curve(self, ctx, search_window, on_progress, values, spec, session,
                     input_node, output_node, np, filename):
        clip_mode = spec.output_layout == "BC"
        # BC scores are timestamped at each valid window's midpoint; the final
        # score covers its remaining right half up to the media boundary.
        chunk_sec = values.get("window_sec", 2.0) if clip_mode else values["chunk_sec"]
        overlap_sec = chunk_sec - values.get("hop_sec", 0.25) if clip_mode else values["chunk_overlap_sec"]
        chunk_samples = round(chunk_sec * spec.sample_rate)
        times, probabilities = [], []
        step = values.get("hop_sec", 0.25) if clip_mode else spec.frame_step_sec
        seek = {"search_window": search_window} if search_window is not None else {}
        chunks = iter_audio_chunks(ctx.media_path, spec.sample_rate, chunk_sec, overlap_sec,
                                   ctx.duration_sec, self.ffmpeg_path, **seek)
        try:
            for offset, samples in chunks:
                start = offset / spec.sample_rate
                valid_sec = len(samples) / spec.sample_rate
                last = len(samples) < chunk_samples or start + valid_sec >= ctx.duration_sec - 1 / spec.sample_rate
                samples = np.pad(samples, (0, chunk_samples - len(samples))) * values["gain"]
                if spec.input_kind == "waveform":
                    tensor = samples[None, :]
                else:
                    features = log_mel(samples, spec)
                    if spec.input_layout in ("BTF", "B1TF"):
                        features = features.T
                    tensor = features[None, None, :, :] if spec.input_layout.startswith("B1") else features[None, :, :]
                tensor = np.ascontiguousarray(tensor, dtype=np.float32)
                if (len(input_node.shape) != tensor.ndim or any(
                        type(size) is int and size > 0 and size != actual
                        for size, actual in zip(input_node.shape, tensor.shape))):
                    raise RuntimeError(f"ONNX input shape {input_node.shape} differs from {tensor.shape}; "
                                       "check sidecar frontend/layout and chunk_sec/window_sec")
                try:
                    raw = session.run([output_node.name], {input_node.name: tensor})[0]
                except Exception as exc:
                    raise RuntimeError(f"ONNX inference failed for {filename}: {exc}") from exc
                raw = np.asarray(raw)
                rank = 2 if clip_mode else 3
                if raw.ndim != rank or raw.shape[0] != 1:
                    raise RuntimeError(f"ONNX output shape {raw.shape} disagrees with {spec.output_layout}")
                frames = raw[0].T if spec.output_layout == "BCT" else raw[0]
                if clip_mode:
                    frames = frames[None, :]
                if frames.shape[0] == 0 or max(spec.target_class_indices) >= frames.shape[-1]:
                    raise RuntimeError("ONNX target_class_indices exceed output classes or output has no frames")
                selected = frames[:, spec.target_class_indices].astype(np.float64)
                if not np.isfinite(selected).all():
                    raise RuntimeError("ONNX output contains non-finite values")
                if spec.output_activation == "sigmoid":
                    # exp(-abs(x)) avoids overflow for either sign of extreme logits.
                    exp = np.exp(-np.abs(selected))
                    selected = np.where(selected >= 0, 1 / (1 + exp), exp / (1 + exp))
                elif np.any((selected < 0) | (selected > 1)):
                    raise RuntimeError("ONNX prob output must be in [0,1]; check output_activation")
                probs = selected.max(axis=-1)
                if clip_mode:
                    frame_times = [start + valid_sec / 2]
                    lower, upper = start, min(ctx.duration_sec, start + valid_sec)
                else:
                    step = spec.frame_step_sec or chunk_sec / len(probs)
                    frame_times = start + np.arange(len(probs)) * step
                    lower = start + overlap_sec / 2 if offset else 0.0
                    upper = min(ctx.duration_sec, start + valid_sec,
                                ctx.duration_sec if last else start + chunk_sec - overlap_sec / 2)
                for time, prob in zip(frame_times, probs):
                    if lower <= time < upper and (not times or time > times[-1] + 1e-9):
                        times.append(float(time))
                        probabilities.append(float(prob))
                if on_progress:
                    on_progress(min(0.99, (start + valid_sec) / ctx.duration_sec),
                                f"Inferred {self.info.name}: {start + valid_sec:.1f}s")
        finally:
            chunks.close()
        tail_step = ctx.duration_sec - times[-1] if clip_mode and times else step or 0.04
        return times, probabilities, tail_step


class FrameMN10WhistleDetector(OnnxWhistleDetector):
    def __init__(self, *, ffmpeg_path="ffmpeg"):
        super().__init__(OnnxModelSpec(), "frame_mn10.onnx", ffmpeg_path=ffmpeg_path)


class CedTinyWhistleDetector(OnnxWhistleDetector):
    def __init__(self, *, ffmpeg_path="ffmpeg"):
        super().__init__(OnnxModelSpec(model_name="onnx_ced_tiny", sample_rate=16000,
                         n_fft=512, win_length=512, hop_length=160, n_mels=64,
                         fmin=50.0, fmax=8000.0, output_layout="BC", frame_step_sec=None),
                         "ced_tiny.onnx", ffmpeg_path=ffmpeg_path)
