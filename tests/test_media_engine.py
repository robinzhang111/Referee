"""Real FFmpeg acceptance tests, runnable with unittest or pytest."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.media import (
    MediaError, RangeNotSatisfiableError, build_archive_filename, cut_clip,
    extract_thumbnail, extract_waveform, infer_media_type, parse_byte_range,
    probe_media, safe_resolve, sanitize_filename_part, write_stream_atomic,
)
from app.media.ffmpeg_utils import find_executable, run_media_command


def ffmpeg(*args: str) -> bytes:
    executable = shutil.which("ffmpeg")
    if executable is None:
        raise AssertionError("Real-media tests require ffmpeg on PATH")
    result = subprocess.run(
        [executable, "-v", "error", "-nostdin", "-y", *map(str, args)],
        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        raise AssertionError(result.stderr.decode("utf-8", errors="replace"))
    return result.stdout


class MediaEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixtures = tempfile.TemporaryDirectory(prefix="referee-media-fixtures-")
        cls.addClassCleanup(cls.fixtures.cleanup)
        cls.fixture_dir = Path(cls.fixtures.name)
        cls.video = cls.fixture_dir / "合成 比赛.mp4"
        cls.silent = cls.fixture_dir / "无音轨.mp4"
        cls.image = cls.fixture_dir / "记录表.png"
        cls.audio = cls.fixture_dir / "音频.wav"
        ffmpeg(
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=6",
            "-f", "lavfi", "-i", r"aevalsrc=if(lt(t\,3)\,0.7*sin(2*PI*3000*t)\,0):s=48000:d=6",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
            "-movflags", "+faststart", "-shortest", cls.video,
        )
        ffmpeg("-i", cls.video, "-map", "0:v:0", "-an", "-c:v", "copy", cls.silent)
        ffmpeg("-f", "lavfi", "-i", "color=c=red:s=160x90", "-frames:v", "1", cls.image)
        ffmpeg("-f", "lavfi", "-i", "sine=frequency=1000:sample_rate=16000:duration=1.25",
               "-c:a", "pcm_s16le", cls.audio)
        cls.source_hash = hashlib.sha256(cls.video.read_bytes()).hexdigest()

    def setUp(self):
        self.work = tempfile.TemporaryDirectory(dir=self.fixture_dir, prefix="case-")
        self.addCleanup(self.work.cleanup)
        self.tmp_path = Path(self.work.name)

    def assert_source_unchanged(self):
        self.assertEqual(hashlib.sha256(self.video.read_bytes()).hexdigest(), self.source_hash)

    def test_probe_video(self):
        metadata = probe_media(self.video)
        self.assertAlmostEqual(metadata.duration_sec, 6, delta=0.1)
        self.assertEqual(metadata.fps, 30)
        self.assertEqual((metadata.width, metadata.height), (320, 180))
        self.assertTrue(metadata.has_video)
        self.assertTrue(metadata.has_audio)
        self.assertEqual(metadata.audio_sample_rate, 48000)
        self.assertEqual((metadata.video_codec, metadata.audio_codec), ("h264", "aac"))
        self.assertAlmostEqual(metadata.start_time_sec, 0, delta=0.05)

    def test_probe_video_without_audio_and_image(self):
        silent = probe_media(self.silent)
        self.assertTrue(silent.has_video)
        self.assertFalse(silent.has_audio)
        self.assertIsNone(silent.audio_codec)
        self.assertIsNone(silent.audio_sample_rate)
        image = probe_media(self.image)
        self.assertEqual((image.width, image.height), (160, 90))
        # FFmpeg 9 reports a single PNG frame as 1/25s; older builds may omit duration.
        self.assertIn(image.duration_sec, (None, 0.04))
        self.assertTrue(image.has_video)
        self.assertFalse(image.has_audio)

    def test_probe_unknown_image_duration(self):
        response = {"streams": [{"codec_type": "video", "codec_name": "png",
                                  "width": 160, "height": 90}], "format": {}}
        with patch("app.media.probe.run_media_command", return_value=json.dumps(response).encode()):
            metadata = probe_media(self.image)
        self.assertIsNone(metadata.duration_sec)
        self.assertIsNone(metadata.fps)
        self.assertFalse(metadata.has_audio)
        with patch("app.media.waveform.probe_media", return_value=metadata):
            self.assertEqual(extract_waveform(self.image), {
                "duration_sec": 0.0, "sample_interval_sec": 0.1, "peaks": [],
            })

    def test_probe_audio_only(self):
        metadata = probe_media(self.audio)
        self.assertTrue(metadata.has_audio)
        self.assertFalse(metadata.has_video)
        self.assertIsNone(metadata.width)
        self.assertIsNone(metadata.height)
        self.assertIsNone(metadata.fps)
        self.assertEqual(metadata.audio_sample_rate, 16000)
        self.assertAlmostEqual(metadata.duration_sec, 1.25, delta=0.01)

    def test_probe_invalid_and_missing_media(self):
        invalid = self.tmp_path / "invalid.mp4"
        invalid.write_bytes(b"not a media file")
        for path in (invalid, self.tmp_path / "missing.mp4"):
            with self.subTest(path=path), self.assertRaises(MediaError):
                probe_media(path)

    def test_waveform_tone_silence_and_json(self):
        output = self.tmp_path / "nested" / "waveform.json"
        data = extract_waveform(self.video, output)
        self.assertEqual(json.loads(output.read_text(encoding="utf-8")), data)
        self.assertEqual(data["sample_interval_sec"], 0.1)
        self.assertAlmostEqual(data["duration_sec"], 6, delta=0.1)
        self.assertLessEqual(abs(len(data["peaks"]) - 60), 2)
        self.assertGreater(min(data["peaks"][5:25]), 0.3)
        self.assertLess(max(data["peaks"][35:55]), 0.05)
        self.assertTrue(all(0 <= value <= 1 and value == round(value, 4) for value in data["peaks"]))
        self.assertEqual(list(output.parent.iterdir()), [output])
        self.assert_source_unchanged()

    def test_waveform_without_audio(self):
        for source in (self.silent, self.image):
            with self.subTest(source=source):
                output = self.tmp_path / "empty.json"
                data = extract_waveform(source, output)
                self.assertEqual(data["peaks"], [])
                self.assertEqual(data["duration_sec"], probe_media(source).duration_sec or 0)
                self.assertEqual(json.loads(output.read_text()), data)

    def test_waveform_custom_rate_and_partial_interval(self):
        data = extract_waveform(self.audio, interval_sec=0.4, sample_rate=16000)
        self.assertEqual(data["sample_interval_sec"], 0.4)
        self.assertEqual(len(data["peaks"]), 4)
        self.assertTrue(all(value > 0 for value in data["peaks"]))
        self.assertEqual(list(self.tmp_path.iterdir()), [])

    def test_waveform_invalid_parameters(self):
        for kwargs in ({"interval_sec": 0}, {"interval_sec": -1}, {"interval_sec": float("nan")},
                       {"interval_sec": float("inf")}, {"interval_sec": 0.000001},
                       {"sample_rate": 0}, {"sample_rate": 8000.5}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                extract_waveform(self.video, **kwargs)
        with self.assertRaises(ValueError):
            extract_waveform(self.video, self.video)
        self.assert_source_unchanged()

    def test_cut_clip_exact_duration_hash_decode_and_faststart(self):
        destination = self.tmp_path / "clips" / "精准片段.mp4"
        artifact = cut_clip(self.video, destination, 1.5, 4.0)
        self.assertEqual(artifact.path, destination)
        self.assertEqual(artifact.file_size, destination.stat().st_size)
        self.assertEqual(artifact.sha256, hashlib.sha256(destination.read_bytes()).hexdigest())
        metadata = probe_media(destination)
        self.assertLess(abs(metadata.duration_sec - 2.5), 0.25)
        self.assertEqual(artifact.duration_sec, metadata.duration_sec)
        self.assertEqual((metadata.video_codec, metadata.audio_codec), ("h264", "aac"))
        self.assertAlmostEqual(metadata.start_time_sec, 0, delta=0.05)
        ffmpeg("-xerror", "-i", destination, "-f", "null", "-")
        expected_frame = ffmpeg("-i", self.video, "-ss", "1.5", "-frames:v", "1",
                                "-vf", "scale=32:18", "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1")
        actual_frame = ffmpeg("-i", destination, "-frames:v", "1", "-vf", "scale=32:18",
                              "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1")
        self.assertEqual(len(actual_frame), len(expected_frame))
        self.assertLess(sum(abs(a - b) for a, b in zip(actual_frame, expected_frame)) / len(actual_frame), 5)
        content = destination.read_bytes()
        self.assertLess(content.index(b"moov"), content.index(b"mdat"))
        self.assertEqual(list(destination.parent.iterdir()), [destination])
        self.assert_source_unchanged()

    def test_cut_clip_clamps_to_media_end(self):
        artifact = cut_clip(self.video, self.tmp_path / "tail.mp4", 5, 100)
        self.assertLess(abs(artifact.duration_sec - 1), 0.25)

    def test_cut_clip_without_audio_audio_only_and_copy_mode(self):
        for source, reencode in ((self.silent, True), (self.audio, True), (self.video, False)):
            with self.subTest(source=source, reencode=reencode):
                artifact = cut_clip(source, self.tmp_path / "clip.mp4", 0, 1, reencode=reencode)
                metadata = probe_media(artifact.path)
                self.assertEqual(metadata.has_video, source != self.audio)
                self.assertEqual(metadata.has_audio, source != self.silent)
                self.assertGreater(artifact.duration_sec, 0)
                ffmpeg("-xerror", "-i", artifact.path, "-f", "null", "-")

    def test_cut_clip_rejects_invalid_times_and_source_overwrite(self):
        for start, end in ((1, 1), (2, 1), (-1, 1), (0, float("inf")),
                           (float("nan"), 2), (6, 8), (8, 10)):
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                cut_clip(self.video, self.tmp_path / "invalid.mp4", start, end)
        with self.assertRaises(ValueError):
            cut_clip(self.video, self.video, 0, 1)
        with self.assertRaises(ValueError):
            cut_clip(self.video, self.tmp_path / "invalid.mp4", 0, 1, crf=52)
        self.assertEqual(list(self.tmp_path.iterdir()), [])
        self.assert_source_unchanged()

    def test_cut_clip_failed_process_preserves_destination(self):
        destination = self.tmp_path / "existing.mp4"
        destination.write_bytes(b"previous artifact")
        with patch("app.media.clipper.run_media_command", side_effect=MediaError("encoder failed")):
            with self.assertRaises(MediaError):
                cut_clip(self.video, destination, 0, 1)
        self.assertEqual(destination.read_bytes(), b"previous artifact")
        self.assertEqual(list(self.tmp_path.iterdir()), [destination])
        self.assert_source_unchanged()

    def test_thumbnail_valid_jpeg_and_width_limit(self):
        destination = self.tmp_path / "thumbs" / "preview.jpg"
        self.assertEqual(extract_thumbnail(self.video, destination, 1.5, max_width=160), destination)
        self.assertTrue(destination.read_bytes().startswith(b"\xff\xd8"))
        self.assertGreater(destination.stat().st_size, 100)
        metadata = probe_media(destination)
        self.assertEqual((metadata.width, metadata.height), (160, 90))
        self.assertEqual(metadata.video_codec, "mjpeg")
        self.assertEqual(list(destination.parent.iterdir()), [destination])
        self.assert_source_unchanged()

    def test_thumbnail_does_not_upscale_and_accepts_image(self):
        for source, width in ((self.silent, 320), (self.image, 160)):
            with self.subTest(source=source):
                destination = self.tmp_path / "thumbnail.jpg"
                extract_thumbnail(source, destination, 0)
                self.assertEqual(probe_media(destination).width, width)

    def test_thumbnail_rejects_invalid_request_and_cleans_failure(self):
        destination = self.tmp_path / "thumbnail.jpg"
        for kwargs in ({"at_sec": -1}, {"at_sec": float("nan")}, {"at_sec": 6},
                       {"at_sec": 0, "max_width": 0}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                extract_thumbnail(self.video, destination, **kwargs)
        with self.assertRaises(MediaError):
            extract_thumbnail(self.audio, destination, 0)
        with self.assertRaises(ValueError):
            extract_thumbnail(self.video, self.video, 0)
        with patch("app.media.clipper.run_media_command", side_effect=MediaError("encoder failed")):
            with self.assertRaises(MediaError):
                extract_thumbnail(self.video, destination, 0)
        self.assertEqual(list(self.tmp_path.iterdir()), [])
        self.assert_source_unchanged()


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix="referee-storage-")
        self.addCleanup(self.work.cleanup)
        self.tmp_path = Path(self.work.name)

    def test_infer_media_type(self):
        for filename, expected in (("比赛.MP4", "video"), ("a.mkv", "video"),
                                   ("a.WAV", "audio"), ("a.flac", "audio"),
                                   ("记录表.PNG", "scoresheet"), ("a.jpeg", "scoresheet"),
                                   ("a.pdf", "doc"), ("a.docx", "doc"), ("unknown", "doc")):
            with self.subTest(filename=filename):
                self.assertEqual(infer_media_type(filename), expected)

    def test_sanitize_windows_filename(self):
        self.assertEqual(sanitize_filename_part(' .红<>:"/\\|?*队\x00\x1f\x7f. '), "红---------队---")
        self.assertEqual(sanitize_filename_part(" . "), "_")
        self.assertEqual(sanitize_filename_part("中文队名", 2), "中文")
        self.assertEqual(sanitize_filename_part("abc. xyz", 4), "abc")
        self.assertEqual(sanitize_filename_part("CON"), "_CON")
        self.assertEqual(sanitize_filename_part("nul.txt"), "_nul.txt")
        self.assertEqual(sanitize_filename_part("CONteam", 3), "_CO")
        with self.assertRaises(ValueError):
            sanitize_filename_part("x", 0)

    def test_archive_filenames_and_invalid_parts(self):
        common = ("2026-11-20", "市级联赛", "红队", "蓝队")
        self.assertEqual(build_archive_filename(*common, "video", ".MP4"),
                         "2026-11-20_市级联赛_红队VS蓝队_视频1.mp4")
        self.assertEqual(build_archive_filename(*common, "scoresheet", "png"),
                         "2026-11-20_市级联赛_红队VS蓝队_记录表.png")
        self.assertTrue(build_archive_filename(*common, "audio", "wav", 2).endswith("_音频2.wav"))
        self.assertTrue(build_archive_filename(*common, "doc", "pdf").endswith("_文档1.pdf"))
        for kind, ext, index in (("invalid", "mp4", 1), ("video", "../mp4", 1),
                                  ("video", "", 1), ("video", "mp4", 0)):
            with self.subTest(kind=kind, ext=ext, index=index), self.assertRaises(ValueError):
                build_archive_filename(*common, kind, ext, index)

    def test_safe_resolve_paths_and_traversal(self):
        root = self.tmp_path / "storage"
        self.assertEqual(safe_resolve(root, "比赛/片段.mp4"), root.resolve() / "比赛" / "片段.mp4")
        self.assertEqual(safe_resolve(root, r"比赛\片段.mp4"), root.resolve() / "比赛" / "片段.mp4")
        for path in ("../escape.mp4", r"..\escape.mp4", "nested/../../escape", "/absolute.mp4",
                     r"C:\outside.mp4", "C:relative.mp4", r"\rooted.mp4", r"\\server\share\file",
                     "file.mp4:secret", "../storage-neighbor/file"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                safe_resolve(root, path)

    def test_stream_atomic_hash_replace_and_empty_file(self):
        destination = self.tmp_path / "nested" / "archive.bin"
        chunks = [b"first", b"", "比赛".encode("utf-8"), b"last"]
        size, digest = write_stream_atomic(iter(chunks), destination)
        payload = b"".join(chunks)
        self.assertEqual(destination.read_bytes(), payload)
        self.assertEqual(size, len(payload))
        self.assertEqual(digest, hashlib.sha256(payload).hexdigest())
        self.assertEqual(write_stream_atomic([], destination), (0, hashlib.sha256(b"").hexdigest()))
        self.assertEqual(destination.read_bytes(), b"")
        self.assertEqual(list(destination.parent.iterdir()), [destination])

    def test_stream_atomic_cleans_failed_generator_and_replace(self):
        destination = self.tmp_path / "archive.bin"
        destination.write_bytes(b"original")

        def broken_chunks():
            yield b"partial"
            raise OSError("interrupted upload")

        with self.assertRaisesRegex(OSError, "interrupted upload"):
            write_stream_atomic(broken_chunks(), destination)
        with patch("app.media.storage.os.replace", side_effect=OSError("replace failed")):
            with self.assertRaisesRegex(OSError, "replace failed"):
                write_stream_atomic([b"new"], destination)
        self.assertEqual(destination.read_bytes(), b"original")
        self.assertEqual(list(self.tmp_path.iterdir()), [destination])

    def test_range_valid_bounds(self):
        self.assertIsNone(parse_byte_range(None, 0))
        self.assertIsNone(parse_byte_range(None, 100))
        for header, expected in (("bytes=0-0", (0, 0)), ("bytes=10-19", (10, 19)),
                                 ("bytes=10-", (10, 99)), ("bytes=-20", (80, 99)),
                                 ("bytes=-1000", (0, 99)), ("bytes=10-200", (10, 99)),
                                 ("bytes=99-", (99, 99)), (" bytes=0-99 ", (0, 99))):
            with self.subTest(header=header):
                self.assertEqual(parse_byte_range(header, 100), expected)
        self.assertEqual(parse_byte_range("bytes=-1", 1), (0, 0))

    def test_range_invalid_bounds_and_empty_file(self):
        for header in ("", "bytes=-", "bytes=-0", "bytes=100-", "bytes=20-10", "bytes=0-1,3-4",
                       "items=0-1", "bytes=abc-4", "bytes=-1-5", "bytes=+1-2", "bytes=0-1.5",
                       "bytes=１-２", "bytes=0 - 1", "bytes=" + "9" * 5000 + "-"):
            with self.subTest(header=header[:80]), self.assertRaises(RangeNotSatisfiableError):
                parse_byte_range(header, 100)
        with self.assertRaises(RangeNotSatisfiableError):
            parse_byte_range("bytes=0-0", 0)
        with self.assertRaises(ValueError):
            parse_byte_range(None, -1)

    def test_missing_tools_and_failed_process_errors(self):
        with patch("app.media.ffmpeg_utils.shutil.which", return_value=None):
            with self.assertRaisesRegex(MediaError, "ffprobe.*PATH"):
                find_executable("ffprobe")
        with self.assertRaises(MediaError):
            run_media_command([str(self.tmp_path / "missing-executable")])
        with self.assertRaisesRegex(MediaError, "exited with"):
            run_media_command([find_executable("ffprobe"), "-not-a-real-option"])


if __name__ == "__main__":
    unittest.main()
