"""In-memory whistle inference and timestamped PCM retention for live capture."""

from collections.abc import Callable
from dataclasses import replace
import logging
from queue import Empty, Full, Queue
from threading import Lock

import numpy as np

from app.detectors.onnx_audio import hysteresis_candidates, log_mel
from app.detectors.schemas import WhistleCandidate
from app.detectors.whistle_baseline import (
    FRAME_SIZE, HOP_SIZE, NarrowbandWhistleDetector, _frequency_bins, _whistle_groups,
)
from app.detectors.whistle_hybrid import (
    HYBRID_SENSITIVITY, PHYSICAL_DEFAULTS, HybridWhistleDetector,
)
from app.detectors.whistle_onnx import (
    FrameMN10WhistleDetector, checked_model_sha256, create_session, load_model_spec,
)
from app.live.contracts import AudioChunk


logger = logging.getLogger(__name__)
SAMPLE_RATE = 32_000
WINDOW = 2 * SAMPLE_RATE
HOP = SAMPLE_RATE // 2
HISTORY = 20 * SAMPLE_RATE
Inference = Callable[[np.ndarray], list[WhistleCandidate]]
# Anti-alias before 2:1 decimation for the repository's 16 kHz weights.
_TAPS = np.arange(-31, 32)
_LOWPASS = np.sinc(0.45 * _TAPS) * np.hanning(len(_TAPS))
_LOWPASS /= _LOWPASS.sum()


def _bins(frequencies):
    return [round(frequency * FRAME_SIZE / 16_000) for frequency, _ in frequencies]


class _PcmNarrowband(NarrowbandWhistleDetector):
    """Compute the baseline's Goertzel bins together using an FFT."""

    frame_size = FRAME_SIZE * 2
    hop_size = HOP_SIZE * 2
    window = np.hanning(frame_size)
    whistle_bins = [_bins(group) for group in _whistle_groups()]
    background_bins = _bins(_frequency_bins(200, 1200))

    def detect(self, samples, params=None, on_progress=None):
        frames = np.lib.stride_tricks.sliding_window_view(samples, self.frame_size)[::self.hop_size]
        windowed = (frames - frames.mean(axis=1, keepdims=True)) * self.window
        power = np.abs(np.fft.rfft(windowed, axis=1)) ** 2
        groups = np.column_stack([power[:, bins].sum(axis=1) for bins in self.whistle_bins])
        band = groups.sum(axis=1)
        background = power[:, self.background_bins].sum(axis=1)
        energy = np.square(windowed).sum(axis=1)
        whistle_bins = [index for group in self.whistle_bins for index in group]
        starts = np.arange(len(frames)) * self.hop_size / SAMPLE_RATE
        features = (
            starts, starts + self.frame_size / SAMPLE_RATE,
            np.sqrt(np.square(frames).mean(axis=1)),
            np.minimum(1.0, 2 * band / np.maximum(self.frame_size * energy, 1e-12)),
            10 * np.log10((band + 1e-12) / (background + 1e-12)),
            groups.max(axis=1) / np.maximum(band, 1e-12),
            np.asarray(whistle_bins)[power[:, whistle_bins].argmax(axis=1)] * SAMPLE_RATE / self.frame_size,
        )
        return self._decode_features(
            tuple(values.tolist() for values in features), self.info.default_params | (params or {}),
            explicit_floor="min_rms" in (params or {}),
        )


class _PcmFrameMN10(FrameMN10WhistleDetector):
    def __init__(self, path):
        super().__init__()
        self.live_spec = load_model_spec(path, self.spec)
        digest = checked_model_sha256(path, self.live_spec.sha256)
        self.evidence = {"model_name": self.info.name, "model_sha256": digest}
        self.session = create_session(path, threads=2)
        self.input, = self.session.get_inputs()
        self.output = next(node for node in self.session.get_outputs()
                           if not self.live_spec.output_name or self.live_spec.output_name == node.name)
        if (self.live_spec.sample_rate not in (SAMPLE_RATE, SAMPLE_RATE // 2) or self.input.type != "tensor(float)"
                or self.live_spec.input_name not in ("", self.input.name)):
            raise ValueError("Incompatible live FrameMN10 input")

    def detect(self, samples, params=None, on_progress=None):
        spec = self.live_spec
        duration = len(samples) / SAMPLE_RATE
        if spec.sample_rate != SAMPLE_RATE:
            samples = np.convolve(samples, _LOWPASS, mode="same")[::2].astype(np.float32)
        if spec.input_kind == "waveform":
            tensor = samples[None, :]
        else:
            features = log_mel(samples, spec)
            if spec.input_layout in ("BTF", "B1TF"):
                features = features.T
            tensor = features[None, None, :, :] if spec.input_layout.startswith("B1") else features[None, :, :]
        time_axis = -1 if spec.input_kind == "waveform" or spec.input_layout.endswith("FT") else -2
        fixed = self.input.shape[time_axis]
        if isinstance(fixed, int) and fixed > tensor.shape[time_axis]:
            padding = [(0, 0)] * tensor.ndim
            padding[time_axis] = (0, fixed - tensor.shape[time_axis])
            # Preserve true silence through the frontend for fixed-length models.
            tensor = np.pad(tensor, padding, constant_values=0 if spec.input_kind == "waveform" else np.log(1e-10))
        tensor = np.ascontiguousarray(tensor, dtype=np.float32)
        raw = self.session.run([self.output.name], {self.input.name: tensor})[0][0]
        frames = raw.T if spec.output_layout == "BCT" else raw
        if spec.output_layout == "BC":
            frames = frames[None, :]
        scores = frames[:, spec.target_class_indices].astype(np.float64)
        if spec.output_activation == "sigmoid":
            exponential = np.exp(-np.abs(scores))
            scores = np.where(scores >= 0, 1 / (1 + exponential), exponential / (1 + exponential))
        model_duration = (tensor.shape[-1] / spec.sample_rate if spec.input_kind == "waveform"
                          else (tensor.shape[time_axis] - 1) * spec.hop_length / spec.sample_rate)
        step = spec.frame_step_sec or model_duration / len(scores)
        times = np.arange(len(scores)) * step
        valid = times < duration
        values = self.info.default_params | (params or {})
        return hysteresis_candidates(
            times[valid], scores.max(axis=1)[valid], duration, sample_step_sec=step,
            evidence=self.evidence, **{key: values[key] for key in (
                "onset_threshold", "offset_threshold", "min_duration_sec", "max_duration_sec", "merge_gap_sec",
            )},
        )


def make_inference(sensitivity: str) -> Inference:
    hybrid = HybridWhistleDetector()
    hybrid.baseline = _PcmNarrowband()
    model = hybrid.onnx.model_path()
    finetuned = model.parent / "finetuned" / model.name
    if finetuned.is_file():
        model = finetuned
    physical_params = PHYSICAL_DEFAULTS | {
        "whistle_ratio_threshold": HYBRID_SENSITIVITY[sensitivity]["whistle_ratio_threshold"],
    }
    if not model.is_file():
        return lambda samples: hybrid.baseline.detect(samples, physical_params)

    try:
        hybrid.onnx = _PcmFrameMN10(model)
        params = {"model_path": str(model)}
        params.update(hybrid.sensitivity_params(sensitivity, params))
    except Exception:
        logger.exception("Live FrameMN10 setup failed, using narrowband detection")
        return lambda samples: hybrid.baseline.detect(samples, physical_params)

    def infer(samples):
        nonlocal params
        if params is not None:
            try:
                return hybrid.detect(samples, params)
            except Exception:
                logger.exception("Live FrameMN10 inference failed, using narrowband detection")
                params = None
        return hybrid.baseline.detect(samples, physical_params)

    return infer


class StreamWhistle:
    def __init__(self, inference: Inference, cooldown_sec: float = 3.5):
        self._infer = inference
        self._cooldown = cooldown_sec
        self._last_whistle = float("-inf")
        self._last_end = float("-inf")
        self._lock = Lock()
        self._samples = np.empty(0, dtype=np.float32)
        self._start = 0
        self._next_end = WINDOW
        self._origin: float | None = None
        self._first_window = True
        self._windows: Queue[tuple[int, np.ndarray, bool]] = Queue(maxsize=4)

    @property
    def origin(self) -> float | None:
        with self._lock:
            return self._origin

    def feed(self, chunk: AudioChunk) -> None:
        """Capture callback. Queue bounded snapshots without running inference."""
        if chunk.sample_rate != SAMPLE_RATE:
            raise ValueError("Live whistle detection requires 32 kHz PCM")
        samples = np.asarray(chunk.samples, dtype=np.float32).reshape(-1)
        if not len(samples):
            return
        start = round(chunk.start_mono_sec * SAMPLE_RATE)
        with self._lock:
            if self._origin is None:
                self._origin = chunk.start_mono_sec
            expected = self._start + len(self._samples)
            if not len(self._samples) or abs(start - expected) > 1:
                self._start = start
                self._samples = np.empty(0, dtype=np.float32)
                self._next_end = start + WINDOW
            audio = np.concatenate((self._samples, samples))
            end = self._start + len(audio)
            while self._next_end <= end:
                offset = self._next_end - self._start - WINDOW
                snapshot = (self._next_end - WINDOW, audio[offset:offset + WINDOW].copy(), self._first_window)
                self._first_window = False
                try:
                    self._windows.put_nowait(snapshot)
                except Full:
                    try:
                        self._windows.get_nowait()
                    except Empty:
                        pass
                    self._windows.put_nowait(snapshot)
                self._next_end += HOP
            self._samples = audio[-HISTORY:].copy()
            self._start = end - len(self._samples)

    def detect_next(self, timeout: float) -> list[WhistleCandidate]:
        try:
            start, samples, first_window = self._windows.get(timeout=timeout)
        except Empty:
            return []
        hits = []
        for candidate in sorted(self._infer(samples), key=lambda hit: hit.whistle_time_sec):
            offset = candidate.whistle_time_sec
            time = start / SAMPLE_RATE + offset
            if offset >= WINDOW / SAMPLE_RATE or (not first_window and offset < 0.032):
                continue
            overlaps = time < self._last_end
            self._last_end = max(self._last_end, time + candidate.duration_sec)
            if overlaps or time - self._last_whistle < self._cooldown:
                continue
            hits.append(replace(candidate, whistle_time_sec=time))
            self._last_whistle = time
        return hits

    def audio_between(self, start_sec: float, end_sec: float) -> np.ndarray | None:
        with self._lock:
            start = round(start_sec * SAMPLE_RATE) - self._start
            end = round(end_sec * SAMPLE_RATE) - self._start
            if 0 <= start < end <= len(self._samples):
                return self._samples[start:end].copy()
        return None

