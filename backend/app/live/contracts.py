"""Frozen data and protocol contracts shared between IRS-01 (capture/ring) and IRS-02 (whistle/API)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Literal, Protocol

CaptureSourceMode = Literal["synthetic", "dshow", "v4l2", "rtsp", "file"]
VideoEncoderKind = Literal["auto", "libx264", "h264_rkmpp"]
LiveSessionState = Literal["idle", "starting", "running", "stopping", "error"]


@dataclass(frozen=True)
class CaptureConfig:
    source_mode: CaptureSourceMode = "synthetic"
    video_device: str = ""
    audio_device: str = ""
    width: int = 1280
    height: int = 720
    fps: float = 30.0
    audio_sample_rate: int = 32000
    segment_duration_sec: float = 1.0
    ring_buffer_sec: float = 60.0
    pre_roll_sec: float = 15.0
    post_roll_sec: float = 3.0
    encoder: VideoEncoderKind = "auto"
    record_full_match: bool = False
    full_match_output_path: Path | None = None
    ring_dir: Path | None = None


@dataclass(frozen=True)
class RingSegment:
    index: int
    path: Path
    start_mono_sec: float
    end_mono_sec: float
    duration_sec: float


@dataclass(frozen=True)
class AudioChunk:
    """Mono float32 PCM chunk normalized to [-1.0, 1.0] in monotonic capture time."""

    samples: Any
    sample_rate: int
    start_mono_sec: float
    end_mono_sec: float


@dataclass(frozen=True)
class InstantClipResult:
    output_path: Path
    start_mono_sec: float
    end_mono_sec: float
    duration_sec: float
    cut_elapsed_ms: float
    segment_count: int


class RingBufferProtocol(Protocol):
    @property
    def is_running(self) -> bool: ...

    def start(self, on_audio: Callable[[AudioChunk], None] | None = None) -> None: ...

    def stop(self) -> None: ...

    def current_mono_sec(self) -> float: ...

    def buffered_duration_sec(self) -> float: ...

    def snapshot_segments(self) -> list[RingSegment]: ...

    def cut_instant_clip(self, start_mono_sec: float, end_mono_sec: float, output_path: Path) -> InstantClipResult: ...
