"""Cache one frame stream per SNR and score all event thresholds."""
import argparse
import csv
import json
from pathlib import Path
from time import perf_counter

import numpy as np
import onnxruntime as ort

from .mel_frontend import compute_log_mel, to_b1ft
from .noise_mixer import RATE, SNR_LEVELS, mix_at_snr, read_audio


def sigmoid(logits):
    return np.exp(-np.logaddexp(0., -logits))


def session(path):
    options = ort.SessionOptions()
    options.intra_op_num_threads = 1
    return ort.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])


def infer_audio(model, pcm, meta=None, chunk_sec=10., overlap_sec=1.):
    meta = meta or {}
    tensor, = model.get_inputs()
    kind = meta.get("input_kind", "waveform" if len(tensor.shape) == 2 else "log_mel")
    step = meta.get("frame_step_sec", 0.04)
    size, overlap = round(chunk_sec * RATE), round(overlap_sec * RATE)
    if not len(pcm) or not 0 <= overlap < size or kind not in ("waveform", "log_mel"):
        raise ValueError("Invalid audio, chunk overlap or input kind")
    times, probs = [], []
    start = perf_counter()
    for i in range(0, len(pcm), size - overlap):
        block = pcm[i:i + size]
        x = np.pad(block, (0, size - len(block))).astype(np.float32)
        data = x[None] if kind == "waveform" else to_b1ft(compute_log_mel(x))
        logits, = model.run(["logits"], {tensor.name: data})
        t = i / RATE + np.arange(logits.size) * step
        # Split the overlap at its midpoint. Drop frames contributed by tail padding.
        last = i + size >= len(pcm)
        lo = i + (overlap / 2 if i else 0)
        hi = len(pcm) if last else i + size - overlap / 2
        keep = (t >= lo / RATE) & (t < hi / RATE)
        times.append(t[keep])
        probs.append(sigmoid(logits.ravel()[keep]))
        if last:
            break
    return np.concatenate(times), np.concatenate(probs), perf_counter() - start


def decode_hysteresis(times_sec, probs, onset_threshold, offset_ratio=0.5,
                      min_duration_sec=0.12, max_duration_sec=3., merge_gap_sec=0.35,
                      frame_step_sec=0.04):
    events = []
    start = None
    for i, p in enumerate(probs):
        if start is None and p >= onset_threshold:
            start = i
        if start is None or (p >= onset_threshold * offset_ratio and i + 1 < len(probs)):
            continue
        end = i + int(p >= onset_threshold * offset_ratio)
        left, right = float(times_sec[start]), float(times_sec[end - 1]) + frame_step_sec
        peak = start + int(np.argmax(probs[start:end]))
        if events and left - events[-1]["end_sec"] <= merge_gap_sec + 1e-12:
            event = events[-1]
            event["end_sec"] = right
            if probs[peak] > event["peak_prob"]:
                event.update(time_sec=float(times_sec[peak]), peak_prob=float(probs[peak]))
        else:
            events.append(dict(start_sec=left, end_sec=right, time_sec=float(times_sec[peak]),
                               peak_prob=float(probs[peak])))
        start = None
    return [e for e in events if min_duration_sec - 1e-12 <=
            e["end_sec"] - e["start_sec"] <= max_duration_sec + 1e-12]


def match_events(gt_times, pred_times, duration_sec, tolerance_sec=0.25):
    if duration_sec <= 0 or tolerance_sec < 0:
        raise ValueError("Expected positive duration and nonnegative tolerance")
    gt, pred = len(gt_times), len(pred_times)
    pairs = sorted((abs(g - p), i, j) for i, g in enumerate(gt_times)
                   for j, p in enumerate(pred_times) if abs(g - p) <= tolerance_sec + 1e-12)
    used_gt, used_pred, errors = set(), set(), []
    for distance, i, j in pairs:
        if i not in used_gt and j not in used_pred:
            used_gt.add(i)
            used_pred.add(j)
            errors.append(float(distance))
    tp = len(errors)
    return dict(tp=tp, fp=pred - tp, fn=gt - tp, gt_count=gt, pred_count=pred,
                precision=tp / max(pred, 1), recall=tp / max(gt, 1), f1=2 * tp / max(gt + pred, 1),
                fa_per_hour=(pred - tp) * 3600 / duration_sec,
                mean_abs_error_sec=float(np.mean(errors)) if errors else None,
                median_abs_error_sec=float(np.median(errors)) if errors else None,
                false_positives=[float(t) for j, t in enumerate(pred_times) if j not in used_pred])


def sweep_thresholds(times_sec, probs, gt_times, duration_sec, thresholds=None, *,
                     offset_ratio=0.5, tolerance_sec=0.25, target_fa_per_hour=2., **decode_options):
    curve = []
    for onset in thresholds if thresholds is not None else [i / 20 for i in range(1, 20)]:
        events = decode_hysteresis(times_sec, probs, onset, offset_ratio, **decode_options)
        metrics = match_events(gt_times, [e["time_sec"] for e in events], duration_sec, tolerance_sec)
        unmatched = set(metrics["false_positives"])
        metrics["false_positives"] = [e for e in events if e["time_sec"] in unmatched]
        curve.append(dict(onset_threshold=onset, offset_threshold=onset * offset_ratio, **metrics))
    best = max(curve, key=lambda p: (p["f1"], -p["fp"]))
    feasible = [p for p in curve if p["fa_per_hour"] <= target_fa_per_hour]
    recommended = max(feasible, key=lambda p: (p["recall"], -p["fp"]), default=None)
    return dict(curve=curve, best_f1=best, best_recall_at_target_fa=recommended,
                false_positives=(recommended or best)["false_positives"])


def read_gt(path):
    with path.open(encoding="utf-8-sig", newline="") as f:
        if path.suffix.lower() == ".json":
            rows = json.load(f)
            if isinstance(rows, dict):
                rows = rows["events"]
        else:
            rows = list(csv.DictReader(f))
    times = []
    for row in rows:
        value = row.get("time_sec", row.get("whistle_time_sec")) if isinstance(row, dict) else row
        t = 0.
        for field in str(value).split(":"):
            t = t * 60 + float(field)
        if t < 0 or not np.isfinite(t):
            raise ValueError("Invalid ground truth timestamp")
        times.append(t)
    return sorted(times)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("model-path", "audio", "ground-truth", "output-dir"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--meta-path", type=Path)
    parser.add_argument("--noise-audio", type=Path)
    parser.add_argument("--snr-levels", nargs="+", type=float, default=SNR_LEVELS)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--tolerance", type=float, default=0.25)
    parser.add_argument("--target-fa-per-hour", type=float, default=2.)
    args = parser.parse_args()
    meta_path = args.meta_path or args.model_path.with_suffix(".meta.json")
    meta = json.loads(meta_path.read_text("utf8")) if args.meta_path or meta_path.exists() else {}
    model = session(args.model_path)
    clean, gt = read_audio(args.audio), read_gt(args.ground_truth)
    duration = len(clean) / RATE
    if any(t >= duration for t in gt):
        parser.error("Ground truth outside audio")
    noise = read_audio(args.noise_audio) if args.noise_audio else None
    results = {}
    report = dict(schema_version="1.0", model=str(args.model_path), audio=str(args.audio),
                  duration_sec=duration, seed=args.seed, tolerance_sec=args.tolerance,
                  noise_audio=str(args.noise_audio) if noise is not None else None,
                  target_fa_per_hour=args.target_fa_per_hour, results=results)
    lines = ["# Recall vs. FA/h", "", "|SNR dB|Point|Onset|Recall|F1|FA/h|", "|---|---|---|---|---|---|"]
    for level in [None, *(args.snr_levels if noise is not None else [])]:
        key = "clean" if level is None else f"{level:g}"
        pcm = clean if level is None else mix_at_snr(clean, noise, level, event_times_sec=gt, seed=args.seed)
        t, p, elapsed = infer_audio(model, pcm, meta)
        result = sweep_thresholds(t, p, gt, duration, tolerance_sec=args.tolerance,
                                  target_fa_per_hour=args.target_fa_per_hour)
        results[key] = dict(snr_db=level, elapsed_sec=elapsed, **result)
        for label in ("best_f1", "best_recall_at_target_fa"):
            point = result[label]
            values = "|".join(f"{point[k]:.4f}" for k in ("onset_threshold", "recall", "f1", "fa_per_hour")) if point else "—|—|—|—"
            lines.append(f"|{key}|{label}|{values}|")
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "report.json").write_text(json.dumps(report, indent=2, allow_nan=False), "utf8")
    (args.output_dir / "report.md").write_text("\n".join(lines) + "\n", "utf8")


if __name__ == "__main__":
    main()
