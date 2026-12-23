"""Tune ONNX whistle thresholds using one cached probability scan."""

import argparse
from copy import copy
from itertools import product
import json
from pathlib import Path
import sys
from time import perf_counter
from types import FunctionType, MethodType

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.detectors import MediaContext, default_registry
from backend.app.detectors.onnx_audio import hysteresis_candidates, validate_hysteresis
from backend.app.media.probe import probe_media
from scripts.benchmark_whistle import compute_metrics, load_ground_truth, validate_outputs

DETECTORS = ("onnx_frame_mn10", "onnx_ced_tiny")
GRIDS = {
    "onset_thresholds": (.15, .25, .35, .45, .55, .65, .75),
    "offset_ratios": (.4, .6),
    "min_durations": (.08, .12, .18),
    "merge_gaps": (.25, .35),
}
TUNED_KEYS = ("onset_threshold", "offset_threshold", "min_duration_sec", "merge_gap_sec")


def capture_probability_curve(detector, ctx, params):
    """Intercept the scan's final decoder on a private detector copy."""
    curves = []

    def capture(times, probabilities, duration_sec, *, sample_step_sec, **_):
        curves.append((times, probabilities, duration_sec, sample_step_sec))
        return []

    scanner = copy(detector)
    scan = scanner._scan.__func__
    # The production scan resolves its decoder from globals. Bind a private
    # copy of that function so the registry and other calls retain their decoder.
    instrumented = FunctionType(scan.__code__, scan.__globals__ | {"hysteresis_candidates": capture},
                                scan.__name__, scan.__defaults__, scan.__closure__)
    scanner._scan = MethodType(instrumented, scanner)
    scanner.detect(ctx, params)
    if len(curves) != 1 or not len(curves[0][0]):
        raise RuntimeError(f"Expected one nonempty probability curve, captured {len(curves)}")
    return curves[0]


def tune(detector, ctx, truth, grids, tolerance=.25, params=None):
    import numpy as np

    params = dict(params or {})
    defaults = detector.info.default_params
    unsupported = params.keys() - (defaults.keys() - {*TUNED_KEYS, "search_windows"})
    if unsupported:
        raise ValueError(f"Parameters must be fixed detector overrides: {sorted(unsupported)}")
    max_duration = params.get("max_duration_sec", defaults["max_duration_sec"])
    combinations = []
    for onset, ratio, minimum, gap in product(*(grids[key] for key in GRIDS)):
        if not 0 < ratio <= 1:
            raise ValueError("Offset ratios must be in (0, 1]")
        values = dict(zip(TUNED_KEYS, (onset, onset * ratio, minimum, gap)))
        validate_hysteresis(**values, max_duration_sec=max_duration)
        combinations.append(values)
    if not combinations:
        raise ValueError("Each grid must contain at least one value")
    compute_metrics(truth, [], ctx.duration_sec, tolerance)

    started = perf_counter()
    times, probs, duration, step = capture_probability_curve(detector, ctx, params | combinations[0])
    inference_sec = perf_counter() - started
    started = perf_counter()
    times = np.asarray(times, dtype=np.float64)
    probs = np.asarray(probs, dtype=np.float64)
    if (times.ndim != 1 or probs.shape != times.shape or not np.isfinite(times).all()
            or times[0] < 0 or times[-1] > duration or (np.diff(times) <= 0).any()
            or not ((0 <= probs) & (probs <= 1)).all()):
        raise ValueError("Invalid probability curve")
    previous = None
    metrics_by_times = {}
    rows = []
    for values in combinations:
        onset, offset = (values[key] for key in TUNED_KEYS[:2])
        if previous != (onset, offset):
            # Only threshold-band transitions can move a boundary. Keep the
            # final sample for the decoder's tail rule. Scores are unused.
            bands = (probs >= offset).astype(np.uint8) + (probs >= onset)
            keep = np.r_[True, bands[1:] != bands[:-1]]
            keep[-1] = True
            sample_times, sample_probs = times[keep], probs[keep]
            previous = (onset, offset)
        hits = hysteresis_candidates(sample_times, sample_probs, duration, **values,
                                     max_duration_sec=max_duration, sample_step_sec=step)
        prediction = tuple(hit.whistle_time_sec for hit in hits)
        if prediction not in metrics_by_times:
            metrics_by_times[prediction] = compute_metrics(truth, prediction, duration, tolerance)
        metrics = metrics_by_times[prediction]
        rows.append({"params_json": {detector.info.name: params | values},
                     **{key: metrics[key] for key in
                        ("f1", "fp_per_hour", "mean_abs_error_sec", "tp", "fp", "fn")}})

    def rank(row):
        mae = row["mean_abs_error_sec"]
        return -row["f1"], row["fp_per_hour"], float("inf") if mae is None else mae

    rows.sort(key=rank)
    return {"detector": detector.info.name, "duration_sec": duration, "tolerance_sec": tolerance,
            "probability_samples": len(times), "inference_passes": 1, "inference_sec": inference_sec,
            "grid_combinations": len(rows), "grid_elapsed_ms": (perf_counter() - started) * 1000,
            "top_5": rows[:5]}


def render_markdown(report):
    lines = [
        f"# Whistle threshold tuning — {report['detector']}",
        "",
        f"One inference scan ({report['inference_sec']:.3f} s, {report['probability_samples']} samples). "
        f"{report['grid_combinations']} grid combinations in {report['grid_elapsed_ms']:.2f} ms.",
        "",
        "| Rank | F1 | FP/hour | Mean absolute error (s) |",
        "| ---: | ---: | ---: | ---: |",
    ]
    for index, row in enumerate(report["top_5"], 1):
        mae = row["mean_abs_error_sec"]
        error = "—" if mae is None else f"{mae:.4f}"
        lines.append(f"| {index} | {row['f1']:.4f} | {row['fp_per_hour']:.4f} | {error} |")
    lines.extend(("", "JSON for benchmark_whistle.py --params-json"))
    for index, row in enumerate(report["top_5"], 1):
        lines.extend(("", f"### Rank {index}", "", "\x60\x60\x60json",
                      json.dumps(row["params_json"], ensure_ascii=False, allow_nan=False), "\x60\x60\x60"))
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media", required=True, type=Path)
    parser.add_argument("--ground-truth", required=True, type=Path)
    parser.add_argument("--detector", required=True, choices=DETECTORS)
    parser.add_argument("--tolerance", type=float, default=.25)
    for name, defaults in GRIDS.items():
        parser.add_argument("--" + name.replace("_", "-"), default=",".join(map(str, defaults)),
                            help="Comma-separated grid values (default: %(default)s)")
    parser.add_argument("--params-json", default="{}", help="Fixed parameter object for the selected detector")
    parser.add_argument("--output-md", type=Path)
    parser.add_argument("--output-json", type=Path)
    args = parser.parse_args(argv)
    try:
        detector = default_registry.get(args.detector, "whistle")
        params = json.loads(args.params_json)
        if not isinstance(params, dict):
            raise ValueError("--params-json must be an object of fixed parameters")
        json.dumps(params, allow_nan=False)
        model = detector.model_path(params)
        validate_outputs([args.media, args.ground_truth, model, model.with_suffix(".meta.json")],
                         [path for path in (args.output_md, args.output_json) if path is not None])
        grids = {name: [float(value) for value in getattr(args, name).split(",")] for name in GRIDS}
        truth = load_ground_truth(args.ground_truth)
        media = args.media.resolve()
        probe = probe_media(media)
        if not probe.has_audio or probe.duration_sec is None:
            raise ValueError("Media must have audio and a known duration")
        ctx = MediaContext(media, probe.duration_sec, probe.fps, probe.has_audio)
        report = tune(detector, ctx, truth, grids, args.tolerance, params)
        report.update(media_path=str(media), ground_truth_path=str(args.ground_truth.resolve()))
        markdown = render_markdown(report)
        if args.output_md:
            args.output_md.write_text(markdown, encoding="utf-8")
        if args.output_json:
            args.output_json.write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    except (ImportError, TypeError, ValueError, OSError, RuntimeError, OverflowError) as exc:
        parser.error(str(exc))
    print(markdown, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
