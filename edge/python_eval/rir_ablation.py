"""Compare frontends with one frozen detector and identical noisy inputs per cell."""
import argparse
import json
from pathlib import Path

import numpy as np

from .audio_frontend import MODES, apply_frontend, apply_rir, synthesize_rir, synthetic_whistles
from .eval_harness import decode_hysteresis, infer_audio, match_events, session
from .noise_mixer import RATE, mix_at_snr
from .real_match_benchmark import background, load_tracks


def evaluate(tracks, model, rt60, snr, seed, synthetic):
    rows = []
    duration = sum(len(x) for x, _ in tracks.values()) / RATE
    noises = {}
    for mid, (pcm, _) in tracks.items():
        if synthetic:
            noises[mid] = np.random.default_rng(seed).standard_normal(len(pcm), dtype=np.float32)
        else:
            noises[mid], _ = background(tracks, mid)
    for seconds in rt60:
        rir = synthesize_rir(seconds, seed=seed)
        for db in snr:
            counts = {mode: dict(tp=0, fp=0, fn=0) for mode in MODES}
            for mid, (pcm, gt) in tracks.items():
                mixed = mix_at_snr(apply_rir(pcm, rir), noises[mid], db, event_times_sec=gt, seed=seed)
                for mode in MODES:
                    times, probs, _ = infer_audio(model, apply_frontend(mixed, mode))
                    events = decode_hysteresis(times, probs, .5)
                    score = match_events(gt, [e["time_sec"] for e in events], len(pcm) / RATE)
                    for key in counts[mode]:
                        counts[mode][key] += score[key]
            for mode, totals in counts.items():
                tp, fp, fn = totals["tp"], totals["fp"], totals["fn"]
                rows.append(dict(rt60_sec=seconds, snr_db=db, mode=mode, **totals,
                                 recall=tp / max(tp + fn, 1), fa_per_hour=fp * 3600 / duration,
                                 f1=2 * tp / max(2 * tp + fp + fn, 1)))
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--synthetic-smoke", action="store_true")
    source.add_argument("--manifest", type=Path)
    backbone = Path("data/edge_phase1_artifacts/frame_mn10_mel.onnx")
    parser.add_argument("--backbone", type=Path, default=backbone if backbone.is_file() else Path("models/frame_mn10.onnx"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--rt60", nargs="+", type=float, default=[.3, .8, 1.4])
    parser.add_argument("--snr", nargs="+", type=float, default=[0., 5.])
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()
    if not np.isfinite(args.snr).all():
        parser.error("SNR must be finite")
    tracks = {"synthetic": synthetic_whistles()} if args.synthetic_smoke else load_tracks(args.manifest)
    rows = evaluate(tracks, session(args.backbone), args.rt60, args.snr, args.seed, args.synthetic_smoke)
    report = dict(source=str(args.manifest or "synthetic"), seed=args.seed, model=str(args.backbone),
                  onset=.5, offset=.25, tolerance_sec=.25, tracks=list(tracks),
                  duration_sec=sum(len(x) for x, _ in tracks.values()) / RATE, results=rows)
    lines = ["# RIR ablation", "", "| RT60 (s) | SNR (dB) | Mode | Recall | FA/h | F1 |",
             "|---:|---:|---|---:|---:|---:|"]
    for row in rows:
        lines.append("| {rt60_sec} | {snr_db} | {mode} | {recall:.4f} | {fa_per_hour:.4f} | {f1:.4f} |".format(**row))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "ablation_report.json").write_text(json.dumps(report, indent=2, allow_nan=False), "utf8")
    (args.output_dir / "ablation_report.md").write_text("\n".join(lines) + "\n", "utf8")


if __name__ == "__main__":
    main()
