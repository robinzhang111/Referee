"""Stream signed 16-bit mono PCM and retain only interval peaks."""

import array
import json
import math
import sys
import tempfile
from pathlib import Path

from .ffmpeg_utils import MediaError, find_executable, start_media_process
from .probe import probe_media
from .storage import _ensure_distinct_paths, write_stream_atomic


def extract_waveform(
    src_path: Path, output_json: Path | None = None,
    interval_sec: float = 0.1, sample_rate: int = 8000,
) -> dict:
    if not math.isfinite(interval_sec) or interval_sec <= 0:
        raise ValueError("interval_sec must be finite and positive")
    if not isinstance(sample_rate, int) or sample_rate < 1:
        raise ValueError("sample_rate must be a positive integer")
    window_size = round(interval_sec * sample_rate)
    if window_size < 1:
        raise ValueError("interval_sec must cover at least one sample")
    if output_json is not None:
        _ensure_distinct_paths(src_path, output_json)
    metadata = probe_media(src_path)
    peaks, sample_count = [], 0
    if metadata.has_audio:
        command = [
            find_executable("ffmpeg"), "-v", "error", "-nostdin", "-i",
            str(Path(src_path).resolve()), "-map", "0:a:0", "-vn", "-ac", "1",
            "-ar", str(sample_rate), "-f", "s16le", "pipe:1",
        ]
        # Stderr uses a file so it cannot block the process while stdout is streamed.
        with tempfile.TemporaryFile() as errors, start_media_process(command, stderr=errors) as process:
            pending, count, peak = b"", 0, 0
            try:
                while block := process.stdout.read(65536):
                    block = pending + block
                    boundary = len(block) - len(block) % 2
                    pending = block[boundary:]
                    samples = array.array("h")
                    samples.frombytes(block[:boundary])
                    if sys.byteorder != "little":
                        samples.byteswap()
                    sample_count += len(samples)
                    for sample in samples:
                        peak = max(peak, abs(sample))
                        count += 1
                        if count == window_size:
                            peaks.append(round(peak / 32768, 4))
                            count, peak = 0, 0
                process.wait()
            except BaseException:
                process.kill()
                process.wait()
                raise
            if process.returncode:
                errors.seek(0)
                detail = errors.read().decode("utf-8", errors="replace").strip()
                raise MediaError(f"ffmpeg waveform extraction failed: {detail}")
            if pending:
                raise MediaError("ffmpeg returned an incomplete PCM sample")
            if count:
                peaks.append(round(peak / 32768, 4))
    result = {
        "duration_sec": metadata.duration_sec if metadata.duration_sec is not None else sample_count / sample_rate,
        "sample_interval_sec": window_size / sample_rate,
        "peaks": peaks,
    }
    if output_json is not None:
        payload = json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
        write_stream_atomic([payload], output_json)
    return result
