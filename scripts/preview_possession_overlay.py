"""Export a visual debug clip from local ONNX models or a saved JSON trace."""

import argparse
import json
from math import isfinite
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.detectors import MediaContext, OnnxPossessionStartDetector, render_possession_overlay


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--whistle-sec", "--whistle-time-sec", required=True, type=float)
    parser.add_argument("--output", required=True, type=Path, help="Destination H.264 MP4")
    inputs = parser.add_mutually_exclusive_group()
    inputs.add_argument("--trace-json", type=Path,
                        help="Offline object with frame_records, team_timeline, suggested_start_sec and trace_size")
    inputs.add_argument("--model-path", help="Main ONNX model, defaults to models/possession_det.onnx")
    parser.add_argument("--wasb-model-path", help="Optional WASB ONNX model")
    parser.add_argument("--lookback-sec", type=float, default=24.)
    parser.add_argument("--fps", type=float, default=12., help="Output frame rate")
    parser.add_argument("--width", type=int, default=960)
    parser.add_argument("--height", type=int, default=540)
    parser.add_argument("--ffmpeg", default="ffmpeg")
    args = parser.parse_args(argv)
    if not isfinite(args.lookback_sec) or args.lookback_sec <= 0:
        parser.error("--lookback-sec must be positive and finite")
    if not isfinite(args.whistle_sec) or args.whistle_sec <= 0:
        parser.error("--whistle-sec must be positive and finite")
    if args.trace_json and args.wasb_model_path:
        parser.error("--wasb-model-path applies only to model inference")
    if any(path and args.output.resolve() == Path(path).resolve()
           for path in (args.video, args.trace_json, args.model_path, args.wasb_model_path)):
        parser.error("--output must be separate from all inputs")
    start = max(0., args.whistle_sec - args.lookback_sec)
    try:
        if args.trace_json:
            trace = json.loads(args.trace_json.read_text(encoding="utf-8"))
        else:
            records = []
            detector = OnnxPossessionStartDetector(ffmpeg_path=args.ffmpeg)
            result = detector.detect(MediaContext(args.video, args.whistle_sec), args.whistle_sec,
                                     {"model_path": args.model_path, "wasb_model_path": args.wasb_model_path,
                                      "max_lookback_sec": args.lookback_sec}, on_frame=records.append)
            trace = {"frame_records": records, "team_timeline": result.evidence["team_timeline"],
                     "suggested_start_sec": result.suggested_start_sec,
                     "trace_size": [result.evidence["input_width"], result.evidence["input_height"]]}
        output = render_possession_overlay(
            args.video, args.output, args.whistle_sec, trace["frame_records"],
            team_timeline=trace.get("team_timeline", ()), suggested_start_sec=trace.get("suggested_start_sec"),
            start_sec=start, fps=args.fps, width=args.width, height=args.height,
            trace_size=trace.get("trace_size"), ffmpeg_path=args.ffmpeg,
        )
    except (OSError, RuntimeError, ValueError, TypeError, KeyError) as exc:
        parser.exit(1, f"Overlay failed: {exc}\n")
    print(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
