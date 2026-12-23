"""Normalize source-relative search windows and translate local detections."""

from dataclasses import replace
import math

from .schemas import _validate_number


def normalize_search_windows(windows, duration_sec):
    if windows is None:
        return None
    if not isinstance(windows, (list, tuple)):
        raise ValueError("search_windows must be a list of (start_sec, end_sec) pairs")
    clipped = []
    for pair in windows:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError("search_windows must contain (start_sec, end_sec) pairs")
        start, end = pair
        _validate_number(start, "window start_sec", minimum=-math.inf)
        _validate_number(end, "window end_sec", minimum=-math.inf)
        if end <= start:
            raise ValueError("window end_sec must exceed start_sec")
        start, end = max(0., start), min(duration_sec, end)
        if start < end:
            clipped.append((start, end))
    merged = []
    for start, end in sorted(clipped):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def seek_args(window):
    return ["-ss", f"{window[0]:.9f}", "-to", f"{window[1]:.9f}"] if window is not None else []


def scan_audio_windows(ctx, windows, scan, on_progress):
    if windows is None:
        return scan(ctx, None, on_progress)
    result = []
    total = sum(end - start for start, end in windows)
    checked = 0.
    for start, end in windows:
        span = end - start

        def progress(fraction, message):
            if on_progress:
                on_progress(min(1., (checked + span * fraction) / total), message)

        for candidate in scan(replace(ctx, duration_sec=span), (start, end), progress if on_progress else None):
            evidence = dict(candidate.evidence)
            for key in ("segment_start_sec", "segment_end_sec"):
                if key in evidence:
                    evidence[key] += start
            result.append(replace(candidate, whistle_time_sec=candidate.whistle_time_sec + start,
                                  evidence=evidence))
        checked += span
    if not windows and on_progress:
        on_progress(1., "No audio search windows")
    return result
