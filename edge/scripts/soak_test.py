"""Pace the simulated stream in real time and audit the emitted event pairs."""
import argparse
import ctypes
import json
import math
import os
from pathlib import Path
import subprocess
import time

FIELDS = set("""schema_version event_id trigger_monotonic_ns onset_sec end_sec peak_prob
clip_start_monotonic_ns clip_end_monotonic_ns idr_aligned_pre_sec av_skew_ms remux_elapsed_ms
mp4_file video_packets audio_packets remux_backend""".split())


def rss_kb(pid):
    if os.name == "nt":
        from ctypes import wintypes

        class Counters(ctypes.Structure):
            _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD),
                        ("peak", ctypes.c_size_t), ("working_set", ctypes.c_size_t),
                        ("rest", ctypes.c_size_t * 6)]

        kernel = ctypes.WinDLL("kernel32")
        kernel.OpenProcess.restype = wintypes.HANDLE
        handle = kernel.OpenProcess(0x410, False, pid)
        if not handle:
            return None
        try:
            counters = Counters()
            if ctypes.WinDLL("psapi").GetProcessMemoryInfo(
                    wintypes.HANDLE(handle), ctypes.byref(counters), ctypes.sizeof(counters)):
                return counters.working_set // 1024
        finally:
            kernel.CloseHandle(wintypes.HANDLE(handle))
        return None

    try:
        for line in Path(f"/proc/{pid}/status").read_text().splitlines():
            if line.startswith("VmRSS:"):
                return int(line.split()[1])
    except (FileNotFoundError, ProcessLookupError):
        return None


def check_event(path):
    meta = json.loads(path.read_text(encoding="utf-8"))
    if FIELDS - meta.keys() or meta["schema_version"] != "1.0" or meta["event_id"] != path.stem:
        return False
    if meta["mp4_file"] != path.with_suffix(".mp4").name or not meta["remux_backend"]:
        return False
    for key in FIELDS - {"schema_version", "event_id", "mp4_file", "remux_backend"}:
        if type(meta[key]) not in (int, float) or not math.isfinite(meta[key]):
            return False
    return (meta["clip_start_monotonic_ns"] <= meta["trigger_monotonic_ns"]
            <= meta["clip_end_monotonic_ns"] and meta["video_packets"] > 0
            and meta["audio_packets"] > 0 and path.with_suffix(".mp4").stat().st_size > 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cli-path", type=Path, required=True)
    parser.add_argument("--duration-sec", type=float, default=86400)
    parser.add_argument("--trigger-interval-sec", type=float, default=5)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    output = args.output_dir
    events = output / "events"
    events.mkdir(parents=True, exist_ok=True)
    if any(events.iterdir()):
        parser.error("use a fresh output directory for each soak run")
    cmd = [args.cli_path.resolve(), "--out-dir", events, "--duration-sec", str(args.duration_sec),
           "--trigger-interval-sec", str(args.trigger_interval_sec)]
    samples = []
    start = time.monotonic()
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, text=True) as process:
        while process.poll() is None:
            rss = rss_kb(process.pid)
            if rss:
                samples.append([round(time.monotonic() - start, 3), rss])
            try:
                process.wait(timeout=1 if args.duration_sec < 3600 else 30)
            except subprocess.TimeoutExpired:
                continue
        stdout = process.stdout.read()

    errors = []
    try:
        summary = json.loads(stdout)
    except json.JSONDecodeError:
        summary = {}
        errors.append("invalid CLI summary")
    valid = 0
    for path in events.glob("*.json"):
        try:
            if check_event(path):
                valid += 1
            else:
                errors.append(path.name)
        except (OSError, ValueError, TypeError, AttributeError):
            errors.append(path.name)
    if process.returncode or summary.get("dropped") != 0 or summary.get("failed", 0):
        errors.append(f"exit={process.returncode}, dropped={summary.get('dropped')}, failed={summary.get('failed')}")
    if not valid or valid != summary.get("completed") or valid != summary.get("enqueued") or (
            valid != len(list(events.glob("*.mp4")))):
        errors.append("event count mismatch")
    growth = summary.get("rss_end_kb", 0) - summary.get("rss_start_kb", 0)
    total = summary.get("enqueued", 0) + summary.get("dropped", 0)
    report = {**summary, "duration_sec": args.duration_sec, "elapsed_sec": time.monotonic() - start,
              "rss_samples_kb": samples, "rss_growth_kb": growth, "valid_events": valid,
              "success_rate": valid / total if total else 0, "errors": errors, "ok": not errors}
    (output / "soak_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    lines = ["# Phase 3 soak", "", f"Result **{'FAIL' if errors else 'PASS'}**",
             f"Duration {report['elapsed_sec']:.2f} s. Valid events {valid}/{total}. "
             f"Dropped {summary.get('dropped')}. Remux P95 {summary.get('remux_p95_ms')} ms.",
             f"RSS {summary.get('rss_start_kb')} to {summary.get('rss_end_kb')} KiB. Growth {growth} KiB.",
             *errors, "", "| Seconds | RSS (KiB) |", "|---:|---:|"]
    lines.extend(f"| {sec} | {rss} |" for sec, rss in samples)
    (output / "soak_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps(summary))
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
