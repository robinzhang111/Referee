"""Compare synthetic and match calibration and score annotated recordings on CPU."""
import argparse
import json
from pathlib import Path

import numpy as np
import onnx
from onnxruntime.quantization import QuantFormat, QuantType, quantize_static

from .eval_harness import infer_audio, read_gt, session, sweep_thresholds
from .export_mel_backbone import BACKBONE, SAMPLES, save_json, sha256
from .mel_frontend import compute_log_mel, to_b1ft
from .noise_mixer import RATE, SNR_LEVELS, mix_at_snr, read_audio
from .quantize_and_bench import Reader, calibrate, compare, prepare_rknn


def load_tracks(manifest):
    tracks = {}
    for item in json.loads(manifest.read_text("utf8"))["media"]:
        path = Path(item["path"])
        if not item["media_exists"] or not path.is_file():
            continue
        pcm = read_audio(path)
        gt = read_gt(manifest.parent / item["gt_csv"])
        if not len(pcm) or any(t >= len(pcm) / RATE for t in gt):
            raise ValueError(f"Empty audio or out-of-range annotation: {path}")
        tracks[item["media_id"]] = pcm, gt
    if not any(gt for _, gt in tracks.values()):
        raise ValueError("No available recording with positive annotations")
    return tracks


def features(pcm):
    return to_b1ft(compute_log_mel(np.pad(pcm, (0, SAMPLES - len(pcm)))))


def sample_windows(tracks, count):
    if count < len(tracks):
        raise ValueError("Need at least one calibration window per recording")
    data, evaluation, windows, probes = [], [], [], []
    for i, (mid, (pcm, gt)) in enumerate(tracks.items()):
        n = count // len(tracks) + int(i < count % len(tracks))
        # Reserve an edge block for error measurement, keeping the whistle in calibration.
        last = max(0, len(pcm) - SAMPLES)
        probe = 0 if gt and gt[0] >= 10 else last
        lo, hi = 0, last
        if len(pcm) >= 2 * SAMPLES:
            if probe == 0:
                lo = SAMPLES
            else:
                hi -= SAMPLES
        evaluation.append(features(pcm[probe:probe + SAMPLES]))
        probes.append(dict(media_id=mid, start_sec=probe / RATE, held_out=len(pcm) >= 2 * SAMPLES))
        starts = np.linspace(lo, hi, n, dtype=int)
        for t in gt:
            center = round(t * RATE) - SAMPLES // 2
            starts[np.argmin(abs(starts - center))] = np.clip(center, lo, hi)
        for start in starts:
            data.append(features(pcm[start:start + SAMPLES]))
            windows.append(dict(media_id=mid, start_sec=float(start / RATE)))
    return data, evaluation, windows, probes


def background(tracks, target):
    # Prefer another recording. Keep a one-second guard around annotated peaks.
    candidates = []
    for mid, (pcm, gt) in tracks.items():
        left = 0
        for t in [*gt, len(pcm) / RATE + 1]:
            right = min(len(pcm), round((t - 1) * RATE))
            start = max(left, right - SAMPLES)
            if right > start and pcm[start:right].any():
                candidates.append((mid != target, right - start, mid, start, right))
            left = round((t + 1) * RATE)
    if not candidates:
        raise ValueError("No non-silent background away from annotations")
    _, _, mid, start, end = max(candidates)
    return tracks[mid][0][start:end], dict(media_id=mid, start_sec=start / RATE, end_sec=end / RATE)


def quantize(backbone, path, data):
    quantize_static(onnx.load(backbone), str(path), Reader(data), quant_format=QuantFormat.QDQ,
                    op_types_to_quantize=["Conv", "MatMul", "Gemm"],
                    activation_type=QuantType.QUInt8, weight_type=QuantType.QInt8, per_channel=True)
    return session(path)


def logits(model, samples):
    return np.concatenate([model.run(["logits"], {"mel": x})[0] for x in samples]).astype(np.float64).ravel()


def evaluate(models, tracks):
    results = {}
    for mid, (clean, gt) in tracks.items():
        if not gt:
            continue
        noise, source = background(tracks, mid)
        duration = len(clean) / RATE
        levels = {}
        for level in (None, *SNR_LEVELS):
            key = "clean" if level is None else f"{level:g}"
            pcm = clean if level is None else mix_at_snr(clean, noise, level, event_times_sec=gt)
            levels[key] = {}
            for name, model in models.items():
                times, probs, _ = infer_audio(model, pcm)
                levels[key][name] = sweep_thresholds(times, probs, gt, duration)
        results[mid] = dict(duration_sec=duration, gt=gt, noise=source, levels=levels)
    return results


def markdown(report):
    lines = ["# 真实比赛量化基准", "", "## 相对 FP32 的误差", "",
             "|INT8 校准|Logits MAE|最大概率绝对误差|余弦相似度|", "|---|---:|---:|---:|"]
    for name, row in report["errors"].items():
        lines.append(f"|{name}|{row['logits_mae']:.6f}|{row['probs_max_abs_err']:.6f}|"
                     f"{row['cosine_similarity']:.6f}|")
    for mid, result in report["matches"].items():
        lines += ["", f"## {mid} · {result['duration_sec']:.3f} s · {len(result['gt'])} 个正例", "",
                  "按 F1 最大、误报最少选点。末列为 FA/h ≤ 2 时的最高召回，— 表示无可行点。", "",
                  "|SNR dB|模型|阈值|Recall|F1|FA/h|Recall @ ≤2 FA/h|",
                  "|---|---|---:|---:|---:|---:|---:|"]
        for level, models in result["levels"].items():
            for name, sweep in models.items():
                best = sweep["best_f1"]
                target = sweep["best_recall_at_target_fa"]
                recall = f"{target['recall']:.3f}" if target else "—"
                lines.append(f"|{level}|{name}|{best['onset_threshold']:.2f}|{best['recall']:.3f}|"
                             f"{best['f1']:.3f}|{best['fa_per_hour']:.3f}|{recall}|")
    return "\n".join(lines) + "\n"


def benchmark(manifest, backbone, output_dir, count=16):
    tracks = load_tracks(manifest)
    data, probes, windows, probe_info = sample_windows(tracks, count)
    output_dir.mkdir(parents=True, exist_ok=True)
    fp32 = session(backbone)
    reference = logits(fp32, probes)
    synthetic = quantize(backbone, output_dir / "frame_mn10_mel_int8.onnx", calibrate(count, ()))
    real = quantize(backbone, output_dir / "frame_mn10_mel_int8_realcal.onnx", data)
    rknn_status = prepare_rknn(output_dir, backbone, data, dry_run=True)
    errors = dict(synthetic=compare(reference, logits(synthetic, probes)),
                  real=compare(reference, logits(real, probes)))
    report = dict(schema_version="1.0", source_mel_sha256=sha256(backbone), seed=42,
                  calibration_count=count, calibration_windows=windows, error_windows=probe_info,
                  rknn_status=rknn_status, errors=errors,
                  matches=evaluate({"FP32": fp32, "INT8": real}, tracks))
    save_json(output_dir / "real_match_benchmark.json", report)
    (output_dir / "real_match_benchmark.md").write_text(markdown(report), encoding="utf8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--backbone", type=Path, default=Path("data/edge_phase1_artifacts") / BACKBONE)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--count", type=int, default=16)
    args = parser.parse_args()
    benchmark(args.manifest, args.backbone, args.output_dir, args.count)
