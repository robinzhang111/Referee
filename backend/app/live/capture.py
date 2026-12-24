"""FFmpeg live capture with a closed-segment manifest and a mono PCM pipe."""

import csv
import json
import logging
import math
import os
import platform
import subprocess
import sys
import tempfile
import threading
import time
from array import array
from collections.abc import Callable
from pathlib import Path

from app.media.ffmpeg_utils import MediaError, find_executable, run_media_command

from .capture_devices import supports_rkmpp
from .contracts import AudioChunk, CaptureConfig, InstantClipResult, RingSegment
from .ring_buffer import RingBufferEngine

logger = logging.getLogger(__name__)


class LiveCaptureSession:
    def __init__(
        self,
        config: CaptureConfig,
        *,
        synthetic_whistle_period_sec: float | None = None,
        _ring: RingBufferEngine | None = None,
    ):
        self.config = config
        self._whistle_period = synthetic_whistle_period_sec
        self._ring = _ring if _ring is not None else RingBufferEngine(config)
        self._lifecycle = threading.RLock()
        self._directory = None
        self._process = None
        self._worker = None

    @property
    def is_running(self) -> bool:
        process = self._process
        return process is not None and process.poll() is None

    def current_mono_sec(self) -> float:
        return self._ring.current_mono_sec()

    def buffered_duration_sec(self) -> float:
        return self._ring.buffered_duration_sec()

    def snapshot_segments(self) -> list[RingSegment]:
        return self._ring.snapshot_segments()

    def cut_instant_clip(
        self, start_mono_sec: float, end_mono_sec: float, output_path: Path
    ) -> InstantClipResult:
        return self._ring.cut_instant_clip(start_mono_sec, end_mono_sec, output_path)

    def start(self, on_audio: Callable[[AudioChunk], None] | None = None) -> None:
        with self._lifecycle:
            if self.is_running:
                raise RuntimeError("Live capture is already running")
            self.stop()
            config = self.config
            if not all(math.isfinite(value) and value > 0 for value in (
                config.fps, config.segment_duration_sec, config.ring_buffer_sec,
                config.width, config.height, config.audio_sample_rate,
            )):
                raise ValueError("Capture dimensions, rates and ring durations must be positive")
            if config.ring_buffer_sec < config.segment_duration_sec:
                raise ValueError("Ring duration must hold at least one segment")
            period = self._whistle_period
            if period is not None and (not math.isfinite(period) or period <= 0.12):
                raise ValueError("Synthetic whistle period must exceed the 0.12 second pulse")

            ffmpeg = find_executable("ffmpeg")
            inputs, audio, video_filter = self._inputs()
            encoder = config.encoder
            if encoder == "auto":
                encoder = (
                    "h264_rkmpp" if platform.system() == "Linux" and supports_rkmpp()
                    else "libx264"
                )
            archive = None
            if config.record_full_match:
                if config.full_match_output_path is None:
                    raise ValueError("Full-match recording requires full_match_output_path")
                archive = Path(config.full_match_output_path).resolve()
                if not archive.suffix:
                    raise ValueError("Full-match output requires a media filename extension")
                if archive.exists():
                    raise FileExistsError(archive)
                archive.parent.mkdir(parents=True, exist_ok=True)

            base = config.ring_dir
            if base is not None:
                base = Path(base).resolve()
                base.mkdir(parents=True, exist_ok=True)
            elif platform.system() == "Linux" and os.access("/dev/shm", os.W_OK | os.X_OK):
                base = Path("/dev/shm")
            directory = tempfile.TemporaryDirectory(prefix="irs-ring-", dir=base)
            ring_path = Path(directory.name)
            pending_archive = None
            process = None
            stderr = None
            try:
                if archive is not None:
                    with tempfile.NamedTemporaryFile(
                        dir=archive.parent, prefix=".irs-recording-", suffix=archive.suffix,
                        delete=False,
                    ) as pending:
                        pending_archive = Path(pending.name)
                command = self._command(ffmpeg, inputs, audio, video_filter, encoder, pending_archive)
                stderr = (ring_path / "ffmpeg.log").open("w+b")
                # stdin must stay open so FFmpeg can finalize all muxers on 'q'.
                process = subprocess.Popen(
                    command, cwd=ring_path, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=stderr, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
                worker = threading.Thread(
                    target=self._read_capture,
                    args=(process, ring_path, stderr, on_audio, pending_archive, archive),
                    name="irs-capture", daemon=True,
                )
                self._directory, self._process, self._worker = directory, process, worker
                worker.start()
            except BaseException:
                if process is not None:
                    process.kill()
                    process.communicate()
                if stderr is not None:
                    stderr.close()
                if pending_archive is not None:
                    pending_archive.unlink(missing_ok=True)
                directory.cleanup()
                self._directory = self._process = self._worker = None
                raise

    def stop(self) -> None:
        if threading.current_thread() is self._worker:
            raise RuntimeError("Stop capture from outside the audio callback")
        with self._lifecycle:
            if self._process is None:
                return
            process = self._process
            if process.poll() is None:
                try:
                    process.stdin.write(b"q\n")
                    process.stdin.flush()
                except (OSError, ValueError):
                    pass
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            self._worker.join()
            self._ring._clear(self._directory)
            self._directory = self._process = self._worker = None

    def _inputs(self) -> tuple[list[str], str, str]:
        config = self.config
        size = f"{config.width}x{config.height}"
        fps = str(config.fps)
        rate = config.audio_sample_rate
        mode = config.source_mode
        silence = ["-re", "-f", "lavfi", "-i", f"anullsrc=r={rate}:cl=mono"]
        video_filter = f"scale={config.width}:{config.height}"
        if mode == "synthetic":
            audio_input = silence
            if self._whistle_period is not None:
                pulse = (
                    f"if(lt(mod(t\\,{self._whistle_period})\\,0.12)\\,"
                    "0.6*sin(2*PI*4000*t)\\,0)"
                )
                audio_input = ["-re", "-f", "lavfi", "-i", f"aevalsrc={pulse}:s={rate}"]
            timestamp = r"drawtext=text='%{pts\:hms}':x=8:y=8:fontsize=18:fontcolor=white:box=1"
            if platform.system() == "Windows":
                font = (Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/arial.ttf").as_posix()
                escaped_font = font.replace(":", r"\:")
                timestamp += f":fontfile='{escaped_font}'"
            return [
                "-re", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}", *audio_input,
            ], "1:a:0", timestamp
        if not config.video_device:
            raise ValueError(f"{mode} capture requires video_device")
        if mode == "dshow":
            device = f"video={config.video_device}"
            if config.audio_device:
                device += f":audio={config.audio_device}"
            inputs = [
                "-f", "dshow", "-framerate", fps, "-video_size", size, "-i", device,
            ]
            if config.audio_device:
                return inputs, "0:a:0", video_filter
            return [*inputs, *silence], "1:a:0", video_filter
        if mode == "v4l2":
            audio_input = silence
            if config.audio_device:
                audio_input = ["-thread_queue_size", "256", "-f", "alsa", "-i", config.audio_device]
            return [
                "-thread_queue_size", "256", "-f", "v4l2", "-framerate", fps,
                "-video_size", size, "-i", config.video_device, *audio_input,
            ], "1:a:0", video_filter
        if mode == "rtsp":
            return [
                "-rtsp_transport", "tcp", "-timeout", "5000000", "-i", config.video_device,
            ], "0:a:0", video_filter
        if mode == "file":
            source = Path(config.video_device).resolve()
            probe = json.loads(run_media_command([
                find_executable("ffprobe"), "-v", "error", "-show_entries",
                "stream=codec_type,duration:format=duration", "-of", "json", str(source),
            ]))
            streams = probe.get("streams", [])
            if any(stream["codec_type"] == "audio" for stream in streams):
                return ["-re", "-i", str(source)], "0:a:0", video_filter
            video = next((stream for stream in streams if stream["codec_type"] == "video"), {})
            for duration in (video.get("duration"), probe.get("format", {}).get("duration")):
                if duration not in (None, "N/A") and float(duration) > 0:
                    silence[-1] += f":d={duration}"
                    return ["-re", "-i", str(source), *silence], "1:a:0", video_filter
            raise MediaError("File capture needs an audio stream or a known video duration")
        raise ValueError(f"Unsupported live capture source: {mode}")

    def _command(
        self, ffmpeg: str, inputs: list[str], audio: str, video_filter: str,
        encoder: str, archive: Path | None,
    ) -> list[str]:
        config = self.config
        duration = config.segment_duration_sec
        gop = max(1, round(config.fps * duration))
        rate = str(config.audio_sample_rate)
        encoder_options = []
        if encoder == "libx264":
            encoder_options = [
                "-preset", "ultrafast", "-tune", "zerolatency", "-keyint_min", str(gop),
                "-sc_threshold", "0", "-forced-idr", "1",
            ]
        list_size = math.ceil(config.ring_buffer_sec / duration) + 2
        # The muxer lists only finalized files. Keep the manifest itself bounded.
        tee = (
            f"[f=segment:segment_format=mp4:segment_time={duration}:"
            "segment_format_options=movflags=+frag_keyframe+empty_moov+default_base_moof:"
            f"segment_time_delta={0.5 / config.fps:.9f}:reset_timestamps=1:"
            f"segment_list=segments.csv:segment_list_type=csv:segment_list_size={list_size}]"
            "segment-%09d.mp4"
        )
        if archive is not None:
            archive_path = archive.as_posix().replace("'", "'\\''")
            tee += f"|'{archive_path}'"
        sync_audio = "aresample=async=1:first_pts=0"
        return [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y", *inputs,
            "-map", "0:v:0", "-map", audio, "-vf", video_filter, "-r", str(config.fps),
            "-c:v", encoder, "-pix_fmt", "nv12" if encoder == "h264_rkmpp" else "yuv420p",
            "-g", str(gop), "-bf", "0",
            "-force_key_frames", f"expr:gte(t,n_forced*{duration})", *encoder_options,
            "-c:a", "aac", "-ac", "1", "-ar", rate, "-af", sync_audio,
            "-flags", "+global_header", "-f", "tee", tee,
            "-map", audio, "-af", sync_audio, "-ac", "1", "-ar", rate,
            "-c:a", "pcm_s16le", "-flush_packets", "1", "-f", "s16le", "pipe:1",
        ]

    def _read_capture(
        self, process, ring_path: Path, stderr,
        on_audio: Callable[[AudioChunk], None] | None,
        pending_archive: Path | None, archive: Path | None,
    ) -> None:
        rate = self.config.audio_sample_rate
        manifest = ring_path / "segments.csv"
        origin = None
        sample_offset = 0
        last_index = -1
        try:
            with process.stdout:
                while pcm := process.stdout.read(max(1, rate // 10) * 2):
                    samples = array("h")
                    samples.frombytes(pcm)
                    if sys.byteorder != "little":
                        samples.byteswap()
                    end_offset = sample_offset + len(samples)
                    if origin is None:
                        # Use one origin for both FFmpeg PTS and the PCM sample clock.
                        origin = self.current_mono_sec() - end_offset / rate
                    last_index = self._collect_segments(manifest, origin, last_index)
                    if on_audio is not None:
                        chunk = AudioChunk(
                            array("f", (sample / 32768.0 for sample in samples)), rate,
                            origin + sample_offset / rate, origin + end_offset / rate,
                        )
                        try:
                            on_audio(chunk)
                        except Exception:
                            logger.exception("Live audio callback failed")
                    sample_offset = end_offset
            if process.wait():
                stderr.seek(0)
                logger.error("Live FFmpeg capture failed: %s", stderr.read().decode(errors="replace").strip())
            else:
                if origin is not None:
                    self._collect_segments(manifest, origin, last_index)
                if archive is not None and pending_archive is not None and pending_archive.stat().st_size:
                    # Reserve the name without overwriting a file created during capture.
                    archive.touch(exist_ok=False)
                    try:
                        pending_archive.replace(archive)
                    except OSError:
                        archive.unlink(missing_ok=True)
                        raise
        except Exception:
            logger.exception("Live capture worker failed")
            if process.poll() is None:
                process.kill()
                process.wait()
        finally:
            process.stdin.close()
            stderr.close()
            if pending_archive is not None:
                pending_archive.unlink(missing_ok=True)

    def _collect_segments(self, manifest: Path, origin: float, last_index: int) -> int:
        try:
            content = manifest.read_text(encoding="utf-8")
        except (FileNotFoundError, PermissionError):
            return last_index
        lines = (line for line in content.splitlines(keepends=True) if line.endswith("\n"))
        for row in csv.reader(lines):
            if len(row) != 3:
                continue
            name, start_pts, end_pts = row
            index = int(Path(name).stem.removeprefix("segment-"))
            if index <= last_index:
                continue
            start = float(start_pts)
            end = float(end_pts)
            if end > start:
                self._ring._append(RingSegment(
                    index, manifest.parent / name, origin + start, origin + end, end - start,
                ))
            last_index = index
        return last_index
