#!/usr/bin/env python3
"""Inspect field deployment prerequisites and optionally benchmark the live ring."""

import argparse
import json
import os
import platform
import shutil
import sys
import tempfile
import time
from pathlib import Path

REPO_DIR = Path(__file__).resolve().parents[2]
MIN_SHM_BYTES = 512 * 1024**2
sys.path.insert(0, str(REPO_DIR / "backend"))

from app.live.capture_devices import list_live_devices
from app.live.contracts import CaptureConfig
from app.live.ring_buffer import RingBufferEngine


def check_storage(system):
    shm = Path("/dev/shm")
    use_shm = system == "Linux" and os.access(shm, os.W_OK | os.X_OK)
    try:
        directory = shm if use_shm else Path(tempfile.gettempdir())
        free = shutil.disk_usage(directory).free
    except OSError as exc:
        return {"status": "error", "detail": str(exc)}
    return {
        "status": "ok" if free >= MIN_SHM_BYTES and (use_shm or system != "Linux") else "warning",
        "path": str(directory),
        "kind": "shm" if use_shm else "temp",
        "free_bytes": free,
        "recommended_bytes": MIN_SHM_BYTES,
    }


def check_model():
    models = REPO_DIR / "models"
    candidates = [models / "finetuned/frame_mn10.onnx", models / "frame_mn10.onnx"]
    model = next((path for path in candidates if path.is_file()), None)
    return {
        "status": "ok" if model else "warning",
        "path": str(model) if model else None,
        "candidates": [str(path) for path in candidates],
    }


def smoke_cut(directory: Path):
    with tempfile.TemporaryDirectory(prefix="irs-doctor-", dir=directory) as temporary:
        root = Path(temporary)
        ring = RingBufferEngine(CaptureConfig(
            source_mode="synthetic", encoder="libx264", width=320, height=180,
            fps=15, ring_buffer_sec=4, ring_dir=root,
        ))
        try:
            ring.start()
            deadline = time.monotonic() + 15
            segments = ring.snapshot_segments()
            while len(segments) < 4:
                if not ring.is_running:
                    raise RuntimeError("Synthetic capture exited. Check FFmpeg libx264, lavfi and drawtext support.")
                if time.monotonic() >= deadline:
                    raise RuntimeError("Timed out waiting for four closed ring segments.")
                time.sleep(0.05)
                segments = ring.snapshot_segments()
            segments = segments[-4:]
            result = ring.cut_instant_clip(
                segments[0].start_mono_sec, segments[-1].end_mono_sec, root / "clip.mp4",
            )
            if result.segment_count != 4 or not result.output_path.stat().st_size:
                raise RuntimeError("Stream copy did not produce a nonempty four-segment clip.")
            return {
                "status": "ok",
                "encoder": "libx264",
                "cut_mode": "copy",
                "segment_count": result.segment_count,
                "duration_sec": round(result.duration_sec, 3),
                "cut_elapsed_ms": round(result.cut_elapsed_ms, 2),
            }
        finally:
            ring.stop()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="write a JSON report")
    parser.add_argument("--smoke-cut", action="store_true", help="benchmark a four-second software capture")
    args = parser.parse_args(argv)

    system = platform.system()
    machine = platform.machine()
    on_target = system == "Linux" and machine.lower() in {"aarch64", "arm64"}
    tools = {name: shutil.which(name) for name in ("ffmpeg", "ffprobe")}
    if system == "Linux":
        # The shared ALSA parser expects the English arecord listing.
        os.environ["LC_ALL"] = "C"
    devices = list_live_devices()
    storage = check_storage(system)
    checks = {
        "platform": {"status": "ok" if on_target else "warning", "system": system, "machine": machine},
        "ffmpeg": {"status": "ok" if all(tools.values()) else "warning", **tools},
        "h264_rkmpp": {
            "status": "ok" if devices["supports_rkmpp"] else "warning",
            "available": devices["supports_rkmpp"],
        },
        "devices": {
            "status": "ok" if devices["video_devices"] and devices["audio_devices"] else "warning",
            "video_devices": devices["video_devices"],
            "audio_devices": devices["audio_devices"],
        },
        "storage": storage,
        "model": check_model(),
    }

    if args.smoke_cut:
        try:
            if not tools["ffmpeg"]:
                raise RuntimeError("ffmpeg was not found on PATH.")
            if "path" not in storage:
                raise RuntimeError(storage["detail"])
            checks["smoke_cut"] = smoke_cut(Path(storage["path"]))
        except (OSError, RuntimeError) as exc:
            checks["smoke_cut"] = {"status": "error", "detail": str(exc)}

    if args.json:
        print(json.dumps({"checks": checks}, indent=2))
    else:
        for name, result in checks.items():
            details = ", ".join(f"{key}={value}" for key, value in result.items() if key != "status")
            print(f"[{result['status']}] {name} {details}")
    return int(args.smoke_cut and checks["smoke_cut"]["status"] == "error")


if __name__ == "__main__":
    raise SystemExit(main())
