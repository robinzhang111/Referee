"""Read media metadata without requiring audio or a known duration."""

import json
import math
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from .ffmpeg_utils import MediaError, find_executable, run_media_command


@dataclass(frozen=True)
class MediaMetadata:
    duration_sec: float | None
    fps: float | None
    width: int | None
    height: int | None
    has_video: bool
    has_audio: bool
    audio_sample_rate: int | None
    video_codec: str | None
    audio_codec: str | None
    start_time_sec: float | None


def _number(value) -> float | None:
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError):
        return None


def _positive_int(value) -> int | None:
    try:
        result = int(value)
        return result if result > 0 else None
    except (TypeError, ValueError):
        return None


def probe_media(path: Path) -> MediaMetadata:
    raw = run_media_command([
        find_executable("ffprobe"), "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", str(Path(path).resolve()),
    ])
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise MediaError("ffprobe returned invalid JSON") from exc
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    video_info, audio_info = video or {}, audio or {}
    fps = None
    for key in ("avg_frame_rate", "r_frame_rate"):
        try:
            rate = float(Fraction(video_info.get(key, "0/0")))
            if rate > 0 and math.isfinite(rate):
                fps = rate
                break
        except (ValueError, ZeroDivisionError):
            pass

    format_info = data.get("format", {})
    duration = _number(format_info.get("duration"))
    if duration is None or duration < 0:
        durations = [_number(s.get("duration")) for s in streams]
        duration = max((d for d in durations if d is not None and d >= 0), default=None)
    start_time = _number(format_info.get("start_time"))
    if start_time is None:
        starts = [_number(s.get("start_time")) for s in streams]
        start_time = min((s for s in starts if s is not None), default=None)
    return MediaMetadata(
        duration_sec=duration, fps=fps,
        width=_positive_int(video_info.get("width")),
        height=_positive_int(video_info.get("height")),
        has_video=video is not None, has_audio=audio is not None,
        audio_sample_rate=_positive_int(audio_info.get("sample_rate")),
        video_codec=video_info.get("codec_name"), audio_codec=audio_info.get("codec_name"),
        start_time_sec=start_time,
    )
