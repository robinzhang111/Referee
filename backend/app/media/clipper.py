"""Accurate H.264/AAC clips and JPEG thumbnails with atomic publication."""

import hashlib
import math
from dataclasses import dataclass
from pathlib import Path

from .ffmpeg_utils import MediaError, find_executable, run_media_command
from .probe import probe_media
from .storage import _atomic_destination, _ensure_distinct_paths


@dataclass(frozen=True)
class ClipArtifact:
    path: Path
    file_size: int
    sha256: str
    duration_sec: float


def cut_clip(
    src_path: Path, dst_path: Path, start_sec: float, end_sec: float,
    *, reencode: bool = True, crf: int = 23,
) -> ClipArtifact:
    """Copy mode (reencode=False) follows source keyframes, so cuts may be inexact."""
    if not (math.isfinite(start_sec) and math.isfinite(end_sec) and 0 <= start_sec < end_sec):
        raise ValueError("Expected finite times with 0 <= start_sec < end_sec")
    if not isinstance(crf, int) or not 0 <= crf <= 51:
        raise ValueError("crf must be an integer between 0 and 51")
    _ensure_distinct_paths(src_path, dst_path)
    metadata = probe_media(src_path)
    if metadata.duration_sec is not None:
        end_sec = min(end_sec, metadata.duration_sec)
    if start_sec >= end_sec:
        raise ValueError("The clip starts at or beyond the end of the media")
    command = [find_executable("ffmpeg"), "-v", "error", "-nostdin", "-y"]
    input_seek = max(0.0, start_sec - 2.0) if reencode else start_sec
    command += ["-ss", str(input_seek)]
    command += ["-i", str(Path(src_path).resolve())]
    if reencode:
        command += ["-ss", str(start_sec - input_seek)]
    command += ["-t", str(end_sec - start_sec), "-map", "0:v:0?", "-map", "0:a:0?", "-sn", "-dn"]
    if reencode:
        command += ["-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf),
                    "-pix_fmt", "yuv420p", "-c:a", "aac"]
    else:
        command += ["-c", "copy"]
    dst_path = Path(dst_path)
    with _atomic_destination(dst_path) as temporary:
        run_media_command(command + ["-movflags", "+faststart", "-f", "mp4", str(temporary)])
        file_size = temporary.stat().st_size
        if not file_size:
            raise MediaError("ffmpeg produced an empty clip")
        duration = probe_media(temporary).duration_sec
        if duration is None or duration <= 0:
            raise MediaError("ffmpeg produced a clip without a positive duration")
        with temporary.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return ClipArtifact(dst_path, file_size, digest, duration)


def extract_thumbnail(src_path: Path, dst_path: Path, at_sec: float, max_width: int = 480) -> Path:
    if not math.isfinite(at_sec) or at_sec < 0:
        raise ValueError("at_sec must be finite and nonnegative")
    if not isinstance(max_width, int) or max_width < 1:
        raise ValueError("max_width must be a positive integer")
    _ensure_distinct_paths(src_path, dst_path)
    metadata = probe_media(src_path)
    if not metadata.has_video:
        raise MediaError("Cannot extract a thumbnail from media without video")
    if metadata.duration_sec is not None and at_sec >= metadata.duration_sec:
        raise ValueError("at_sec must precede the end of the media")
    dst_path = Path(dst_path)
    with _atomic_destination(dst_path) as temporary:
        run_media_command([
            find_executable("ffmpeg"), "-v", "error", "-nostdin", "-y", "-ss", str(at_sec),
            "-i", str(Path(src_path).resolve()), "-map", "0:v:0",
            "-frames:v", "1", "-vf", f"scale=w=min({max_width}\\,iw):h=-2",
            "-c:v", "mjpeg", "-q:v", "2", "-f", "image2", str(temporary),
        ])
        if not temporary.stat().st_size:
            raise MediaError("ffmpeg produced an empty thumbnail")
    return dst_path
