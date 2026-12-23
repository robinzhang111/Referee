"""Model-independent whistle benchmark; Python 3.11+ stdlib and existing plugins.

Run with --help for CLI options. FFprobe measures duration; the baseline also
requires FFmpeg. External workers use the existing stdin/stdout JSON protocol.
"""

import argparse
from bisect import bisect_left, bisect_right
from collections.abc import Sequence
import csv
import json
import math
import os
from pathlib import Path
import shlex
import statistics
import sys
import time

# Direct script execution must work without installing the application package.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.detectors import (
    DetectorInfo, DetectorRegistry, MediaContext, SubprocessWhistleDetector,
    default_registry,
)
from backend.app.media.probe import probe_media


def parse_time(value) -> float:
    """Read finite nonnegative seconds or MM:SS.s; reject boolean timestamps."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError(f"Invalid timestamp: {value!r}")
    if isinstance(value, str) and ":" in value:
        parts = value.strip().split(":")
        if len(parts) != 2 or not parts[0].isdecimal():
            raise ValueError(f"Invalid MM:SS.s timestamp: {value!r}")
        seconds = float(parts[1])
        if not 0 <= seconds < 60:
            raise ValueError(f"Invalid MM:SS.s timestamp: {value!r}")
        value = int(parts[0]) * 60 + seconds
    result = float(value)
    if not math.isfinite(result) or result < 0:
        raise ValueError(f"Invalid timestamp: {value!r}")
    return result


def load_ground_truth(path: Path) -> list[float]:
    path = Path(path)
    with path.open(encoding="utf-8-sig", newline="") as source:
        if path.suffix.lower() == ".json":
            rows = json.load(source)
            if not isinstance(rows, list):
                raise ValueError("Ground-truth JSON must be a list")
            values = []
            for row in rows:
                if isinstance(row, dict):
                    if "time_sec" not in row:
                        raise ValueError("Ground-truth object requires time_sec")
                    row = row["time_sec"]
                values.append(parse_time(row))
        elif path.suffix.lower() == ".csv":
            reader = csv.DictReader(source)
            column = next((name for name in ("time_sec", "whistle_time_sec")
                           if name in (reader.fieldnames or [])), None)
            if column is None:
                raise ValueError("Ground-truth CSV requires time_sec or whistle_time_sec")
            values = [parse_time(row[column]) for row in reader]
        else:
            raise ValueError("Ground truth must be a .json or .csv file")
    return sorted(values)


def compute_metrics(ground_truth: list[float], predictions: list[float],
                    duration_sec: float, tolerance: float = 0.25,
                    elapsed_sec: float = 0.0) -> dict:
    """Greedily take the globally closest remaining pair, including the boundary.

    Ties use chronological GT then prediction indices; duplicate times remain
    separate events. This greedy rule does not maximize TP in crowded clusters.
    """
    duration_sec = parse_time(duration_sec)
    tolerance = parse_time(tolerance)
    elapsed_sec = parse_time(elapsed_sec)
    if duration_sec == 0:
        raise ValueError("Media duration_sec must be positive")
    gt = sorted(parse_time(value) for value in ground_truth)
    pred = sorted(parse_time(value) for value in predictions)
    if any(value > duration_sec for value in gt + pred):
        raise ValueError("Timestamp exceeds media duration_sec")
    edges = []
    for pred_index, value in enumerate(pred):
        for gt_index in range(bisect_left(gt, value - tolerance),
                              bisect_right(gt, value + tolerance)):
            error = abs(gt[gt_index] - value)
            if error <= tolerance:
                edges.append((error, gt_index, pred_index))
    used_gt, used_pred, matched = set(), set(), []
    for error, gt_index, pred_index in sorted(edges):
        if gt_index not in used_gt and pred_index not in used_pred:
            used_gt.add(gt_index)
            used_pred.add(pred_index)
            matched.append({"gt_time_sec": gt[gt_index],
                            "pred_time_sec": pred[pred_index],
                            "abs_error_sec": error})
    matched.sort(key=lambda pair: (pair["gt_time_sec"], pair["pred_time_sec"]))
    false_positives = [value for i, value in enumerate(pred) if i not in used_pred]
    false_negatives = [value for i, value in enumerate(gt) if i not in used_gt]
    tp, fp, fn = len(matched), len(false_positives), len(false_negatives)
    precision = tp / len(pred) if pred else 0.0
    recall = tp / len(gt) if gt else 0.0
    errors = [pair["abs_error_sec"] for pair in matched]
    return {
        "tp": tp, "fp": fp, "fn": fn, "gt_count": len(gt), "pred_count": len(pred),
        "precision": precision, "recall": recall,
        "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        "fp_per_hour": fp * 3600 / duration_sec,
        "mean_abs_error_sec": statistics.mean(errors) if errors else None,
        "median_abs_error_sec": statistics.median(errors) if errors else None,
        "elapsed_sec": elapsed_sec, "rtf": elapsed_sec / duration_sec,
        "matched_pairs": matched, "false_positives": false_positives,
        "false_negatives": false_negatives,
    }


def split_command(command: str) -> list[str]:
    """Parse argv without a shell, preserving native Windows paths and quotes."""
    if not command.strip():
        raise ValueError("External command must not be empty")
    if os.name != "nt":
        return shlex.split(command)
    import ctypes
    from ctypes import wintypes

    parse = ctypes.WinDLL("shell32", use_last_error=True).CommandLineToArgvW
    parse.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_int)]
    parse.restype = ctypes.POINTER(wintypes.LPWSTR)
    free = ctypes.WinDLL("kernel32", use_last_error=True).LocalFree
    free.argtypes = [ctypes.c_void_p]
    free.restype = ctypes.c_void_p
    count = ctypes.c_int()
    arguments = parse(command.strip(), ctypes.byref(count))
    if not arguments:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return arguments[:count.value]
    finally:
        free(ctypes.cast(arguments, ctypes.c_void_p))


def run_benchmark(media: Path, ground_truth: Path, detector_names: list[str],
                  tolerance: float = 0.25, params: dict | None = None,
                  subprocess_commands: Sequence[str] = ()) -> dict:
    media, ground_truth = Path(media).resolve(), Path(ground_truth).resolve()
    if not media.is_file() or not ground_truth.is_file():
        raise ValueError("Media and ground truth must both be existing files")
    tolerance = parse_time(tolerance)
    params = {} if params is None else params
    if not isinstance(params, dict) or any(not isinstance(value, dict) for value in params.values()):
        raise ValueError("--params-json must map detector names to parameter objects")
    json.dumps(params, allow_nan=False)
    registry = DetectorRegistry()
    for info in default_registry.list():
        registry.register(default_registry.get(info.name))
    commands = {}
    for specification in subprocess_commands:
        name, separator, command = specification.partition("=")
        name = name.strip()
        if not separator or not name:
            raise ValueError("--subprocess-cmd requires NAME=COMMAND")
        commands[name] = split_command(command)
        registry.register(SubprocessWhistleDetector(
            commands[name], info=DetectorInfo(name, "unversioned", "whistle", "External command"),
        ))
    names = list(dict.fromkeys([*detector_names, *commands]))
    if not names:
        raise ValueError("Select at least one whistle detector")
    if params.keys() - set(names):
        raise ValueError(f"Parameters for unselected detectors: {sorted(params.keys() - set(names))}")
    selected = []
    for name in names:
        try:
            detector = registry.get(name, "whistle")
        except KeyError as exc:
            raise ValueError(f"Unknown whistle detector: {name}") from exc
        overrides = dict(params.get(name, {}))
        if name == "baseline_narrowband" and "ratio_threshold" in overrides:
            if "whistle_ratio_threshold" in overrides:
                raise ValueError("Use only one of ratio_threshold and whistle_ratio_threshold")
            overrides["whistle_ratio_threshold"] = overrides.pop("ratio_threshold")
        selected.append((name, detector, detector.info.default_params | overrides))
    gt = load_ground_truth(ground_truth)
    metadata = probe_media(media)
    if metadata.duration_sec is None:
        raise ValueError("Media duration_sec is unknown")
    # Validate duration and GT before spending time on any detector.
    compute_metrics(gt, [], metadata.duration_sec, tolerance)
    ctx = MediaContext(media, metadata.duration_sec, metadata.fps, metadata.has_audio)
    report = {"media_path": str(media), "ground_truth_path": str(ground_truth),
              "duration_sec": ctx.duration_sec, "tolerance_sec": tolerance,
              "matching": "greedy_nearest_neighbor", "detectors": {}}
    for name, detector, values in selected:
        started = time.perf_counter()
        candidates = detector.detect(ctx, values)
        elapsed = time.perf_counter() - started
        metrics = compute_metrics(gt, [item.whistle_time_sec for item in candidates],
                                  ctx.duration_sec, tolerance, elapsed)
        report["detectors"][name] = {
            "version": detector.info.version, "params": values,
            "command": commands.get(name), **metrics,
        }
    return report


def render_markdown(report: dict) -> str:
    def cell(value):
        if value is None:
            return "—"
        if isinstance(value, float):
            return f"{value:.6f}"
        return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ").replace("\r", " ")

    lines = ["# Whistle detection benchmark", "",
             f"Media: {cell(report['media_path'])}", "",
             f"Ground truth: {cell(report['ground_truth_path'])}", "",
             f"Duration: {report['duration_sec']} s; tolerance: {report['tolerance_sec']} s.", "",
             "Matching: global greedy nearest neighbor, one-to-one; inclusive tolerance.",
             "Timing: detect() only, including decoding/worker startup; probe and matching excluded.",
             "No TP: timing-error statistics are null (—), not zero.", ""]
    groups = [
        ("tp", "fp", "fn", "gt_count", "pred_count", "precision", "recall", "f1"),
        ("fp_per_hour", "mean_abs_error_sec", "median_abs_error_sec", "elapsed_sec", "rtf"),
    ]
    for fields in groups:
        lines.extend(["| detector | " + " | ".join(fields) + " |",
                      "| --- | " + " | ".join("---" for _ in fields) + " |"])
        for name, result in report["detectors"].items():
            lines.append("| " + " | ".join(cell(value) for value in
                         [name, *(result[field] for field in fields)]) + " |")
        lines.append("")
    for name, result in report["detectors"].items():
        lines.extend([f"## {cell(name)}", "", f"Version: {cell(result['version'])}", "",
                      "Effective params: " + cell(json.dumps(result["params"], ensure_ascii=False)), ""])
        if result["command"] is not None:
            lines.extend(["Command argv: " + cell(json.dumps(result["command"], ensure_ascii=False)), ""])
        lines.extend(["| gt_time_sec | pred_time_sec | abs_error_sec |", "| --- | --- | --- |"])
        for pair in result["matched_pairs"]:
            lines.append("| " + " | ".join(cell(pair[key]) for key in
                         ("gt_time_sec", "pred_time_sec", "abs_error_sec")) + " |")
        for key in ("false_positives", "false_negatives"):
            lines.extend(["", f"{key} (seconds): {json.dumps(result[key])}"])
        lines.append("")
    return "\n".join(lines)


def validate_outputs(inputs: list[Path], outputs: list[Path]) -> None:
    paths = [path.resolve() for path in inputs]
    for output in outputs:
        output = output.resolve()
        if any(output == path or (output.exists() and path.exists() and output.samefile(path))
               for path in paths):
            raise ValueError("Report paths must be distinct and must not overwrite inputs")
        paths.append(output)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media", required=True, type=Path)
    parser.add_argument("--ground-truth", required=True, type=Path)
    parser.add_argument("--detectors", nargs="+", default=["baseline_narrowband"])
    parser.add_argument("--tolerance", type=float, default=0.25)
    parser.add_argument("--params-json", default="{}", help="JSON object keyed by detector name")
    parser.add_argument("--subprocess-cmd", action="append", default=[], metavar="NAME=COMMAND",
                        help="Register and evaluate an external worker; repeat for multiple workers")
    parser.add_argument("--output-md", type=Path)
    parser.add_argument("--output-json", type=Path)
    args = parser.parse_args(argv)
    try:
        validate_outputs([args.media, args.ground_truth],
                         [path for path in (args.output_md, args.output_json) if path is not None])
        report = run_benchmark(args.media, args.ground_truth, args.detectors, args.tolerance,
                               json.loads(args.params_json), args.subprocess_cmd)
        markdown = render_markdown(report)
        encoded = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
        if args.output_md is not None:
            args.output_md.write_text(markdown, encoding="utf-8")
        if args.output_json is not None:
            args.output_json.write_text(encoded, encoding="utf-8")
    except (ValueError, OSError, RuntimeError, OverflowError) as exc:
        parser.error(str(exc))
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
