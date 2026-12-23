"""Manifest, match-level split, audio windows and timestamp supervision."""

import argparse
from bisect import bisect_left
import csv
from dataclasses import dataclass
import json
import math
from pathlib import Path
import random
import subprocess
import warnings

import numpy as np


@dataclass(frozen=True)
class Recording:
    match_id: str
    path: Path
    whistles: tuple[float, ...]
    hard_negatives: tuple[float, ...] = ()


@dataclass(frozen=True)
class Region:
    recording: Recording
    start: int
    stop: int


@dataclass(frozen=True)
class Window:
    recording: Recording
    start: int
    stop: int
    kind: str


def parse_time(value):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError(f"Invalid timestamp: {value!r}")
    if isinstance(value, str) and ":" in value:
        parts = value.strip().split(":")
        if len(parts) not in (2, 3) or any(not part.isdecimal() for part in parts[:-1]):
            raise ValueError(f"Invalid clock timestamp: {value!r}")
        seconds = float(parts[-1])
        if not 0 <= seconds < 60 or (len(parts) == 3 and int(parts[1]) >= 60):
            raise ValueError(f"Invalid clock timestamp: {value!r}")
        value = sum(int(part) * 60 ** power for power, part in enumerate(reversed(parts[:-1]), 1)) + seconds
    result = float(value)
    if not math.isfinite(result) or result < 0:
        raise ValueError(f"Invalid timestamp: {value!r}")
    return result


def read_points(path, columns):
    if path.suffix.lower() == ".json":
        rows = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(rows, list):
            raise ValueError(f"{path}: expected a JSON array")
    elif path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8-sig") as stream:
            reader = csv.DictReader(stream)
            if not any(key in (reader.fieldnames or []) for key in columns):
                raise ValueError(f"{path}: expected a column from {columns}")
            rows = list(reader)
    else:
        raise ValueError(f"{path}: expected a CSV or JSON annotation file")
    points = []
    for row in rows:
        if isinstance(row, dict):
            row = next((row[key] for key in columns if key in row), None)
        try:
            points.append(parse_time(row))
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
    return tuple(sorted(set(points)))


def read_manifest(path):
    path = Path(path).resolve()
    recordings, seen = [], set()
    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)
        if not {"match_id", "audio_path", "gt_whistles_path"} <= set(reader.fieldnames or []):
            raise ValueError("Manifest requires match_id, audio_path, gt_whistles_path")
        for line, row in enumerate(reader, 2):
            match_id, audio, ground_truth, hard = (
                (row.get(key) or "").strip() for key in
                ("match_id", "audio_path", "gt_whistles_path", "hard_negatives_path")
            )
            if not all((match_id, audio, ground_truth)):
                raise ValueError(f"Manifest line {line}: required value missing")
            media = (path.parent / audio).resolve()
            if not media.is_file() or media in seen:
                raise ValueError(f"Manifest line {line}: missing or duplicate media: {media}")
            seen.add(media)
            whistles = read_points(path.parent / ground_truth, ("whistle_time_sec", "time_sec"))
            negatives = read_points(path.parent / hard, ("hard_negative_time_sec", "time_sec")) if hard else ()
            recordings.append(Recording(match_id, media, whistles, negatives))
    if not recordings:
        raise ValueError("Manifest contains no recordings")
    return recordings


def split_recordings(recordings, sample_counts, *, sample_rate=16000, val_fraction=.25,
                     seed=42, allow_single_match_split=False, guard_sec=5.0):
    """Split before windowing. Region bounds are half-open sample indices."""
    if not 0 < val_fraction < 1 or guard_sec < 5 or not math.isfinite(guard_sec):
        raise ValueError("Require 0 < val_fraction < 1 and guard_sec >= 5")
    ids = sorted({row.match_id for row in recordings})
    if not ids:
        raise ValueError("At least one match is required")
    regions = []
    for row in recordings:
        count = sample_counts[row.path]
        if count <= 0 or any(t * sample_rate >= count for t in (*row.whistles, *row.hard_negatives)):
            raise ValueError(f"Empty audio or annotation outside decoded audio: {row.path}")
        regions.append(Region(row, 0, count))
    if len(ids) == 1:
        if not allow_single_match_split:
            raise ValueError("Need at least two matches. Use --allow-single-match-split for a temporal smoke test.")
        if len(regions) != 1:
            raise ValueError("Single-match temporal split requires one recording with a shared timeline.")
        region = regions[0]
        guard = math.ceil(guard_sec * sample_rate)
        boundary = round((region.stop - guard) * (1 - val_fraction))
        if not 0 < boundary < region.stop - guard:
            raise ValueError("Recording too short for a single-match split with guard band")
        warnings.warn("Single-match validation shares match conditions; use for smoke testing only.",
                      stacklevel=2)
        return ([Region(region.recording, 0, boundary)],
                [Region(region.recording, boundary + guard, region.stop)])
    random.Random(seed).shuffle(ids)
    number = max(1, min(len(ids) - 1, round(len(ids) * val_fraction)))
    val_ids = set(ids[:number])
    return ([r for r in regions if r.recording.match_id not in val_ids],
            [r for r in regions if r.recording.match_id in val_ids])


def window_targets(window, sample_rate, *, frame_count=None, frame_step_sec=.04, whistle_sec=.24):
    """One BC label for an onset inside the window, or BTC onset labels plus a padding mask."""
    start, stop = window.start / sample_rate, window.stop / sample_rate
    points = window.recording.whistles
    if frame_count is None:
        return np.float32(bisect_left(points, stop) > bisect_left(points, start)), np.bool_(True)
    offsets = np.arange(frame_count) * frame_step_sec
    valid = offsets < (window.stop - window.start) / sample_rate
    local = np.asarray(points[bisect_left(points, start):bisect_left(points, stop)]) - start
    # Points mark onsets; include the bin containing each onset.
    ends = offsets + frame_step_sec
    labels = ((offsets[:, None] < local + whistle_sec) &
              (ends[:, None] > local + 1e-9)).any(axis=1) & valid
    return labels.astype(np.float32), valid


def make_windows(regions, sample_rate, window_sec, hop_sec, *, training=False, seed=42,
                 random_negatives_per_positive=2, negative_guard_sec=.25):
    size, hop = round(sample_rate * window_sec), round(sample_rate * hop_sec)
    if not 0 < hop <= size or random_negatives_per_positive < 0 or negative_guard_sec < 0:
        raise ValueError("Require 0 < hop <= window and nonnegative negative sampling settings")
    selected, background = [], []
    positive_count = 0
    for region in regions:
        whistles, hard = region.recording.whistles, region.recording.hard_negatives
        for start in range(region.start, region.stop, hop):
            stop = min(start + size, region.stop)
            begin_sec, end_sec = start / sample_rate, stop / sample_rate
            left = bisect_left(whistles, begin_sec)
            if left < len(whistles) and whistles[left] < end_sec:
                kind = "positive"
                positive_count += 1
            elif training and bisect_left(whistles, end_sec + negative_guard_sec) > bisect_left(
                    whistles, begin_sec - negative_guard_sec):
                kind = None
            else:
                kind = "hard_negative" if bisect_left(hard, end_sec) > bisect_left(hard, begin_sec) else "background"
            if kind:
                window = Window(region.recording, start, stop, kind)
                (background if training and kind == "background" else selected).append(window)
            if stop == region.stop:
                break
    if training:
        count = min(len(background), math.ceil(positive_count * random_negatives_per_positive))
        selected.extend(random.Random(seed).sample(background, count))
    return selected


def decode_recordings(recordings, cache_dir, sample_rate):
    """Decode each source once to temporary PCM. Read windows via memmap."""
    audio = {}
    for index, row in enumerate(recordings):
        path = Path(cache_dir) / f"{index}.f32"
        with path.open("xb") as stream:
            result = subprocess.run(
                ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(row.path),
                 "-map", "0:a:0", "-ac", "1", "-ar", str(sample_rate), "-f", "f32le", "pipe:1"],
                stdout=stream, stderr=subprocess.PIPE, check=False,
            )
        if result.returncode or not path.stat().st_size or path.stat().st_size % 4:
            raise ValueError(f"Could not decode {row.path}: {result.stderr.decode(errors='replace').strip()}")
        audio[row.path] = np.memmap(path, dtype="<f4", mode="r")
    return audio


def main(argv=None):
    parser = argparse.ArgumentParser(description="Validate the manifest and annotation syntax")
    parser.add_argument("--manifest", required=True, type=Path)
    parser.add_argument("--allow-single-match-split", action="store_true")
    args = parser.parse_args(argv)
    try:
        rows = read_manifest(args.manifest)
        matches = len({row.match_id for row in rows})
        if matches < 2 and (not args.allow_single_match_split or len(rows) != 1):
            raise ValueError("Need two matches, or one recording with --allow-single-match-split")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Validated {len(rows)} recordings from {matches} matches")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
