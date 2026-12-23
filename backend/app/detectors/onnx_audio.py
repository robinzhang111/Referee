"""Bounded PCM decoding, centered HTK log-Mel features and hysteresis decoding.

Features use a periodic Hann window, centered zero padding, unnormalised HTK
triangles, power spectra and natural log(max(mel, 1e-10)). Exported models must
use this frontend or include their own frontend with waveform input.
"""

import importlib
import math
import subprocess
import tempfile

from .audio_windows import seek_args
from .schemas import WhistleCandidate, _validate_number


def numpy_module():
    try:
        return importlib.import_module("numpy")
    except ImportError as exc:
        raise RuntimeError('Install ONNX dependencies: python -m pip install "./backend[onnx]" '
                           '(or python -m pip install onnxruntime numpy in the worker environment)') from exc


def iter_audio_chunks(media_path, sample_rate, chunk_sec, overlap_sec, duration_sec,
                      ffmpeg_path="ffmpeg", *, search_window=None):
    """Yield (sample offset, float32 mono PCM), retaining only one overlapping chunk."""
    np = numpy_module()
    size = round(chunk_sec * sample_rate)
    overlap = round(overlap_sec * sample_rate)
    if size < 1 or not 0 <= overlap < size:
        raise ValueError("Audio chunk must exceed overlap by at least one sample")
    command = [ffmpeg_path, "-hide_banner", "-loglevel", "error", "-nostdin", *seek_args(search_window),
               "-i", str(media_path), "-t", str(duration_sec), "-vn", "-ac", "1",
               "-ar", str(sample_rate), "-f", "f32le", "pipe:1"]
    with tempfile.TemporaryFile() as errors:
        try:
            process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=errors,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except OSError as exc:
            raise RuntimeError(f"Could not start ffmpeg: {exc}") from exc
        try:
            data = process.stdout.read(size * 4)
            offset = 0
            while data:
                if len(data) % 4:
                    raise RuntimeError("ffmpeg returned incomplete float32 PCM")
                yield offset, np.frombuffer(data, dtype="<f4").copy()
                if len(data) < size * 4:
                    break
                fresh = process.stdout.read((size - overlap) * 4)
                if not fresh:
                    break
                data = (data[-overlap * 4:] if overlap else b"") + fresh
                offset += size - overlap
            returncode = process.wait()
            if returncode:
                errors.seek(0)
                detail = errors.read()[-4000:].decode("utf-8", errors="replace")
                raise RuntimeError(f"ffmpeg exited with code {returncode}: {detail.strip()}")
        finally:
            process.stdout.close()
            if process.poll() is None:
                process.terminate()
            process.wait()


def log_mel(samples, spec):
    """Return float32 [mel, time]; frontend convention is documented above."""
    np = numpy_module()
    samples = np.asarray(samples, dtype=np.float32)
    padded = np.pad(samples, (spec.n_fft // 2, spec.n_fft // 2))
    frames = np.lib.stride_tricks.sliding_window_view(padded, spec.n_fft)[::spec.hop_length]
    window = np.zeros(spec.n_fft, dtype=np.float32)
    begin = (spec.n_fft - spec.win_length) // 2
    window[begin:begin + spec.win_length] = np.hanning(spec.win_length + 1)[:-1]
    power = np.abs(np.fft.rfft(frames * window, axis=-1)) ** 2
    mel = lambda hz: 2595.0 * np.log10(1.0 + hz / 700.0)
    points = 700.0 * (10 ** (np.linspace(mel(spec.fmin), mel(spec.fmax),
                                        spec.n_mels + 2) / 2595.0) - 1.0)
    frequencies = np.fft.rfftfreq(spec.n_fft, 1.0 / spec.sample_rate)
    rising = (frequencies[None, :] - points[:-2, None]) / (points[1:-1] - points[:-2])[:, None]
    falling = (points[2:, None] - frequencies[None, :]) / (points[2:] - points[1:-1])[:, None]
    filters = np.maximum(0, np.minimum(rising, falling))
    return np.log(np.maximum(filters @ power.T, 1e-10)).astype(np.float32)


def validate_hysteresis(onset_threshold, offset_threshold, min_duration_sec,
                        max_duration_sec, merge_gap_sec):
    for name, value in locals().copy().items():
        _validate_number(value, name)
    if not 0 < offset_threshold <= onset_threshold <= 1:
        raise ValueError("Require 0 < offset_threshold <= onset_threshold <= 1")
    if not 0 < min_duration_sec <= max_duration_sec:
        raise ValueError("Require 0 < min_duration_sec <= max_duration_sec")


def hysteresis_candidates(times_sec, probs, duration_sec, *, onset_threshold=0.20,
                          offset_threshold=0.10, min_duration_sec=0.12,
                          max_duration_sec=3.0, merge_gap_sec=0.35,
                          sample_step_sec=0.04, evidence=None):
    """Merge before duration filtering; whistle time is segment onset, peak is confidence.

    Each sample applies until the next timestamp. The last applies for one step,
    capped by media duration. Values equal to onset open; only below offset closes.
    """
    validate_hysteresis(onset_threshold, offset_threshold, min_duration_sec,
                        max_duration_sec, merge_gap_sec)
    _validate_number(duration_sec, "duration_sec")
    _validate_number(sample_step_sec, "sample_step_sec")
    if sample_step_sec == 0 or len(times_sec) != len(probs):
        raise ValueError("Require positive sample_step_sec and equally sized times/probs")
    if hasattr(times_sec, "dtype") and hasattr(probs, "dtype"):
        np = numpy_module()
        times_array = np.asarray(times_sec, dtype=np.float64)
        scores = np.asarray(probs, dtype=np.float64)
        if (times_array.ndim != 1 or scores.shape != times_array.shape
                or not np.all((times_array >= 0) & (times_array <= duration_sec))
                or np.any(np.diff(times_array) <= 0) or not np.all((scores >= 0) & (scores <= 1))):
            raise ValueError("Probabilities must be finite in [0,1]; times strictly increasing within media")
        # Each onset closes at the next below-offset frame or at the tail.
        # Keep the first onset for each closing frame.
        starts = np.flatnonzero(scores >= onset_threshold)
        stops = np.r_[np.flatnonzero(scores < offset_threshold), len(scores)]
        stop_indices = np.searchsorted(stops, starts)
        first_onsets = np.flatnonzero(np.diff(stop_indices, prepend=-1))
        times, values = times_array.tolist(), scores.tolist()
        segments = [
            [times[start], times[stop] if stop < len(times) else min(duration_sec, times[-1] + sample_step_sec),
             start, stop]
            for start, stop in zip(starts[first_onsets].tolist(), stops[stop_indices[first_onsets]].tolist())
        ]
    else:
        times, values = list(map(float, times_sec)), list(map(float, probs))
        segments = []
        start = None
        for index, (time, prob) in enumerate(zip(times, values)):
            if (not math.isfinite(time) or not 0 <= time <= duration_sec
                    or (index and time <= times[index - 1])
                    or not math.isfinite(prob) or not 0 <= prob <= 1):
                raise ValueError("Probabilities must be finite in [0,1]; times strictly increasing within media")
            if start is None and prob >= onset_threshold:
                start = index
            if start is not None and (prob < offset_threshold or index == len(values) - 1):
                stop = index if prob < offset_threshold else index + 1
                end = time if stop == index else min(duration_sec, time + sample_step_sec)
                segments.append([times[start], end, start, stop])
                start = None
    merged = []
    for segment in segments:
        if merged and segment[0] - merged[-1][1] <= merge_gap_sec + 1e-9:
            merged[-1][1:] = [segment[1], merged[-1][2], segment[3]]
        else:
            merged.append(segment)
    candidates = []
    for begin, end, first, stop in merged:
        length = end - begin
        if length <= 0 or length + 1e-9 < min_duration_sec or length > max_duration_sec + 1e-9:
            continue
        peak = max(values[first:stop])
        details = dict(evidence or {}) | {
            "onset_threshold": onset_threshold, "offset_threshold": offset_threshold,
            "peak_prob": peak, "mean_prob": sum(values[first:stop]) / (stop - first),
            "segment_start_sec": begin, "segment_end_sec": end,
        }
        candidates.append(WhistleCandidate(begin, length, peak, evidence=details))
    return candidates
