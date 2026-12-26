"""Extract deduplicated false alarms from an evaluation report."""
import argparse
import csv
import json
from pathlib import Path

from .noise_mixer import RATE, read_audio, write_wav


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--audio", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--snr", default="clean")
    parser.add_argument("--threshold", type=float)
    parser.add_argument("--pre-pad", type=float, default=1.)
    parser.add_argument("--post-pad", type=float, default=1.)
    parser.add_argument("--dedup-sec", type=float, default=0.5)
    args = parser.parse_args()
    if min(args.pre_pad, args.post_pad, args.dedup_sec) < 0 or not args.pre_pad + args.post_pad:
        parser.error("Expected nonnegative padding and dedup interval with positive clip length")
    result = json.loads(args.report.read_text("utf8"))["results"][args.snr]
    point = result["best_recall_at_target_fa"] or result["best_f1"]
    if args.threshold is not None:
        point = next((p for p in result["curve"] if abs(p["onset_threshold"] - args.threshold) < 1e-8), None)
        if point is None:
            parser.error("Threshold missing from curve")
    pcm = read_audio(args.audio)
    clips = args.output_dir / "clips"
    clips.mkdir(parents=True, exist_ok=True)
    fields = ["hard_negative_time_sec", "source_audio", "peak_prob", "snr_db", "clip_path"]
    with (args.output_dir / "hard_negatives.csv").open("w", newline="", encoding="utf8") as f:
        writer = csv.writer(f)
        writer.writerow(fields)
        last = float("-inf")
        index = 0
        for event in sorted(point["false_positives"], key=lambda e: e["time_sec"]):
            t = event["time_sec"]
            if t - last < args.dedup_sec or t < 0 or t >= len(pcm) / RATE:
                continue
            lo = max(0, round((t - args.pre_pad) * RATE))
            hi = min(len(pcm), round((t + args.post_pad) * RATE))
            if lo >= hi:
                continue
            path = clips / f"hn_{index:04d}_{round(t * 1000)}ms.wav"
            write_wav(path, pcm[lo:hi])
            writer.writerow([t, args.audio.resolve(), event["peak_prob"], args.snr, path.resolve()])
            last = t
            index += 1


if __name__ == "__main__":
    main()
