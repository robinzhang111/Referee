"""Export reviewed false alarms from one recording session."""
import argparse
import csv
import json
import math
from pathlib import Path
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events-dir", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--event-ids", nargs="+")
    parser.add_argument("--dedup-sec", type=float, default=0.5)
    args = parser.parse_args()
    if not args.events_dir.is_dir() or not math.isfinite(args.dedup_sec) or args.dedup_sec < 0:
        parser.error("expected an event directory and nonnegative dedup interval")
    selected = set(args.event_ids or [])
    events = []
    for path in args.events_dir.glob("*.json"):
        if args.event_ids and path.stem not in selected:
            continue
        meta = json.loads(path.read_text(encoding="utf-8"))
        if "event_id" not in meta:
            continue
        event_id = meta["event_id"]
        if event_id != path.stem or meta["mp4_file"] != f"{event_id}.mp4":
            parser.error(f"invalid event pair: {path}")
        time_sec = float(meta["onset_sec"])
        if not math.isfinite(time_sec) or time_sec < 0:
            parser.error(f"invalid onset: {path}")
        events.append((time_sec, event_id, meta["peak_prob"], path.with_suffix(".mp4")))
        selected.discard(event_id)
    if selected:
        parser.error(f"missing events: {sorted(selected)}")

    clips = args.output_dir / "clips"
    clips.mkdir(parents=True, exist_ok=True)
    rows = []
    for time_sec, event_id, prob, video in sorted(events):
        if rows and time_sec - rows[-1][0] < args.dedup_sec:
            continue
        wav = clips / f"{event_id}.wav"
        tmp = wav.with_suffix(".tmp.wav")
        try:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", video,
                            "-vn", "-ar", "16000", "-ac", "1", "-c:a", "pcm_s16le", tmp],
                           check=True)
            tmp.replace(wav)
        finally:
            tmp.unlink(missing_ok=True)
        rows.append((time_sec, video.resolve(), prob, event_id, wav.resolve()))
    output = args.output_dir / "hard_negatives.csv"
    with output.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(["hard_negative_time_sec", "source_audio", "peak_prob", "event_id", "clip_path"])
        writer.writerows(rows)


if __name__ == "__main__":
    main()
