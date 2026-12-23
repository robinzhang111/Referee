"""WO-003A integration checks; stdlib unittest, also collected by pytest.

Run from the project root with a Python 3.11+ interpreter:
    python -B -m unittest discover -s tests -p test_detectors.py -v
All generated audio, video and workers live in TemporaryDirectory fixtures.
"""

from array import array
from dataclasses import asdict
import json
import math
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import patch
import wave

from backend.app.detectors import (
    DetectorInfo, DetectorRegistry, FallbackPossessionDetector, MediaContext,
    MockAIPossessionDetector, NarrowbandWhistleDetector, PossessionStartDetector,
    PossessionSuggestion, SubprocessPossessionDetector, SubprocessWhistleDetector,
    WhistleCandidate, WhistleDetector, build_manual_event, default_registry,
    run_detection_pipeline,
)


class TemporaryFixtures(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="wo003a-")
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def audio(self, name, duration, tones=(), background_hz=None, noise=0.0):
        rng = random.Random(42)
        samples = array("h")
        for index in range(round(duration * 16000)):
            time_sec = index / 16000
            sample = noise * rng.uniform(-1.0, 1.0)
            if background_hz and 0.5 <= time_sec < duration - 0.5:
                sample += 0.12 * math.sin(2 * math.pi * background_hz * time_sec)
            for start, end, frequency, amplitude in tones:
                if start <= time_sec < end:
                    sample += amplitude * math.sin(2 * math.pi * frequency * time_sec)
            samples.append(round(max(-1.0, min(1.0, sample)) * 32767))
        if sys.byteorder != "little":
            samples.byteswap()
        path = self.directory / name
        with wave.open(str(path), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(samples.tobytes())
        return MediaContext(path, duration)

    def worker(self, source):
        path = self.directory / "模型 echo worker.py"
        path.write_text(textwrap.dedent(source), encoding="utf-8")
        return [sys.executable, "-B", str(path)]


class TestWhistleBaseline(TemporaryFixtures):
    def test_two_whistles_in_ten_second_wav(self):
        ctx = self.audio("合成 哨声.wav", 10.0,
                         [(2.0, 2.4, 3200, 0.5), (6.5, 6.9, 3800, 0.5)],
                         background_hz=400, noise=0.015)
        progress = []
        detector = NarrowbandWhistleDetector()
        candidates = detector.detect(ctx, on_progress=lambda p, m: progress.append((p, m)))
        self.assertEqual(detector.info.name, "baseline_narrowband")
        self.assertEqual(detector.info.version, "1.0.0")
        self.assertEqual(len(candidates), 2)
        for candidate, expected_time, expected_frequency in zip(candidates, [2.0, 6.5], [3200, 3800]):
            self.assertLess(abs(candidate.whistle_time_sec - expected_time), 0.25)
            self.assertLess(abs(candidate.peak_freq_hz - expected_frequency), 50)
            self.assertGreater(candidate.confidence, 0.0)
            self.assertLessEqual(candidate.confidence, 1.0)
            self.assertGreaterEqual(candidate.duration_sec, 0.12)
            self.assertIn("whistle_ratio", candidate.evidence)
        self.assertEqual(progress[0][0], 0.0)
        self.assertEqual(progress[-1][0], 1.0)
        self.assertGreater(len(progress), 3)
        self.assertEqual([p for p, _ in progress], sorted(p for p, _ in progress))

    def test_silence_low_frequency_and_broadband_noise(self):
        for name, tones, noise in [
            ("silence.wav", [], 0.0),
            ("low.wav", [(0, 1.5, 300, 0.4)], 0.0),
            ("noise.wav", [], 0.3),
            ("quiet.wav", [(0, 1.5, 3200, 0.001)], 0.0),
        ]:
            with self.subTest(name=name):
                ctx = self.audio(name, 1.5, tones, noise=noise)
                self.assertEqual(NarrowbandWhistleDetector().detect(ctx), [])

    def test_frequency_groups_cover_edges_and_gaps(self):
        for frequency in [2400, 2550, 3375, 4500]:
            with self.subTest(frequency=frequency):
                ctx = self.audio(f"{frequency}.wav", 0.8, [(0.2, 0.6, frequency, 0.5)])
                self.assertEqual(len(NarrowbandWhistleDetector().detect(ctx)), 1)

    def test_duration_gates_merge_and_parameters(self):
        ctx = self.audio("gates.wav", 5.0, [
            (0.2, 0.24, 3200, 0.5),
            (0.7, 0.95, 3200, 0.5), (1.12, 1.37, 3800, 0.5),
            (1.8, 4.9, 3200, 0.5),
        ])
        detector = NarrowbandWhistleDetector()
        merged = detector.detect(ctx)
        self.assertEqual(len(merged), 1)
        self.assertEqual(merged[0].evidence["segment_count"], 2)
        separate = detector.detect(ctx, {"merge_gap_sec": 0.05})
        self.assertEqual(len(separate), 2)
        self.assertEqual(len(detector.detect(ctx, {"min_duration_sec": 0.6})), 0)
        defaults = dict(detector.info.default_params)
        detector.detect(MediaContext(ctx.media_path, 0), {"min_rms": 0.2})
        self.assertEqual(detector.info.default_params, defaults)

    def test_mp4_decoding_and_pipeline(self):
        ctx = self.audio("source.wav", 1.5, [(0.4, 0.8, 3200, 0.5)])
        video = self.directory / "合成 录像.mp4"
        subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-y",
             "-f", "lavfi", "-i", "color=c=black:s=32x32:r=10:d=1.5",
             "-i", str(ctx.media_path), "-c:v", "libx264", "-pix_fmt", "yuv420p",
             "-c:a", "aac", "-shortest", str(video)],
            check=True, capture_output=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        events = run_detection_pipeline(MediaContext(video, 1.5, fps=10), NarrowbandWhistleDetector())
        self.assertEqual(len(events), 1)
        self.assertLess(abs(events[0].whistle_time_sec - 0.4), 0.25)
        self.assertEqual(events[0].start_source, "fallback")
        self.assertEqual(events[0].suggested_end_sec, 1.5)

    def test_no_audio_and_empty_duration_need_no_decoder(self):
        missing = self.directory / "does-not-exist.mp4"
        with patch("backend.app.detectors.whistle_baseline.subprocess.Popen") as popen:
            self.assertEqual(NarrowbandWhistleDetector().detect(MediaContext(missing, 3, has_audio=False)), [])
            self.assertEqual(NarrowbandWhistleDetector().detect(MediaContext(missing, 0)), [])
            popen.assert_not_called()

    def test_decoder_errors_are_explicit(self):
        missing = MediaContext(self.directory / "missing.wav", 2)
        with self.assertRaisesRegex(RuntimeError, "ffmpeg exited with code"):
            NarrowbandWhistleDetector().detect(missing)
        with self.assertRaisesRegex(RuntimeError, "Could not start ffmpeg"):
            NarrowbandWhistleDetector(str(self.directory / "missing-ffmpeg.exe")).detect(missing)

    def test_invalid_parameters_fail_before_decode(self):
        ctx = MediaContext(self.directory / "missing.wav", 2)
        for params in [{"min_duration_sec": 4}, {"merge_gap_sec": -1},
                       {"min_rms": float("nan")}, {"whistle_ratio_threshold": 1.1},
                       {"typo": 3}]:
            with self.subTest(params=params), self.assertRaises(ValueError):
                NarrowbandWhistleDetector().detect(ctx, params)


class FixedWhistles(WhistleDetector):
    info = DetectorInfo("fixed", "1", "whistle", "Test fixture")

    def __init__(self, times):
        self.times = times

    def detect(self, ctx, params=None, on_progress=None):
        if on_progress:
            on_progress(1.0, "Fixture ready")
        return [WhistleCandidate(time, 0.4, 0.8, 3200, {"fixture": True}) for time in self.times]


class TestPipeline(TemporaryFixtures):
    def setUp(self):
        super().setUp()
        self.ctx = MediaContext(self.directory / "unused.mp4", 30)

    def test_unknown_ai_falls_back_and_clips_end(self):
        events = run_detection_pipeline(self.ctx, FixedWhistles([2, 20, 29]), MockAIPossessionDetector())
        self.assertEqual([event.suggested_start_sec for event in events], [0, 8, 17])
        self.assertEqual([event.start_source for event in events], ["fallback"] * 3)
        self.assertEqual([event.suggested_end_sec for event in events], [5, 23, 30])
        for event in events:
            self.assertEqual(event.end_offset_sec, 3.0)
            self.assertEqual(event.evidence["fallback_reason"], "unknown")
            self.assertEqual(event.evidence["pre_roll_sec"], 12.0)
            self.assertEqual(event.evidence["raw_possession_evidence"], {"mock": True})
            self.assertTrue(event.evidence["fixture"])

    def test_valid_ai_is_preserved(self):
        event = run_detection_pipeline(self.ctx, FixedWhistles([20]), MockAIPossessionDetector(4))[0]
        self.assertEqual(event.suggested_start_sec, 4)
        self.assertEqual(event.start_source, "ai_possession")
        self.assertEqual(event.evidence["possession_evidence"], {"mock": True})
        self.assertNotIn("fallback_reason", event.evidence)

    def test_invalid_ai_time_and_non_ai_source_fall_back(self):
        for start in [-1, 20, 40, float("nan"), float("inf"), True, "bad"]:
            with self.subTest(start=start):
                event = run_detection_pipeline(self.ctx, FixedWhistles([20]), MockAIPossessionDetector(start))[0]
                self.assertEqual(event.start_source, "fallback")
                self.assertEqual(event.suggested_start_sec, 8)
                self.assertEqual(event.evidence["fallback_reason"], "invalid_start")
                json.dumps(asdict(event), allow_nan=False)
        event = run_detection_pipeline(self.ctx, FixedWhistles([20]), FallbackPossessionDetector())[0]
        self.assertEqual(event.start_source, "fallback")
        self.assertEqual(event.evidence["raw_possession_evidence"]["fallback_reason"], "fallback_detector")

    def test_no_detector_custom_window_and_progress(self):
        progress = []
        event = run_detection_pipeline(
            self.ctx, FixedWhistles([29]), pre_roll_sec=5, post_roll_sec=4,
            on_progress=lambda p, m: progress.append(p),
        )[0]
        self.assertEqual(event.suggested_start_sec, 24)
        self.assertEqual(event.suggested_end_sec, 30)
        self.assertEqual(event.end_offset_sec, 4)
        self.assertEqual(event.evidence["fallback_reason"], "no_possession_detector")
        self.assertEqual(progress, sorted(progress))
        self.assertEqual((progress[0], progress[-1]), (0, 1))
        empty_progress = []
        self.assertEqual(run_detection_pipeline(self.ctx, FixedWhistles([]),
                         on_progress=lambda p, m: empty_progress.append(p)), [])
        self.assertEqual(empty_progress[-1], 1)

    def test_possession_errors_propagate_instead_of_becoming_unknown(self):
        detector = MockAIPossessionDetector()
        with patch.object(detector, "detect", side_effect=RuntimeError("worker failed")):
            with self.assertRaisesRegex(RuntimeError, "worker failed"):
                run_detection_pipeline(self.ctx, FixedWhistles([20]), detector)

    def test_manual_whistle_and_explicit_manual_start(self):
        fallback = build_manual_event(29, 30)
        self.assertEqual((fallback.start_source, fallback.suggested_start_sec,
                          fallback.suggested_end_sec, fallback.confidence), ("fallback", 17, 30, None))
        manual = build_manual_event(20, 30, possession_suggestion=PossessionSuggestion(5, "manual"))
        self.assertEqual((manual.start_source, manual.suggested_start_sec), ("manual", 5))
        ai = build_manual_event(20, 30, possession_suggestion=PossessionSuggestion(4, "ai_possession", 0.9))
        self.assertEqual((ai.start_source, ai.suggested_start_sec), ("ai_possession", 4))
        self.assertEqual(build_manual_event(0, 30).suggested_start_sec, 0)

    def test_invalid_windows_and_media_times(self):
        for time, duration, pre, post in [(-1, 30, 12, 3), (31, 30, 12, 3),
                                           (2, 30, -1, 3), (2, 30, 12, -1),
                                           (2, float("nan"), 12, 3)]:
            with self.subTest(time=time, duration=duration, pre=pre, post=post):
                with self.assertRaises(ValueError):
                    build_manual_event(time, duration, pre, post)


class TestRegistryAndSubprocess(TemporaryFixtures):
    def setUp(self):
        super().setUp()
        self.ctx = MediaContext(self.directory / "中文 素材.mp4", 30)
        self.info = DetectorInfo("external_echo", "1", "whistle", "Temporary echo worker", {"gain": 2})

    def test_abc_and_registry_contracts(self):
        with self.assertRaises(TypeError):
            WhistleDetector()
        with self.assertRaises(TypeError):
            PossessionStartDetector()
        registry = DetectorRegistry()
        detector = NarrowbandWhistleDetector()
        registry.register(detector)
        self.assertIs(registry.get("baseline_narrowband", "whistle"), detector)
        self.assertEqual(registry.list("whistle"), [detector.info])
        self.assertEqual(registry.list("possession"), [])
        with self.assertRaises(ValueError):
            registry.register(detector)
        with self.assertRaises(KeyError):
            registry.get("missing")
        with self.assertRaises(KeyError):
            registry.get("baseline_narrowband", "possession")
        with self.assertRaises(ValueError):
            registry.list("bad")
        self.assertEqual([item.name for item in default_registry.list()],
                         ["baseline_narrowband", "fallback_end_window", "fallback_window",
                          "hybrid_whistle", "onnx_ced_tiny", "onnx_frame_mn10", "onnx_possession_start",
                          "onnx_reporting_end", "video_motion_start", "video_reporting_end",
                          "vlm_possession_start", "vlm_reporting_end"])
        json.dumps([asdict(info) for info in default_registry.list()])

    def test_whistle_json_round_trip(self):
        command = self.worker('''
            import json, sys
            request = json.loads(sys.stdin.readline())
            assert sys.stdin.readline() == ""
            print(json.dumps([{"whistle_time_sec": 2.0, "duration_sec": 0.4,
                               "confidence": 0.9, "peak_freq_hz": 3200,
                               "evidence": {"request": request}}]))
        ''')
        progress = []
        candidates = SubprocessWhistleDetector(command, info=self.info).detect(
            self.ctx, {"threshold": 0.4}, lambda p, m: progress.append(p))
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertIsInstance(candidate, WhistleCandidate)
        self.assertEqual(candidate.whistle_time_sec, 2)
        self.assertEqual(candidate.confidence, 0.9)
        self.assertEqual(candidate.evidence["request"], {
            "media_path": str(self.ctx.media_path), "duration_sec": 30,
            "params": {"gain": 2, "threshold": 0.4},
        })
        self.assertEqual(progress, [0, 1])

    def test_possession_json_round_trip(self):
        command = self.worker('''
            import json, sys
            request = json.loads(sys.stdin.readline())
            print(json.dumps([{"suggested_start_sec": request["whistle_time_sec"] - 4,
                               "start_source": "ai_possession", "confidence": 0.85,
                               "evidence": {"request": request}}]))
        ''')
        info = DetectorInfo("possession_echo", "1", "possession", "Echo")
        detector = SubprocessPossessionDetector(command, info=info)
        suggestion = detector.detect(self.ctx, 20, {"mode": "test"})
        self.assertEqual((suggestion.suggested_start_sec, suggestion.start_source), (16, "ai_possession"))
        event = run_detection_pipeline(self.ctx, FixedWhistles([20]), detector)[0]
        self.assertEqual((event.suggested_start_sec, event.start_source), (16, "ai_possession"))

    def test_timeout_and_nonzero_exit(self):
        slow = self.worker('''
            import time
            time.sleep(10)
        ''')
        with self.assertRaisesRegex(TimeoutError, "timed out"):
            SubprocessWhistleDetector(slow, info=self.info, timeout_sec=0.1).detect(self.ctx)
        failing = self.worker('''
            import sys
            print("model failed", file=sys.stderr)
            sys.exit(7)
        ''')
        with self.assertRaisesRegex(RuntimeError, "exited with code 7: model failed"):
            SubprocessWhistleDetector(failing, info=self.info).detect(self.ctx)

    def test_invalid_worker_responses(self):
        for output in ["not-json", "{}", "[1]", "[{}]",
                       '[{"whistle_time_sec": 2, "duration_sec": 0.4, "confidence": 1.5}]',
                       '[{"whistle_time_sec": 31, "duration_sec": 0.4, "confidence": 0.8}]']:
            with self.subTest(output=output):
                command = self.worker(f"print({output!r})")
                with self.assertRaises(ValueError):
                    SubprocessWhistleDetector(command, info=self.info).detect(self.ctx)
        info = DetectorInfo("possession_echo", "1", "possession", "Echo")
        for output in ["[]", '[{"suggested_start_sec": 1, "start_source": "fake"}]']:
            with self.subTest(output=output):
                with self.assertRaises(ValueError):
                    SubprocessPossessionDetector(self.worker(f"print({output!r})"), info=info).detect(self.ctx, 20)

    def test_missing_worker_and_invalid_adapter_configuration(self):
        with self.assertRaisesRegex(RuntimeError, "Could not start detector"):
            SubprocessWhistleDetector([str(self.directory / "missing.exe")], info=self.info).detect(self.ctx)
        with self.assertRaises(ValueError):
            SubprocessWhistleDetector("python worker.py", info=self.info)
        with self.assertRaises(ValueError):
            SubprocessWhistleDetector([sys.executable], info=self.info, timeout_sec=0)
        with self.assertRaises(ValueError):
            SubprocessPossessionDetector([sys.executable], info=self.info)


if __name__ == "__main__":
    unittest.main()
