"""One UTF-8 JSON request on stdin, candidate list on stdout; diagnostics on stderr."""

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.detectors import CedTinyWhistleDetector, FrameMN10WhistleDetector, MediaContext


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--detector", choices=("onnx_frame_mn10", "onnx_ced_tiny"),
                        default="onnx_frame_mn10")
    args = parser.parse_args(argv)
    try:
        request = json.load(sys.stdin)
        ctx = MediaContext(request["media_path"], request["duration_sec"])
        detector = FrameMN10WhistleDetector() if args.detector == "onnx_frame_mn10" else CedTinyWhistleDetector()
        candidates = detector.detect(ctx, request.get("params"))
        print(json.dumps([asdict(item) for item in candidates], ensure_ascii=False, allow_nan=False))
    except (KeyError, TypeError, ValueError, RuntimeError, OSError) as exc:
        print(f"ONNX worker failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
