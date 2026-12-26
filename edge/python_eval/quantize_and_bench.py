"""Static ORT quantization, host comparisons and portable RK3588 conversion."""
import argparse
import json
import platform
import shutil
import subprocess
import sys
from pathlib import Path
from time import perf_counter

import numpy as np
import onnx
from onnxruntime.quantization import CalibrationDataReader, QuantFormat, QuantType, quantize_static

from .eval_harness import infer_audio, read_gt, session, sigmoid, sweep_thresholds
from .export_mel_backbone import BACKBONE, SOURCE, SAMPLES, audio_window, cases, save_json, sha256
from .mel_frontend import compute_log_mel, to_b1ft
from .noise_mixer import RATE, read_audio

CONVERTER = '''"""Run this script inside the copied package on Linux x86_64 with RKNN Toolkit2."""
import json
import os
from pathlib import Path

from rknn.api import RKNN

os.chdir(Path(__file__).resolve().parent)
config = json.loads(Path("rknn_export_config.json").read_text("utf8"))
plan = json.loads(Path("rknn_export_plan.json").read_text("utf8"))


def check(code):
    if code != 0:
        raise RuntimeError(f"RKNN conversion failed with code {code}")


rknn = RKNN()
try:
    check(rknn.config(**config))
    check(rknn.load_onnx(model=plan["model"]))
    check(rknn.build(do_quantization=True, dataset=plan["dataset"]))
    check(rknn.export_rknn(plan["output"]))
finally:
    rknn.release()
'''


class Reader(CalibrationDataReader):
    def __init__(self, data):
        self.samples = iter(data)

    def get_next(self):
        value = next(self.samples, None)
        return None if value is None else {"mel": value}


def calibrate(count, audio):
    rng = np.random.default_rng(42)
    data = [to_b1ft(compute_log_mel(audio_window(path))) for path in audio]
    t = np.arange(SAMPLES) / RATE
    data.append(to_b1ft(compute_log_mel(np.zeros(SAMPLES, np.float32))))
    for i in range(1, count):
        pcm = rng.normal(0, rng.uniform(.003, .12), len(t))
        if i % 4:
            start = rng.uniform(0, 9)
            mask = (t >= start) & (t < start + rng.uniform(.12, 1))
            pcm[mask] += rng.uniform(.05, .45) * np.sin(2 * np.pi * rng.uniform(2800, 4000) * t[mask])
        data.append(to_b1ft(compute_log_mel(np.clip(pcm, -1, 1))))
    return data


def prepare_rknn(root, backbone, data, dry_run):
    if backbone.resolve() != (root / BACKBONE).resolve():
        shutil.copyfile(backbone, root / BACKBONE)
    folder = root / "calibration"
    folder.mkdir(exist_ok=True)
    names = []
    for i, sample in enumerate(data):
        path = folder / f"{i:03}.npy"
        np.save(path, sample)
        names.append(path.relative_to(root).as_posix())
    (root / "dataset.txt").write_text("\n".join(names) + "\n", "utf8")
    config = dict(target_platform="rk3588", quantized_dtype="asymmetric_quantized-8",
                  mean_values=None, std_values=None)
    save_json(root / "rknn_export_config.json", config)
    plan = dict(model=BACKBONE, dataset="dataset.txt", output="frame_mn10_mel_int8.rknn",
                status="pending_linux_rknn_toolkit2")
    script = root / "convert_to_rknn.py"
    script.write_text(CONVERTER, "utf8")
    save_json(root / "rknn_export_plan.json", plan)
    if not dry_run and platform.system() == "Linux" and platform.machine() == "x86_64":
        try:
            import rknn.api
        except ImportError:
            return plan["status"]
        subprocess.run([sys.executable, str(script)], check=True)
        plan["status"] = "converted_pending_device_benchmark"
        save_json(root / "rknn_export_plan.json", plan)
    return plan["status"]


def measure(model, samples, runs):
    key = model.get_inputs()[0].name
    feeds = [{key: x} for x in samples]
    outputs = [model.run(None, feed)[0] for feed in feeds]
    start = perf_counter()
    for _ in range(runs):
        for feed in feeds:
            model.run(None, feed)
    return np.concatenate(outputs).astype(np.float64).ravel(), (perf_counter() - start) * 1000 / (runs * len(feeds))


def compare(ref, values):
    diff = abs(ref - values)
    return dict(logits_max_abs_err=float(diff.max()), logits_mae=float(diff.mean()),
                probs_max_abs_err=float(abs(sigmoid(ref) - sigmoid(values)).max()),
                cosine_similarity=float(ref @ values / (np.linalg.norm(ref) * np.linalg.norm(values))))


def benchmark(root, backbone, source=SOURCE, count=16, audio=None, ground_truth=None,
              dry_run=False, format_name="QDQ", runs=5, calibration_audio=()):
    if count < 1 or runs < 1 or ground_truth and not audio:
        raise ValueError("Expected positive counts and audio for annotations")
    meta = json.loads(backbone.with_suffix(".meta.json").read_text("utf8"))
    if meta["sha256"] != sha256(backbone) or meta["source_waveform_onnx_sha256"] != sha256(source):
        raise ValueError("Backbone or waveform model SHA-256 mismatch")
    root.mkdir(parents=True, exist_ok=True)
    data = calibrate(count, calibration_audio)
    path = root / "frame_mn10_mel_int8.onnx"
    # Pass a proto to avoid ORT's sibling -inferred.onnx on non-ASCII Windows paths.
    quantize_static(onnx.load(backbone), str(path), Reader(data), quant_format=QuantFormat[format_name],
                    op_types_to_quantize=["Conv", "MatMul", "Gemm"],
                    activation_type=QuantType.QUInt8, weight_type=QuantType.QInt8, per_channel=True)
    meta.pop("logits_errors", None)
    meta.update(sha256=sha256(path), source_mel_sha256=sha256(backbone), quant_format=format_name,
                calibration_count=len(data))
    status = prepare_rknn(root, backbone, data, dry_run)
    pcm = [x for _, x in cases(43)]
    features = [to_b1ft(compute_log_mel(x)) for x in pcm]
    models = {"FP32 Waveform ONNX": source, "FP32 Pure-Mel ONNX": backbone, "INT8 Pure-Mel ONNX": path}
    rows, outputs = {}, {}
    if ground_truth:
        signal, gt = read_audio(audio), read_gt(ground_truth)
    for label, file in models.items():
        model = session(file)
        samples = [x[None] for x in pcm] if file == source else features
        outputs[label], ms = measure(model, samples, runs)
        row = dict(latency_ms=ms, size_mb=file.stat().st_size / 1e6)
        if ground_truth:
            times, probs, _ = infer_audio(model, signal)
            metrics = sweep_thresholds(times, probs, gt, len(signal) / RATE, thresholds=[.5])["best_f1"]
            row.update({k: metrics[k] for k in ("recall", "f1", "fa_per_hour")})
        rows[label] = row
    for label, values in outputs.items():
        rows[label].update(compare(outputs["FP32 Pure-Mel ONNX"], values))
    meta["benchmark"] = rows["INT8 Pure-Mel ONNX"]
    save_json(path.with_suffix(".meta.json"), meta)
    rows["INT8 RKNN (RK3588)"] = dict(status=status)
    report = dict(quant_format=format_name, calibration_count=len(data), runs_per_case=runs, seed=43,
                  reference="FP32 Pure-Mel ONNX", models=rows)
    columns = list(rows["FP32 Pure-Mel ONNX"])
    lines = ["# CPU ONNX Runtime / RK3588", "",
             "Reference: FP32 Pure-Mel ONNX. One CPU thread, warm runs, model only. Event onset = 0.5.",
             "", "|Model|" + "|".join(columns) + "|Status|", "|---" * (len(columns) + 2) + "|"]
    for label, row in rows.items():
        cells = [f"{row[k]:.7g}" if k in row else "—" for k in columns]
        lines.append("|" + "|".join([label, *cells, row.get("status", "measured")]) + "|")
    save_json(root / "quant_benchmark.json", report)
    (root / "quant_benchmark.md").write_text("\n".join(lines) + "\n", "utf8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mel-model", type=Path, required=True)
    parser.add_argument("--waveform-model", type=Path, default=SOURCE)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--calibration-count", type=int, default=16)
    parser.add_argument("--calibration-audio", type=Path, action="append", default=[])
    parser.add_argument("--audio", type=Path)
    parser.add_argument("--ground-truth", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--format", choices=["QDQ", "QOperator"], default="QDQ")
    parser.add_argument("--runs", type=int, default=5)
    args = parser.parse_args()
    print(benchmark(args.output_dir, args.mel_model, args.waveform_model, args.calibration_count,
                    args.audio, args.ground_truth, args.dry_run, args.format, args.runs, args.calibration_audio))
