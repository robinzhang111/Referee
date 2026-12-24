"""Offline and platform-command coverage for IRS-WO-001."""

import json
import math
import time
from pathlib import Path

import pytest

from app.live import capture_devices
from app.live.capture import LiveCaptureSession
from app.live.capture_devices import list_live_devices
from app.live.contracts import AudioChunk, CaptureConfig, RingBufferProtocol, RingSegment
from app.live.ring_buffer import RingBufferEngine
from app.media.ffmpeg_utils import MediaError, find_executable, run_media_command


def wait_until(condition, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if condition():
            return
        time.sleep(0.02)
    pytest.fail("Timed out waiting for live capture")


def probe(path):
    return json.loads(run_media_command([
        find_executable("ffprobe"), "-v", "error", "-show_streams",
        "-show_format", "-of", "json", str(path),
    ]))


def test_synthetic_whistle_ring_and_archive(tmp_path):
    archive = tmp_path / "整场 '比赛' & replay.mp4"
    ring_root = tmp_path / "环形 '缓存'"
    session: RingBufferProtocol = LiveCaptureSession(
        CaptureConfig(
            width=320, height=180, fps=15, ring_buffer_sec=4, encoder="libx264",
            ring_dir=ring_root, record_full_match=True, full_match_output_path=archive,
        ),
        synthetic_whistle_period_sec=1,
    )
    chunks = []
    session.start(chunks.append)
    try:
        wait_until(lambda: len(session.snapshot_segments()) >= 3)
        initial_segments = session.snapshot_segments()
        assert session.is_running
        assert all(segment.path.exists() for segment in initial_segments)
        first = initial_segments[0]
        assert abs(first.start_mono_sec - chunks[0].start_mono_sec) <= 0.1
        assert abs(session.current_mono_sec() - initial_segments[-1].end_mono_sec) < 1
        wait_until(lambda: not first.path.exists())
        segments = session.snapshot_segments()
        assert len(segments) >= 3
        assert first not in segments
        assert session.buffered_duration_sec() == pytest.approx(4, abs=0.12)
        assert all(segment.path.exists() for segment in segments)
        assert b"moof" in segments[-1].path.read_bytes()
        packets = json.loads(run_media_command([
            find_executable("ffprobe"), "-v", "error", "-select_streams", "v:0",
            "-show_entries", "packet=flags", "-of", "json", str(segments[-1].path),
        ]))["packets"]
        assert packets[0]["flags"].startswith("K")

        chunk = next(chunk for chunk in chunks if max(chunk.samples) > 0.25)
        assert isinstance(chunk, AudioChunk)
        assert chunk.sample_rate == 32000
        assert chunk.samples.typecode == "f"
        assert min(chunk.samples) >= -1 and max(chunk.samples) <= 1
        assert chunk.end_mono_sec - chunk.start_mono_sec == pytest.approx(
            len(chunk.samples) / chunk.sample_rate
        )
        assert chunks[0].end_mono_sec == chunks[1].start_mono_sec
        crossings = sum(a <= 0 < b for a, b in zip(chunk.samples, chunk.samples[1:]))
        assert crossings == pytest.approx(400, abs=10)
        assert any(not any(item.samples) for item in chunks)

        start = segments[-3].start_mono_sec + 0.2
        end = segments[-1].end_mono_sec - 0.2
        output = tmp_path / "回放 'clip'.mp4"
        result = session.cut_instant_clip(start, end, output)
        assert result.output_path == output.resolve()
        assert result.segment_count == 3
        assert result.start_mono_sec < start < end < result.end_mono_sec
        metadata = probe(output)
        assert {stream["codec_name"] for stream in metadata["streams"]} == {"h264", "aac"}
        assert float(metadata["format"]["duration"]) == pytest.approx(result.duration_sec, abs=0.18)
        assert output.read_bytes().find(b"moov") < output.read_bytes().find(b"mdat")
        with pytest.raises(RuntimeError, match="No closed ring segments"):
            session.cut_instant_clip(first.start_mono_sec, first.end_mono_sec, output)
    finally:
        session.stop()
    assert not session.is_running
    assert session.snapshot_segments() == []
    assert list(ring_root.iterdir()) == []
    assert float(probe(archive)["format"]["duration"]) > 5
    session.stop()


def test_18_second_stream_copy(tmp_path):
    ring = RingBufferEngine(
        CaptureConfig(encoder="libx264", ring_dir=tmp_path)
    )
    chunks = []
    ring.start(chunks.append)
    try:
        wait_until(lambda: len(ring.snapshot_segments()) >= 18, timeout=30)
        segments = ring.snapshot_segments()[:18]
        assert chunks and not any(chunks[0].samples)
        timings = []
        for trial in range(3):
            clip = ring.cut_instant_clip(
                segments[0].start_mono_sec, segments[-1].end_mono_sec,
                tmp_path / f"instant-{trial}.mp4",
            )
            timings.append(round(clip.cut_elapsed_ms, 1))
        assert clip.segment_count == 18
        assert clip.duration_sec == pytest.approx(18, abs=0.1)
        metadata = probe(clip.output_path)
        duration = float(metadata["format"]["duration"])
        assert duration == pytest.approx(18, abs=0.3)
        print(f"720p30 stream copy of {clip.segment_count} GOPs: {timings} ms, {duration:.3f} s")
    finally:
        ring.stop()


def test_invalid_window_and_atomic_cut_failure(tmp_path, monkeypatch):
    ring = RingBufferEngine(CaptureConfig(ring_dir=tmp_path))
    target = tmp_path / "cut.mp4"
    with pytest.raises(ValueError, match="finite"):
        ring.cut_instant_clip(0, math.inf, target)
    with pytest.raises(RuntimeError, match="No closed ring segments"):
        ring.cut_instant_clip(0, 1, target)
    source = tmp_path / "ring" / "segment-000000000.mp4"
    source.parent.mkdir()
    source.touch()
    ring._append(RingSegment(0, source, 0, 1, 1))
    target.write_bytes(b"existing")

    def fail_after_writing(command):
        Path(command[-1]).write_bytes(b"partial")
        raise RuntimeError("remux failed")

    monkeypatch.setattr("app.live.ring_buffer.run_media_command", fail_after_writing)
    with pytest.raises(RuntimeError, match="remux failed"):
        ring.cut_instant_clip(0, 1, target)
    assert target.read_bytes() == b"existing"
    assert sorted(path.name for path in tmp_path.iterdir()) == ["cut.mp4", "ring"]


def test_device_enumeration(monkeypatch):
    monkeypatch.setattr(capture_devices.platform, "system", lambda: "Windows")

    def windows_output(executable, *args):
        if "-encoders" in args:
            return " V..... libx264 Software H.264 encoder"
        return (
            '[dshow] "Camera" (video)\n[dshow]   Alternative name "@device_pnp_camera"\n'
            '[dshow] "USB Mic" (audio)\n'
        )

    monkeypatch.setattr(capture_devices, "_device_command", windows_output)
    devices = list_live_devices()
    assert devices == {
        "video_devices": [{"id": "@device_pnp_camera", "label": "Camera", "backend": "dshow"}],
        "audio_devices": [{"id": "USB Mic", "label": "USB Mic", "backend": "dshow"}],
        "supports_rkmpp": False,
    }
    monkeypatch.setattr(capture_devices.platform, "system", lambda: "Linux")
    monkeypatch.setattr(capture_devices.Path, "glob", lambda self, pattern: [self / "video2"])
    monkeypatch.setattr(
        capture_devices, "_device_command",
        lambda executable, *args: (
            " V..... h264_rkmpp Rockchip H.264 encoder" if executable == "ffmpeg"
            else "card 2: USB [USB Audio], device 0: USB Audio [USB Audio]"
        ),
    )
    devices = list_live_devices()
    assert devices["video_devices"][0]["id"].endswith("video2")
    assert devices["audio_devices"][0]["id"] == "hw:2,0"
    assert devices["supports_rkmpp"] is True


def test_missing_device_tools(monkeypatch):
    def unavailable(name):
        raise MediaError(f"{name} unavailable")

    monkeypatch.setattr(capture_devices.platform, "system", lambda: "Windows")
    monkeypatch.setattr(capture_devices, "find_executable", unavailable)
    assert list_live_devices() == {
        "video_devices": [], "audio_devices": [], "supports_rkmpp": False,
    }


def test_video_only_file_source(tmp_path):
    source = tmp_path / "video-only.mp4"
    run_media_command([
        find_executable("ffmpeg"), "-hide_banner", "-loglevel", "error", "-f", "lavfi",
        "-i", "testsrc2=size=160x90:rate=15", "-t", "3.2", "-an", "-c:v", "libx264",
        str(source),
    ])
    chunks = []
    session = LiveCaptureSession(CaptureConfig(
        source_mode="file", video_device=str(source), encoder="libx264",
        width=160, height=90, fps=15, ring_dir=tmp_path,
    ))
    session.start(chunks.append)
    try:
        wait_until(lambda: len(session.snapshot_segments()) >= 3)
        assert chunks and all(not any(chunk.samples) for chunk in chunks)
        wait_until(lambda: not session.is_running)
    finally:
        session.stop()
    assert list(tmp_path.iterdir()) == [source]


@pytest.mark.parametrize("mode, video, audio, backend", [
    ("dshow", "camera", "mic", "dshow"),
    ("v4l2", "/dev/video0", "hw:2,0", "v4l2"),
    ("rtsp", "rtsp://127.0.0.1/live", "", "-rtsp_transport"),
])
def test_capture_input_arguments(mode, video, audio, backend):
    config = CaptureConfig(source_mode=mode, video_device=video, audio_device=audio)
    inputs, audio_map, _ = LiveCaptureSession(config)._inputs()
    assert backend in inputs
    assert audio_map == ("1:a:0" if mode == "v4l2" else "0:a:0")
    if mode == "dshow":
        assert f"video={video}:audio={audio}" in inputs
    else:
        assert video in inputs
