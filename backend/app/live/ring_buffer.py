"""Thread-safe index of closed GOP segments and atomic stream-copy export."""

import math
import tempfile
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path

from app.media.ffmpeg_utils import find_executable, run_media_command

from .contracts import AudioChunk, CaptureConfig, InstantClipResult, RingSegment


class RingBufferEngine:
    def __init__(self, config: CaptureConfig):
        self.config = config
        self._segments: deque[RingSegment] = deque()
        self._lock = threading.Lock()
        self._capture = None

    @property
    def is_running(self) -> bool:
        return self._capture is not None and self._capture.is_running

    def start(self, on_audio: Callable[[AudioChunk], None] | None = None) -> None:
        from .capture import LiveCaptureSession

        with self._lock:
            if self._capture is None:
                self._capture = LiveCaptureSession(self.config, _ring=self)
            capture = self._capture
        capture.start(on_audio)

    def stop(self) -> None:
        if self._capture is not None:
            self._capture.stop()

    def current_mono_sec(self) -> float:
        return time.monotonic()

    def buffered_duration_sec(self) -> float:
        with self._lock:
            if not self._segments:
                return 0.0
            return self._segments[-1].end_mono_sec - self._segments[0].start_mono_sec

    def snapshot_segments(self) -> list[RingSegment]:
        with self._lock:
            return list(self._segments)

    def _append(self, segment: RingSegment) -> None:
        with self._lock:
            self._segments.append(segment)
            cutoff = segment.end_mono_sec - self.config.ring_buffer_sec
            while self._segments[0].end_mono_sec <= cutoff:
                self._segments[0].path.unlink(missing_ok=True)
                self._segments.popleft()

    def _clear(self, directory: tempfile.TemporaryDirectory) -> None:
        with self._lock:
            directory.cleanup()
            self._segments.clear()

    def cut_instant_clip(
        self, start_mono_sec: float, end_mono_sec: float, output_path: Path
    ) -> InstantClipResult:
        if not (math.isfinite(start_mono_sec) and math.isfinite(end_mono_sec)
                and start_mono_sec < end_mono_sec):
            raise ValueError("Clip interval must be finite and have start < end")

        started = time.perf_counter()
        output_path = Path(output_path).resolve()
        # Keep eviction and stop from deleting any inputs while FFmpeg is reading them.
        with self._lock:
            segments = [
                segment for segment in self._segments
                if segment.start_mono_sec < end_mono_sec and start_mono_sec < segment.end_mono_sec
            ]
            if not segments:
                raise RuntimeError("No closed ring segments overlap the requested interval")
            if output_path.is_relative_to(segments[0].path.parent):
                raise ValueError("Clip output must be outside the session ring directory")
            archive = self.config.full_match_output_path
            if self.config.record_full_match and archive and output_path == archive.resolve():
                raise ValueError("Clip output conflicts with the full-match recording")

            output_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=".irs-cut-", dir=output_path.parent) as temp:
                manifest = Path(temp) / "segments.ffconcat"
                with manifest.open("w", encoding="utf-8", newline="\n") as handle:
                    for segment in segments:
                        path = segment.path.as_posix().replace("'", "'\\''")
                        if "\n" in path or "\r" in path:
                            raise ValueError("Ring segment paths cannot contain line breaks")
                        handle.write(f"file '{path}'\nduration {segment.duration_sec:.6f}\n")
                partial = Path(temp) / "clip.mp4"
                run_media_command([
                    find_executable("ffmpeg"), "-hide_banner", "-loglevel", "error",
                    "-f", "concat", "-safe", "0", "-i", str(manifest),
                    "-c", "copy", "-movflags", "+faststart", str(partial),
                ])
                partial.replace(output_path)

        start = segments[0].start_mono_sec
        end = segments[-1].end_mono_sec
        return InstantClipResult(
            output_path, start, end, end - start,
            (time.perf_counter() - started) * 1000, len(segments),
        )
