"""Extract the static backbone and gate publication on waveform parity."""
import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import onnx
from onnx import helper, numpy_helper

from .eval_harness import session
from .mel_frontend import (FRAME_MN10_CONFIG, build_hann_window, build_kaldi_mel_filterbank,
                           compute_log_mel, to_b1ft)
from .noise_mixer import RATE, mix_at_snr, read_audio

SOURCE = Path("models/frame_mn10.onnx")
BACKBONE = "frame_mn10_mel.onnx"
INPUT = [1, 1, 128, 1000]
OUTPUT = [1, 250, 1]
SAMPLES = 10 * RATE


def sha256(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save_json(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf8")


def cases(seed=42):
    rng = np.random.default_rng(seed)
    t = np.arange(SAMPLES) / RATE
    yield "silence", np.zeros(SAMPLES, np.float32)
    tone = .2 * np.sin(2 * np.pi * 3200 * t) + rng.normal(0, .02, SAMPLES)
    yield "tone_3200hz_noisy", tone.astype(np.float32)
    clean = np.zeros(SAMPLES, np.float32)
    for i, freq in zip((1, 4, 7), (2800, 3400, 4000)):
        clean[i * RATE:i * RATE + 4000] = .2 * np.sin(2 * np.pi * freq * t[:4000])
    yield "multi_burst_snr0", mix_at_snr(clean, rng.normal(size=SAMPLES), 0, event_times_sec=[1, 4, 7])


def audio_window(path):
    pcm = read_audio(path)[:SAMPLES]
    return np.pad(pcm, (0, SAMPLES - len(pcm)))


def max_error(a, b, limit=1e-4):
    if a.shape != b.shape:
        raise ValueError(f"Shape mismatch {a.shape} vs {b.shape}")
    error = float(np.max(np.abs(a - b)))
    if not error < limit:
        raise ValueError(f"Maximum absolute error {error} exceeds strict bound {limit}")
    return error


def extract(model):
    graph = model.graph
    weights = {v.name: v for v in graph.initializer}
    nodes = {n.output[0]: n for n in graph.node}
    stft, = [n for n in graph.node if n.op_type == "STFT"]
    boundary = next(n for n in graph.node if n.op_type == "Conv").input[0]
    cursor = boundary
    for op in ("Unsqueeze", "Div", "Add", "Log", "Clip"):
        if nodes[cursor].op_type != op:
            raise ValueError(f"Expected {op} before backbone")
        cursor = nodes[cursor].input[0]
    bank = weights[nodes[cursor].input[0]]
    errors = dict(mel_filterbank=max_error(numpy_helper.to_array(bank), build_kaldi_mel_filterbank(), 1e-5),
                  hann_window=max_error(numpy_helper.to_array(weights[stft.input[2]]), build_hann_window(), 1e-5))

    graph.value_info.append(helper.make_tensor_value_info(boundary, onnx.TensorProto.FLOAT, INPUT))
    backbone = onnx.utils.Extractor(model).extract_model([boundary], ["logits"])
    core = backbone.graph
    core.input[0].name = "mel"
    for node in core.node:
        for i, name in enumerate(node.input):
            if name == boundary:
                node.input[i] = "mel"
    core.output[0].CopyFrom(helper.make_tensor_value_info("logits", onnx.TensorProto.FLOAT, OUTPUT))
    onnx.checker.check_model(backbone, full_check=True)
    return backbone, errors


def export(output_dir, source=SOURCE):
    backbone, errors = extract(onnx.load(source))
    wave = session(source)
    output_dir.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output_dir) as tmp:
        path = Path(tmp) / BACKBONE
        onnx.save(backbone, path)
        core = session(path)
        checks = {}
        for name, pcm in cases():
            ref, = wave.run(None, {"waveform": pcm[None]})
            logits, = core.run(None, {"mel": to_b1ft(compute_log_mel(pcm))})
            checks[name] = max_error(ref, logits)
        meta = dict(input_kind="log_mel", input_layout="B1FT", input_name="mel", input_shape=INPUT,
                    output_name="logits", output_layout="BTC", output_shape=OUTPUT,
                    output_activation="sigmoid", target_class_indices=[0], frame_step_sec=.04,
                    source_waveform_onnx_sha256=sha256(source), sha256=sha256(path),
                    frontend=asdict(FRAME_MN10_CONFIG), weight_errors=errors, logits_errors=checks)
        sidecar = path.with_suffix(".meta.json")
        save_json(sidecar, meta)
        path.replace(output_dir / path.name)
        sidecar.replace(output_dir / sidecar.name)
    return meta


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-path", type=Path, default=SOURCE)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    meta = export(args.output_dir, args.model_path)
    print(meta["weight_errors"], meta["logits_errors"])


if __name__ == "__main__":
    main()
