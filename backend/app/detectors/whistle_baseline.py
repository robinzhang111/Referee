"""Streaming 16 kHz Goertzel baseline. Confidence is a band ratio, not a probability."""

from array import array
from collections import deque
import math
from statistics import pstdev
import subprocess
import sys
import tempfile

from .audio_windows import normalize_search_windows, scan_audio_windows, seek_args
from .base import WhistleDetector
from .schemas import (DetectorInfo, MediaContext, ProgressCallback,
                      WhistleCandidate, _validate_number)
from .whistle_cache import cache_path, load_narrowband_features, save_narrowband_features

SAMPLE_RATE = 16000
FRAME_SIZE = 512
HOP_SIZE = 256


def _goertzel_power(samples: list[float], coefficient: float) -> float:
    previous = previous2 = 0.0
    for sample in samples:
        current = sample + coefficient * previous - previous2
        previous2, previous = previous, current
    return max(0.0, previous * previous + previous2 * previous2
               - coefficient * previous * previous2)


def _frequency_bins(low: float, high: float) -> list[tuple[float, float]]:
    return [(index * SAMPLE_RATE / FRAME_SIZE,
             2.0 * math.cos(2.0 * math.pi * index / FRAME_SIZE))
            for index in range(math.ceil(low * FRAME_SIZE / SAMPLE_RATE),
                               math.floor(high * FRAME_SIZE / SAMPLE_RATE) + 1)]


def _whistle_groups() -> list[list[tuple[float, float]]]:
    groups: list[list[tuple[float, float]]] = [[] for _ in range(13)]
    # 175 Hz group spacing; adjacent DFT bins avoid gaps between narrow probes.
    for frequency, coefficient in _frequency_bins(2400, 4500):
        groups[int((frequency - 2400 + 87.5) // 175)].append((frequency, coefficient))
    return groups


class NarrowbandWhistleDetector(WhistleDetector):
    info = DetectorInfo(
        "baseline_narrowband", "1.0.0", "whistle",
        "16 kHz narrowband whistle screening with tonality, pitch continuity and adaptive gain tolerance.",
        {"whistle_ratio_threshold": 0.55, "min_snr_db": 6.0, "min_rms": 0.01,
         "min_duration_sec": 0.12, "max_duration_sec": 3.0, "merge_gap_sec": 0.35,
         "min_tonality": 0.42, "max_freq_jump_hz": 650.0, "adaptive_noise_floor": True,
         "search_windows": None},
    )

    def __init__(self, ffmpeg_path: str = "ffmpeg") -> None:
        self.ffmpeg_path = ffmpeg_path

    def detect(self, ctx: MediaContext, params: dict | None = None,
               on_progress: ProgressCallback | None = None) -> list[WhistleCandidate]:
        if params is not None and not isinstance(params, dict):
            raise ValueError("params must be an object")
        unknown = (params or {}).keys() - self.info.default_params.keys()
        if unknown:
            raise ValueError(f"Unknown baseline parameters: {sorted(unknown)}")
        values = self.info.default_params | (params or {})
        windows = normalize_search_windows(values.pop("search_windows"), ctx.duration_sec)
        for name, value in values.items():
            if name == "adaptive_noise_floor":
                if type(value) is not bool:
                    raise ValueError("adaptive_noise_floor must be a boolean")
                continue
            _validate_number(value, name, minimum=-math.inf if name == "min_snr_db" else 0.0,
                             maximum=1.0 if name in ("whistle_ratio_threshold", "min_tonality") else None)
        if not 0 < values["min_duration_sec"] <= values["max_duration_sec"]:
            raise ValueError("Require 0 < min_duration_sec <= max_duration_sec")
        explicit_floor = "min_rms" in (params or {})
        return scan_audio_windows(ctx, windows,
                                  lambda local, window, progress: self._scan(
                                      local, values, window, progress, explicit_floor=explicit_floor),
                                  on_progress)

    def _scan(self, ctx, values, search_window, on_progress, *, explicit_floor):
        if on_progress:
            on_progress(0.0, "Decoding mono 16 kHz PCM")
        if not ctx.has_audio or ctx.duration_sec == 0:
            if on_progress:
                on_progress(1.0, "No audio to detect")
            return []

        cache_file = cache_path(
            ctx.media_path,
            detector=self.info.name,
            version=self.info.version,
            sample_rate=SAMPLE_RATE,
            frame_size=FRAME_SIZE,
            hop_size=HOP_SIZE,
            window=list(search_window) if search_window is not None else None,
        )
        features = load_narrowband_features(cache_file, ctx.duration_sec)
        if features is None:
            features = self._extract_frame_features(ctx, search_window, on_progress)
            save_narrowband_features(cache_file, features, ctx.duration_sec)
        elif on_progress:
            on_progress(0.85, "Loaded narrowband feature cache")
        result = self._decode_features(features, values, explicit_floor=explicit_floor)
        if on_progress:
            on_progress(1.0, f"Detected {len(result)} whistle candidates")
        return result

    def _extract_frame_features(self, ctx, search_window, on_progress):
        window = [0.5 - 0.5 * math.cos(2.0 * math.pi * i / (FRAME_SIZE - 1))
                  for i in range(FRAME_SIZE)]
        groups = _whistle_groups()
        background_bins = _frequency_bins(200, 1200)
        command = [self.ffmpeg_path, "-hide_banner", "-loglevel", "error", "-nostdin", *seek_args(search_window),
                   "-i", str(ctx.media_path), "-vn", "-ac", "1", "-ar", str(SAMPLE_RATE),
                   "-f", "s16le", "pipe:1"]
        starts: list[float] = []
        ends: list[float] = []
        rms_values: list[float] = []
        ratios: list[float] = []
        snrs: list[float] = []
        tonalities: list[float] = []
        peak_freqs: list[float] = []
        # A file-backed stderr prevents a full error pipe from blocking PCM reads.
        with tempfile.TemporaryFile() as errors:
            try:
                process = subprocess.Popen(
                    command, stdout=subprocess.PIPE, stderr=errors,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError as exc:
                raise RuntimeError(f"Could not start ffmpeg: {exc}") from exc
            try:
                offset = 0
                chunk = process.stdout.read(FRAME_SIZE * 2)
                samples = array("h", chunk)
                if sys.byteorder != "little":
                    samples.byteswap()
                while samples:
                    frame_start = offset / SAMPLE_RATE
                    if frame_start >= ctx.duration_sec:
                        # Drain normally so the decoder can exit without a broken pipe.
                        while process.stdout.read(65536):
                            pass
                        break
                    frame_end = min(ctx.duration_sec, (offset + len(samples)) / SAMPLE_RATE)
                    rms = math.sqrt(sum(sample * sample for sample in samples)
                                    / len(samples)) / 32768.0
                    ratio = snr = tonality = peak_frequency = 0.0
                    if rms > 0:
                        mean = sum(samples) / len(samples)
                        frame = [((samples[i] - mean) / 32768.0 if i < len(samples) else 0.0)
                                 * window[i] for i in range(FRAME_SIZE)]
                        total_energy = sum(sample * sample for sample in frame)
                        band_power = peak_power = strongest_group = 0.0
                        for group in groups:
                            group_power = 0.0
                            for frequency, coefficient in group:
                                power = _goertzel_power(frame, coefficient)
                                group_power += power
                                if power > peak_power:
                                    peak_power, peak_frequency = power, frequency
                            band_power += group_power
                            strongest_group = max(strongest_group, group_power)
                        background_power = sum(_goertzel_power(frame, coefficient)
                                               for _, coefficient in background_bins)
                        ratio = min(1.0, 2.0 * band_power
                                    / max(FRAME_SIZE * total_energy, 1e-12))
                        snr = 10.0 * math.log10((band_power + 1e-12)
                                                / (background_power + 1e-12))
                        tonality = strongest_group / max(band_power, 1e-12)
                    starts.append(frame_start)
                    ends.append(frame_end)
                    rms_values.append(rms)
                    ratios.append(ratio)
                    snrs.append(snr)
                    tonalities.append(tonality)
                    peak_freqs.append(peak_frequency)
                    if on_progress and offset // HOP_SIZE % 64 == 0:
                        on_progress(min(0.99, frame_end / ctx.duration_sec),
                                    f"Scanning audio at {frame_end:.2f}s")
                    if len(samples) < FRAME_SIZE:
                        break
                    chunk = process.stdout.read(HOP_SIZE * 2)
                    if not chunk:
                        break
                    following = array("h", chunk)
                    if sys.byteorder != "little":
                        following.byteswap()
                    samples = samples[HOP_SIZE:] + following
                    offset += HOP_SIZE
                returncode = process.wait()
                if returncode:
                    errors.seek(0)
                    detail = errors.read().decode("utf-8", errors="replace")[-4000:]
                    raise RuntimeError(f"ffmpeg exited with code {returncode}: {detail.strip()}")
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                process.stdout.close()
        return (starts, ends, rms_values, ratios, snrs, tonalities, peak_freqs)

    def _decode_features(self, features, values, *, explicit_floor):
        starts, ends, rms_values, ratios, snrs, tonalities, peak_freqs = features
        segments: list[tuple[WhistleCandidate, list[float]]] = []
        active: WhistleCandidate | None = None
        pitches: list[float] = []
        background_rms = deque(maxlen=96)
        adapt = values["adaptive_noise_floor"]
        min_rms = values["min_rms"]
        ratio_thr = values["whistle_ratio_threshold"]
        min_snr = values["min_snr_db"]
        min_tonality = values["min_tonality"]
        max_freq_jump = values["max_freq_jump_hz"]

        for frame_start, frame_end, rms, ratio, snr, tonality, peak_frequency in zip(
            starts, ends, rms_values, ratios, snrs, tonalities, peak_freqs,
        ):
            hit = None
            floor = min_rms
            noise_floor = 0.0
            if adapt:
                if background_rms:
                    noise_floor = sorted(background_rms)[(len(background_rms) - 1) // 4]
                background_rms.append(rms)
                if not explicit_floor:
                    # Lower the default threshold in quiet recordings without admitting PCM residue.
                    floor = min(floor, max(floor / 4, 2 * noise_floor))
            if rms >= floor and rms > 0 and ratio >= ratio_thr and snr >= min_snr and tonality >= min_tonality:
                hit = WhistleCandidate(
                    frame_start, frame_end - frame_start, ratio, peak_frequency,
                    {"whistle_ratio": ratio, "snr_db": snr, "rms": rms,
                     "band_hz": [2400, 4500], "group_spacing_hz": 175,
                     "segment_count": 1, "tonality": tonality,
                     "noise_floor_rms": noise_floor},
                )
            if active is not None and (hit is None or abs(peak_frequency - pitches[-1]) > max_freq_jump):
                segments.append((active, pitches))
                active, pitches = None, []
            if hit:
                pitches.append(peak_frequency)
                if active is None:
                    active = hit
                else:
                    active.duration_sec = frame_end - active.whistle_time_sec
                    if hit.confidence > active.confidence:
                        active.confidence = hit.confidence
                        active.peak_freq_hz = hit.peak_freq_hz
                        active.evidence = hit.evidence
        if active is not None:
            segments.append((active, pitches))

        merged: list[tuple[WhistleCandidate, list[float]]] = []
        for candidate, candidate_pitches in segments:
            if not values["min_duration_sec"] <= candidate.duration_sec <= values["max_duration_sec"]:
                continue
            previous, previous_pitches = merged[-1] if merged else (None, [])
            gap = (candidate.whistle_time_sec - previous.whistle_time_sec - previous.duration_sec
                   if previous else math.inf)
            if (gap < values["merge_gap_sec"] and
                    (gap >= -1e-9 or abs(previous_pitches[-1] - candidate_pitches[0]) <= max_freq_jump)):
                previous.duration_sec = (candidate.whistle_time_sec + candidate.duration_sec
                                         - previous.whistle_time_sec)
                count = previous.evidence["segment_count"] + 1
                if candidate.confidence > previous.confidence:
                    previous.confidence = candidate.confidence
                    previous.peak_freq_hz = candidate.peak_freq_hz
                    previous.evidence = dict(candidate.evidence)
                previous.evidence["segment_count"] = count
                previous_pitches.extend(candidate_pitches)
            else:
                merged.append((candidate, candidate_pitches))
        result = []
        for candidate, candidate_pitches in merged:
            if candidate.duration_sec <= values["max_duration_sec"]:
                candidate.evidence["freq_std_hz"] = pstdev(candidate_pitches)
                result.append(candidate)
        return result
