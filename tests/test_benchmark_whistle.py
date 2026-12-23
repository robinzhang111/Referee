"""WO-006A: stdlib unittest checks, also collected by pytest.

All generated media, labels, workers and reports live under a temporary tmp_path.
"""

from array import array
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import math
import os
from pathlib import Path
import shlex
import statistics
import subprocess
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import patch
import wave

from scripts import benchmark_whistle as benchmark
from backend.app.detectors import (
    DetectorInfo, DetectorRegistry, WhistleCandidate, WhistleDetector,
)


ROOT = Path(__file__).resolve().parents[1]


class TemporaryFixtures(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="wo006a-")
        self.addCleanup(temporary.cleanup)
        self.tmp_path = Path(temporary.name)

    def fixture_files(self):
        samples = array("h")
        for index in range(10 * 16000):
            seconds = index / 16000
            value = 0.08 * math.sin(2 * math.pi * 400 * seconds)
            for start, frequency in [(2.0, 3200), (6.5, 3800)]:
                if start <= seconds < start + 0.4:
                    value += 0.5 * math.sin(2 * math.pi * frequency * seconds)
            samples.append(round(value * 32767))
        if sys.byteorder != "little":
            samples.byteswap()
        media = self.tmp_path / "合成 哨音.wav"
        with wave.open(str(media), "wb") as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(samples.tobytes())
        gt = self.tmp_path / "标注.json"
        gt.write_text("[2.0, 6.5]", encoding="utf-8")
        return media, gt


class TestGroundTruth(TemporaryFixtures):
    def test_json_numbers_and_objects_and_csv_headers(self):
        cases = [
            ("times.json", '[6.5, 2.0]'),
            ("objects.json", '[{"time_sec": 6.5, "label": "哨"}, {"time_sec": 2}]'),
            ("times.csv", "time_sec,label\n00:06.5,哨\n2.0,哨\n"),
            ("whistles.csv", "whistle_time_sec\n6.5\n00:02.0\n"),
        ]
        for name, content in cases:
            with self.subTest(name=name):
                path = self.tmp_path / name
                path.write_text(content, encoding="utf-8-sig")
                self.assertEqual(benchmark.load_ground_truth(path), [2.0, 6.5])
        self.assertEqual(benchmark.parse_time("12:03.5"), 723.5)

    def test_invalid_labels_fail_explicitly(self):
        for name, content in [
            ("bad.json", "{}"), ("bad.json", "[{\"label\": \"missing time\"}]"),
            ("bad.json", "[true]"), ("bad.json", "[NaN]"), ("bad.json", "[null]"),
            ("bad.csv", "other\n2\n"), ("bad.csv", "time_sec\n-1\n"),
            ("bad.csv", "time_sec\n00:60\n"), ("bad.csv", "time_sec\n1:02:03\n"),
            ("bad.csv", "time_sec,label\n,empty\n"), ("bad.txt", "[2]"),
        ]:
            with self.subTest(content=content):
                path = self.tmp_path / name
                path.write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError):
                    benchmark.load_ground_truth(path)


class TestMetrics(unittest.TestCase):
    def test_counts_rates_errors_and_timing_exactly(self):
        result = benchmark.compute_metrics([2, 6.5, 9], [2.125, 6.25, 8], 10, elapsed_sec=2)
        for key, expected in {"tp": 2, "fp": 1, "fn": 1, "gt_count": 3, "pred_count": 3,
                              "precision": 2 / 3, "recall": 2 / 3, "f1": 2 / 3,
                              "fp_per_hour": 360.0, "mean_abs_error_sec": 0.1875,
                              "median_abs_error_sec": 0.1875, "elapsed_sec": 2, "rtf": 0.2}.items():
            with self.subTest(metric=key):
                self.assertEqual(result[key], expected)
        self.assertEqual(result["matched_pairs"], [
            {"gt_time_sec": 2, "pred_time_sec": 2.125, "abs_error_sec": 0.125},
            {"gt_time_sec": 6.5, "pred_time_sec": 6.25, "abs_error_sec": 0.25},
        ])
        self.assertEqual(result["false_positives"], [8])
        self.assertEqual(result["false_negatives"], [9])

    def test_two_predictions_cannot_match_one_gt_twice(self):
        result = benchmark.compute_metrics([2], [2.125, 2.0625], 10)
        self.assertEqual((result["tp"], result["fp"], result["fn"]), (1, 1, 0))
        self.assertEqual(result["matched_pairs"][0]["pred_time_sec"], 2.0625)
        self.assertEqual(result["false_positives"], [2.125])

    def test_one_prediction_cannot_match_two_gt_and_duplicates_are_events(self):
        result = benchmark.compute_metrics([2.125, 2], [2.0625], 10)
        self.assertEqual((result["tp"], result["fp"], result["fn"]), (1, 0, 1))
        self.assertEqual(result["false_negatives"], [2.125])
        result = benchmark.compute_metrics([2, 2], [2, 2, 2], 10, tolerance=0)
        self.assertEqual((result["tp"], result["fp"], result["fn"]), (2, 1, 0))

    def test_greedy_global_nearest_rule_is_explicit(self):
        result = benchmark.compute_metrics([1, 1.25], [1.125, 0.75], 10)
        self.assertEqual((result["tp"], result["fp"], result["fn"]), (1, 1, 1))
        self.assertEqual(result["matched_pairs"][0]["pred_time_sec"], 1.125)

    def test_tolerance_is_inclusive_and_zero_requires_exact_time(self):
        for offset, expected in [(0.25, 1), (-0.25, 1), (0.250001, 0)]:
            with self.subTest(offset=offset):
                result = benchmark.compute_metrics([2], [2 + offset], 10)
                self.assertEqual(result["tp"], expected)
        self.assertEqual(benchmark.compute_metrics([2], [2.01], 10, tolerance=0)["tp"], 0)

    def test_empty_sets_and_no_tp_have_defined_results(self):
        for gt, pred, counts in [([], [], (0, 0, 0)), ([2], [], (0, 0, 1)),
                                  ([], [2], (0, 1, 0)), ([2], [8], (0, 1, 1))]:
            with self.subTest(gt=gt, pred=pred):
                result = benchmark.compute_metrics(gt, pred, 10)
                self.assertEqual((result["tp"], result["fp"], result["fn"]), counts)
                for field in ("precision", "recall", "f1"):
                    self.assertEqual(result[field], 0.0)
                self.assertIsNone(result["mean_abs_error_sec"])
                self.assertIsNone(result["median_abs_error_sec"])
                json.dumps(result, allow_nan=False)

    def test_invalid_metric_inputs_are_rejected(self):
        for kwargs in [{"duration_sec": 0}, {"duration_sec": float("inf")},
                       {"tolerance": -1}, {"tolerance": float("nan")},
                       {"elapsed_sec": -1}, {"ground_truth": [11]},
                       {"predictions": [11]}, {"predictions": [True]}]:
            with self.subTest(kwargs=kwargs):
                inputs = {"ground_truth": [2], "predictions": [2], "duration_sec": 10} | kwargs
                with self.assertRaises(ValueError):
                    benchmark.compute_metrics(**inputs)


class FixedDetector(WhistleDetector):
    info = DetectorInfo("fixed", "test", "whistle", "Fixture")

    def __init__(self, name, times):
        self.info = DetectorInfo(name, "test", "whistle", "Fixture", {"gain": 1})
        self.times = times
        self.received_params = None

    def detect(self, ctx, params=None, on_progress=None):
        self.received_params = dict(params)
        return [WhistleCandidate(value, 0.4, 0.9) for value in self.times]


class TestBenchmark(TemporaryFixtures):
    def test_baseline_ten_seconds_json_and_csv_end_to_end(self):
        media, gt = self.fixture_files()
        csv_gt = self.tmp_path / "标注.csv"
        csv_gt.write_text("whistle_time_sec\n00:02.0\n6.5\n", encoding="utf-8-sig")
        original_media = media.read_bytes()
        for labels in (gt, csv_gt):
            with self.subTest(format=labels.suffix):
                report = benchmark.run_benchmark(media, labels, ["baseline_narrowband"],
                    params={"baseline_narrowband": {"ratio_threshold": 0.45}})
                self.assertEqual(report["duration_sec"], 10.0)
                result = report["detectors"]["baseline_narrowband"]
                for key in ("precision", "recall", "f1"):
                    self.assertEqual(result[key], 1.0)
                self.assertEqual((result["tp"], result["fp"], result["fn"]), (2, 0, 0))
                self.assertEqual((result["gt_count"], result["pred_count"]), (2, 2))
                self.assertEqual(result["fp_per_hour"], 0.0)
                self.assertGreater(result["elapsed_sec"], 0)
                self.assertEqual(result["rtf"], result["elapsed_sec"] / 10)
                errors = [pair["abs_error_sec"] for pair in result["matched_pairs"]]
                self.assertTrue(all(error <= 0.25 for error in errors))
                self.assertEqual(result["mean_abs_error_sec"], statistics.mean(errors))
                self.assertEqual(result["median_abs_error_sec"], statistics.median(errors))
                self.assertEqual(result["params"]["whistle_ratio_threshold"], 0.45)
                self.assertNotIn("ratio_threshold", result["params"])
                json.dumps(report, allow_nan=False)
        self.assertEqual(media.read_bytes(), original_media)
        self.assertEqual(gt.read_text(encoding="utf-8"), "[2.0, 6.5]")

    def test_registered_models_keep_params_and_timing_separate(self):
        media, gt = self.fixture_files()
        registry = DetectorRegistry()
        first, second = FixedDetector("first", [2, 6.5]), FixedDetector("second", [2, 8])
        registry.register(first)
        registry.register(second)
        with patch.object(benchmark, "default_registry", registry), \
                patch.object(benchmark.time, "perf_counter", side_effect=[10, 12, 20, 21]):
            report = benchmark.run_benchmark(media, gt, ["first", "second"],
                params={"first": {"gain": 2}})
        a, b = (report["detectors"][key] for key in ("first", "second"))
        self.assertEqual((a["elapsed_sec"], a["rtf"], b["elapsed_sec"], b["rtf"]), (2, 0.2, 1, 0.1))
        self.assertEqual((a["tp"], b["tp"], b["fp"], b["fn"]), (2, 1, 1, 1))
        self.assertEqual(first.received_params, {"gain": 2})
        self.assertEqual(second.received_params, {"gain": 1})
        self.assertEqual(first.info.default_params, {"gain": 1})

    def test_cli_external_worker_and_both_report_files(self):
        media, gt = self.fixture_files()
        worker = self.tmp_path / "模型 echo worker.py"
        worker.write_text(textwrap.dedent('''
            import json, sys
            request = json.loads(sys.stdin.readline())
            assert sys.stdin.readline() == ""
            assert request["duration_sec"] == 10
            assert request["params"] == {"gain": 2}
            assert request["media_path"].endswith(".wav")
            print(json.dumps([{"whistle_time_sec": t, "duration_sec": 0.4,
                               "confidence": 0.9} for t in [2.125, 6.375, 8.0]]))
        '''), encoding="utf-8")
        argv = [sys.executable, "-B", str(worker)]
        command = subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)
        self.assertEqual(benchmark.split_command(command), argv)
        markdown, metrics = self.tmp_path / "报告.md", self.tmp_path / "指标.json"
        process = subprocess.run([
            sys.executable, "-B", str(ROOT / "scripts/benchmark_whistle.py"),
            "--media", str(media), "--ground-truth", str(gt),
            "--subprocess-cmd", "echo=" + command,
            "--subprocess-cmd", "echo2=" + command,
            "--params-json", '{"echo": {"gain": 2}, "echo2": {"gain": 2}}',
            "--output-md", str(markdown), "--output-json", str(metrics),
        ], cwd=str(self.tmp_path), capture_output=True, text=True, encoding="utf-8",
            env=os.environ | {"PYTHONDONTWRITEBYTECODE": "1", "PYTHONIOENCODING": "utf-8"},
            timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(process.returncode, 0, process.stderr)
        report = json.loads(metrics.read_text(encoding="utf-8"))
        self.assertEqual(set(report["detectors"]), {"baseline_narrowband", "echo", "echo2"})
        for name in ("echo", "echo2"):
            result = report["detectors"][name]
            self.assertEqual((result["tp"], result["fp"], result["fn"]), (2, 1, 0))
            self.assertEqual((result["precision"], result["recall"], result["f1"]), (2 / 3, 1, 0.8))
            self.assertEqual(result["fp_per_hour"], 360)
            self.assertEqual(result["mean_abs_error_sec"], 0.125)
            self.assertEqual(result["command"], argv)
            self.assertEqual(result["rtf"], result["elapsed_sec"] / 10)
        text = markdown.read_text(encoding="utf-8")
        for field in report["detectors"]["echo"]:
            if field not in ("command", "params", "version", "matched_pairs"):
                self.assertIn(field, text)
        self.assertIn("| gt_time_sec | pred_time_sec | abs_error_sec |", text)
        self.assertIn("echo2", process.stdout)
        self.assertEqual(benchmark.default_registry.list("whistle")[0].name, "baseline_narrowband")

    def test_bad_options_do_not_execute_detectors(self):
        media, gt = self.fixture_files()
        cases = [
            {"detector_names": ["missing"]}, {"detector_names": ["fallback_window"]},
            {"params": []}, {"params": {"baseline_narrowband": 3}},
            {"params": {"typo": {}}}, {"tolerance": -0.1},
            {"params": {"baseline_narrowband": {"ratio_threshold": 0.4, "whistle_ratio_threshold": 0.5}}},
            {"subprocess_commands": ["missing-equals"]},
            {"subprocess_commands": ["worker="]},
            {"subprocess_commands": ["baseline_narrowband=python worker.py"]},
            {"subprocess_commands": ["echo=python a.py", "echo=python b.py"]},
        ]
        for options in cases:
            with self.subTest(options=options), patch.object(benchmark, "probe_media") as probe:
                with self.assertRaises(ValueError):
                    benchmark.run_benchmark(**({"media": media, "ground_truth": gt,
                        "detector_names": ["baseline_narrowband"]} | options))
                probe.assert_not_called()

    def test_unknown_zero_duration_and_gt_outside_media_are_rejected(self):
        media, gt = self.fixture_files()
        metadata = benchmark.probe_media(media)
        for duration in (None, 0.0, float("nan")):
            with self.subTest(duration=duration), patch.object(benchmark, "probe_media") as probe:
                probe.return_value = metadata.__class__(**(metadata.__dict__ | {"duration_sec": duration}))
                with self.assertRaises(ValueError):
                    benchmark.run_benchmark(media, gt, ["baseline_narrowband"])
        gt.write_text("[11]", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "exceeds media"):
            benchmark.run_benchmark(media, gt, ["baseline_narrowband"])

    def test_cli_protects_inputs_and_distinct_report_paths(self):
        media, gt = self.fixture_files()
        output = self.tmp_path / "report.txt"
        original = media.read_bytes(), gt.read_bytes()
        for paths in [("--output-md", str(media)), ("--output-json", str(gt)),
                      ("--output-md", str(output), "--output-json", str(output))]:
            with self.subTest(paths=paths), redirect_stderr(io.StringIO()), \
                    redirect_stdout(io.StringIO()), patch.object(benchmark, "run_benchmark") as run:
                with self.assertRaises(SystemExit) as error:
                    benchmark.main(["--media", str(media), "--ground-truth", str(gt), *paths])
                self.assertEqual(error.exception.code, 2)
                run.assert_not_called()
        self.assertEqual((media.read_bytes(), gt.read_bytes()), original)
        self.assertFalse(output.exists())

    def test_worker_failure_is_reported_without_success_outputs(self):
        media, gt = self.fixture_files()
        worker = self.tmp_path / "failure.py"
        worker.write_text("import sys\nprint('worker failed', file=sys.stderr)\nsys.exit(7)\n", encoding="utf-8")
        argv = [sys.executable, "-B", str(worker)]
        command = subprocess.list2cmdline(argv) if os.name == "nt" else shlex.join(argv)
        output = self.tmp_path / "failed.json"
        with redirect_stderr(io.StringIO()) as errors, redirect_stdout(io.StringIO()):
            with self.assertRaises(SystemExit) as exit_code:
                benchmark.main(["--media", str(media), "--ground-truth", str(gt),
                                "--detectors", "failure", "--subprocess-cmd", "failure=" + command,
                                "--output-json", str(output)])
        self.assertEqual(exit_code.exception.code, 2)
        self.assertIn("exited with code 7: worker failed", errors.getvalue())
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
