"""Standard-library media tools; FFmpeg and FFprobe must be on PATH."""

from .clipper import ClipArtifact, cut_clip, extract_thumbnail
from .ffmpeg_utils import MediaError
from .probe import MediaMetadata, probe_media
from .storage import (
    RangeNotSatisfiableError,
    build_archive_filename,
    infer_media_type,
    parse_byte_range,
    safe_resolve,
    sanitize_filename_part,
    write_stream_atomic,
)
from .waveform import extract_waveform

__all__ = [
    "ClipArtifact", "MediaError", "MediaMetadata", "RangeNotSatisfiableError",
    "build_archive_filename", "cut_clip", "extract_thumbnail", "extract_waveform",
    "infer_media_type", "parse_byte_range", "probe_media", "safe_resolve",
    "sanitize_filename_part", "write_stream_atomic",
]
