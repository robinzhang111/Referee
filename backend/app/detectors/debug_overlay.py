"""Render possession traces as silent H.264 MP4 using NumPy and FFmpeg."""

from bisect import bisect_right
from contextlib import closing, suppress
import os
from pathlib import Path
import subprocess
import tempfile

from .onnx_audio import numpy_module
from .possession_video import iter_video_frames
from .schemas import _validate_number

COLORS = {"team_a": (235, 45, 50), "team_b": (45, 110, 245), "unknown": (145, 145, 145),
          "referee": (250, 225, 30), "contested": (170, 80, 195),
          "free_ball": (175, 95, 35), "no_ball": (70, 70, 70)}
BALL = (255, 130, 15)
MARKER = (245, 245, 245)
GLYPHS = {"team_a": ("010", "101", "111", "101", "101"),
          "team_b": ("110", "101", "110", "101", "110"),
          "unknown": ("110", "001", "010", "000", "010")}


def _box(frame, bounds, color, thickness):
    height, width = frame.shape[:2]
    x1, y1, x2, y2 = map(round, bounds)
    x1, x2 = max(0, x1), min(width, x2)
    y1, y2 = max(0, y1), min(height, y2)
    if x2 <= x1 or y2 <= y1:
        return
    frame[y1:min(y1 + thickness, y2), x1:x2] = color
    frame[max(y1, y2 - thickness):y2, x1:x2] = color
    frame[y1:y2, x1:min(x1 + thickness, x2)] = color
    frame[y1:y2, max(x1, x2 - thickness):x2] = color


def _paint(np, frame, record, state, progress, marker, scale):
    height, width = frame.shape[:2]
    thickness = max(2, height // 160)
    for player in record.get("players", ()):
        team = "referee" if player.get("is_referee") else player.get("team", "unknown")
        _box(frame, np.asarray(player["xyxy"]) * scale, COLORS.get(team, COLORS["unknown"]), thickness)
    for xyxy in record.get("referees", ()):
        _box(frame, np.asarray(xyxy) * scale, COLORS["referee"], thickness)
    for xyxy in record.get("balls", ()):
        x1, y1, x2, y2 = np.asarray(xyxy) * scale
        x, y = round((x1 + x2) / 2), round((y1 + y2) / 2)
        radius = max(3, height // 100)
        left, right = max(0, x - radius), min(width, x + radius + 1)
        top, bottom = max(0, y - radius), min(height, y + radius + 1)
        if left < right and top < bottom:
            yy, xx = np.ogrid[top:bottom, left:right]
            frame[top:bottom, left:right][(xx - x) ** 2 + (yy - y) ** 2 <= radius ** 2] = BALL
    unit = max(1, height // 110)
    banner = 7 * unit
    frame[:banner] = COLORS.get(state, COLORS["unknown"])
    for y, row in enumerate(GLYPHS.get(state, GLYPHS["unknown"]), 1):
        for x, bit in enumerate(row, 1):
            if bit == "1":
                frame[y * unit:(y + 1) * unit, x * unit:(x + 1) * unit] = MARKER
    frame[banner:banner + thickness] = (30, 30, 30)
    frame[banner:banner + thickness, :round(progress * width)] = (90, 220, 140)
    if marker is not None:
        x = min(width - 1, round(marker * width))
        frame[banner:banner + thickness * 2, max(0, x - thickness):x + thickness + 1] = MARKER


def render_possession_overlay(media_path, output_path, whistle_time_sec, frame_records, *,
                              team_timeline=(), suggested_start_sec=None, start_sec=0.,
                              fps=12., width=960, height=540, trace_size=None, ffmpeg_path="ffmpeg"):
    """Use source-relative seconds and xyxy in trace_size (width, height) pixels."""
    np = numpy_module()
    _validate_number(whistle_time_sec, "whistle_time_sec")
    _validate_number(start_sec, "start_sec")
    _validate_number(fps, "fps")
    if fps == 0 or start_sec >= whistle_time_sec:
        raise ValueError("Require fps > 0 and start_sec < whistle_time_sec")
    if any(type(n) is not int or n < 16 or n % 2 for n in (width, height)):
        raise ValueError("Overlay dimensions must be even integers >= 16")
    trace_width, trace_height = trace_size if trace_size is not None else (width, height)
    for key, value in (("trace width", trace_width), ("trace height", trace_height)):
        _validate_number(value, key, minimum=1)
    scale = np.array([width / trace_width, height / trace_height] * 2)
    media_path, output_path = Path(media_path), Path(output_path)
    if output_path.resolve() == media_path.resolve() or output_path.suffix.lower() != ".mp4":
        raise ValueError("Output must be a separate .mp4 file")
    records = list(frame_records)
    times = [item["time_sec"] for item in records]
    timeline = list(team_timeline)
    starts = [item["start_sec"] for item in timeline]
    for timestamps in (times, starts):
        for time in timestamps:
            _validate_number(time, "trace timestamp")
        if any(a >= b for a, b in zip(timestamps, timestamps[1:])):
            raise ValueError("Trace timestamps must be strictly increasing")
    for i, interval in enumerate(timeline):
        _validate_number(interval["end_sec"], "timeline end_sec", minimum=starts[i])
        if i + 1 < len(starts) and interval["end_sec"] > starts[i + 1]:
            raise ValueError("Team timeline intervals must not overlap")
    span = whistle_time_sec - start_sec
    marker = None
    if suggested_start_sec is not None:
        _validate_number(suggested_start_sec, "suggested_start_sec", maximum=whistle_time_sec)
        if suggested_start_sec >= start_sec:
            marker = (suggested_start_sec - start_sec) / span

    with tempfile.NamedTemporaryFile(dir=output_path.parent, suffix=".mp4", delete=False) as handle:
        temporary = Path(handle.name)
    command = [ffmpeg_path, "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
               "-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{width}x{height}",
               "-framerate", str(fps), "-i", "pipe:0", "-an", "-c:v", "libx264",
               "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(temporary)]
    try:
        with tempfile.TemporaryFile() as errors:
            try:
                process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=errors,
                                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError as exc:
                raise RuntimeError(f"Could not start FFmpeg overlay encoder: {exc}") from exc
            count = 0
            frames = iter_video_frames(media_path, start_sec, whistle_time_sec, fps, width, height,
                                       "rgb24", ffmpeg_path)
            try:
                with closing(frames):
                    for time, raw in frames:
                        index = bisect_right(times, time + 1e-9) - 1
                        interval = bisect_right(starts, time + 1e-9) - 1
                        record = records[index] if index >= 0 else {}
                        state = "unknown"
                        if interval >= 0 and time < timeline[interval]["end_sec"]:
                            state = timeline[interval]["state"]
                        frame = raw.copy()
                        _paint(np, frame, record, state, (time - start_sec) / span, marker, scale)
                        process.stdin.write(frame.tobytes())
                        count += 1
                process.stdin.close()
                if process.wait():
                    raise BrokenPipeError
            except BrokenPipeError as exc:
                process.wait()
                errors.seek(0)
                detail = errors.read()[-4000:].decode("utf-8", errors="replace").strip()
                raise RuntimeError(f"FFmpeg overlay encode failed: {detail}") from exc
            finally:
                if process.poll() is None:
                    process.terminate()
                process.wait()
                if not process.stdin.closed:
                    with suppress(BrokenPipeError):
                        process.stdin.close()
        if not count:
            raise RuntimeError("Overlay window has no video frames")
        os.replace(temporary, output_path)
    finally:
        temporary.unlink(missing_ok=True)
    return output_path
