"""Benchmark registered possession detectors at identical annotated whistle times."""

import argparse
import csv
import json
from pathlib import Path
from statistics import mean, median
import sys
from time import perf_counter

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.app.detectors import MediaContext, default_registry
from backend.app.detectors.pipeline import build_manual_event
from backend.app.media.probe import probe_media
from scripts.benchmark_whistle import parse_time, validate_outputs

FIELDS = ("whistle_time_sec", "possession_start_sec")


def load_ground_truth(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        if Path(path).suffix.lower() == ".csv":
            reader = csv.DictReader(stream)
            if not set(FIELDS) <= set(reader.fieldnames or ()):
                raise ValueError("CSV requires whistle_time_sec and possession_start_sec")
            rows = list(reader)
        elif Path(path).suffix.lower() == ".json":
            rows = json.load(stream)
        else:
            raise ValueError("Ground truth must be CSV or JSON")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Ground truth must contain at least one event")
    events = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or not set(FIELDS) <= row.keys() or None in row:
            raise ValueError(f"Event {i} requires both timestamp fields")
        whistle = parse_time(row[FIELDS[0]])
        start = row[FIELDS[1]]
        if isinstance(start, str) and not start.strip():
            start = None
        if start is not None:
            start = parse_time(start)
            if start >= whistle:
                raise ValueError(f"Event {i}: possession start must precede the whistle")
        events.append((whistle, start))
    return events


def error_metrics(errors):
    count = len(errors)
    return dict(mae_sec=mean(errors) if count else None,
                median_abs_error_sec=median(errors) if count else None,
                within_1_5s_rate=sum(e <= 1.5 for e in errors) / count if count else None,
                within_3_0s_rate=sum(e <= 3 for e in errors) / count if count else None)


def run_benchmark(media, ground_truth, detectors, pre_roll=12., post_roll=3., params=None):
    media = Path(media).resolve()
    pre_roll, post_roll = parse_time(pre_roll), parse_time(post_roll)
    names = list(dict.fromkeys(detectors))
    params = {} if params is None else params
    if (not names or not isinstance(params, dict) or params.keys() - set(names)
            or any(not isinstance(value, dict) for value in params.values())):
        raise ValueError("Select possession detectors and pass per-detector parameter objects")
    try:
        selected = {name: default_registry.get(name, "possession") for name in names}
    except KeyError as exc:
        raise ValueError(f"Unknown possession detector: {exc}") from exc
    labels = load_ground_truth(ground_truth)
    metadata = probe_media(media)
    if not metadata.has_video or not metadata.duration_sec or metadata.duration_sec <= 0:
        raise ValueError("Media must be a video with positive known duration")
    if any(whistle > metadata.duration_sec for whistle, _ in labels):
        raise ValueError("Whistle timestamp exceeds video duration")
    context = MediaContext(media, metadata.duration_sec, fps=metadata.fps, has_audio=metadata.has_audio)
    report = {"media": str(media), "duration_sec": metadata.duration_sec, "pre_roll_sec": pre_roll,
              "post_roll_sec": post_roll, "detectors": {}}
    for name, detector in selected.items():
        rows = []
        options = params.get(name, {})
        if name == "fallback_window":
            options = options | {"pre_roll_sec": pre_roll}
        for whistle, start in labels:
            began = perf_counter()
            suggestion = detector.detect(context, whistle, options)
            elapsed = perf_counter() - began
            # Match production's range checks and fallback for unknown/invalid AI.
            if suggestion is not None and suggestion.start_source != "ai_possession":
                suggestion = None
            event = build_manual_event(whistle, context.duration_sec, pre_roll, post_roll, suggestion)
            predicted = event.suggested_start_sec
            rows.append(dict(whistle_time_sec=whistle, gt_start_sec=start, pred_start_sec=predicted,
                             start_source=event.start_source,
                             abs_error_sec=None if start is None else abs(start - predicted),
                             elapsed_sec=elapsed))
        ai = [row for row in rows if row["start_source"] == "ai_possession"]
        errors = [row["abs_error_sec"] for row in rows if row["abs_error_sec"] is not None]
        ai_errors = [row["abs_error_sec"] for row in ai if row["abs_error_sec"] is not None]
        report["detectors"][name] = dict(
            total_events=len(rows), evaluable_events=len(errors),
            ai_coverage_rate=len(ai) / len(rows), fallback_rate=(len(rows) - len(ai)) / len(rows),
            ai_only=error_metrics(ai_errors), all=error_metrics(errors), events=rows,
            avg_elapsed_sec_per_event=mean(row["elapsed_sec"] for row in rows))
    return report


def render_markdown(report):
    def cell(value):
        if value is None:
            return "—"
        return f"{value:.6g}" if isinstance(value, float) else str(value)

    lines = ["# Possession start benchmark", "",
             "Coverage uses every whistle. Errors use events with a known human start.", ""]
    for name, result in report["detectors"].items():
        lines.extend([f"## {name}", ""])
        for key in ("total_events", "evaluable_events", "ai_coverage_rate", "fallback_rate",
                    "avg_elapsed_sec_per_event"):
            lines.append(f"- {key}: {cell(result[key])}")
        lines.append("")
        for groups in (("ai_only", "all"), ("events",)):
            rows = ([{"subset": key} | result[key] for key in groups] if groups[0] != "events"
                    else result["events"])
            columns = list(rows[0])
            lines.extend(["| " + " | ".join(columns) + " |",
                          "| " + " | ".join(["---"] * len(columns)) + " |"])
            lines.extend("| " + " | ".join(cell(row[key]) for key in columns) + " |" for row in rows)
            lines.append("")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--media", type=Path, required=True)
    parser.add_argument("--ground-truth", type=Path, required=True)
    parser.add_argument("--detectors", nargs="+", default=["fallback_window", "video_motion_start"])
    parser.add_argument("--pre-roll", type=float, default=12.)
    parser.add_argument("--post-roll", type=float, default=3.)
    parser.add_argument("--params-json", default="{}", help="Optional parameter object keyed by detector name")
    parser.add_argument("--output-md", type=Path)
    parser.add_argument("--output-json", type=Path)
    args = parser.parse_args(argv)
    try:
        params = json.loads(args.params_json)
        outputs = [path for path in (args.output_md, args.output_json) if path is not None]
        inputs = [args.media, args.ground_truth]
        for values in params.values() if isinstance(params, dict) else ():
            if isinstance(values, dict):
                for key in ("model_path", "wasb_model_path"):
                    if isinstance(values.get(key), str) and values[key]:
                        model = Path(values[key])
                        inputs.extend((model, model.with_suffix(".meta.json")))
        validate_outputs(inputs, outputs)
        report = run_benchmark(args.media, args.ground_truth, args.detectors,
                               args.pre_roll, args.post_roll, params)
        markdown = render_markdown(report)
        if args.output_md:
            args.output_md.write_text(markdown, encoding="utf-8")
        if args.output_json:
            args.output_json.write_text(json.dumps(report, indent=2, ensure_ascii=False,
                                                   allow_nan=False) + "\n", encoding="utf-8")
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
    print(markdown)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
