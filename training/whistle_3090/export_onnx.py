"""Export local upstream or basketball checkpoints to WO-006 waveform ONNX."""

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

import numpy as np

MODELS = {
    "frame_mn10": dict(output_layout="BTC", win_length=400, n_mels=128,
                       fmax=7000.0, frame_step_sec=.04),
    "ced_tiny": dict(output_layout="BC", win_length=512, n_mels=64,
                     fmax=8000.0, frame_step_sec=None),
}
WHISTLE_SLOT = 396
ATOL = 1e-4


def model_metadata(name, binary=False):
    # input_layout and mel_scale are schema fields; waveform graphs own their frontend.
    return dict(model_name=f"onnx_{name}", input_kind="waveform", input_layout="B1FT",
                output_activation="sigmoid", sample_rate=16000, n_fft=512, hop_length=160,
                fmin=0.0, mel_scale="htk", target_class_indices=[0 if binary else WHISTLE_SLOT],
                input_name="waveform", output_name="logits", **MODELS[name])


def waveform_samples(name):
    return 160000 if name == "frame_mn10" else 32000


def sha256(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def write_json(path, content):
    path.write_text(json.dumps(content, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8")


def write_metadata(path, name, *, binary, provenance):
    metadata = model_metadata(name, binary) | {"sha256": sha256(path)}
    write_json(path.with_suffix(".meta.json"), metadata)
    write_json(path.with_suffix(".training.meta.json"), provenance | {"sha256": metadata["sha256"]})


def read_audioset_labels(path):
    with Path(path).open(encoding="utf-8-sig", newline="") as stream:
        rows = sorted((int(row["index"]), row["display_name"].strip()) for row in csv.DictReader(stream))
    if [index for index, _ in rows] != list(range(527)):
        raise ValueError("AudioSet label CSV must contain indices 0–526 exactly once")
    return [label for _, label in rows]


def class_mapping(native_labels, audioset_labels):
    """Return upstream indices in WO-006 order; -1 marks an unavailable class."""
    labels = [label.strip().casefold() for label in native_labels]
    if len(set(labels)) != len(labels):
        raise ValueError("Duplicate labels in upstream class order")
    ordered = list(audioset_labels)
    if len(ordered) != 527 or ordered.count("Whistle") != 1:
        raise ValueError("Expected 527 AudioSet labels including Whistle")
    official_index = ordered.index("Whistle")
    ordered[WHISTLE_SLOT], ordered[official_index] = ordered[official_index], ordered[WHISTLE_SLOT]
    lookup = {label: index for index, label in enumerate(labels)}
    indices = [lookup.get(label.strip().casefold(), -1) for label in ordered]
    if indices[WHISTLE_SLOT] < 0:
        raise ValueError("Upstream model does not contain the Whistle class")
    return indices, ordered


def check_outputs(reference, actual, *, atol=ATOL):
    expected, observed = np.asarray(reference), np.asarray(actual)
    if expected.shape != observed.shape or expected.size == 0:
        raise RuntimeError(f"Incompatible output shapes: {expected.shape} and {observed.shape}")
    if not np.isfinite(expected).all() or not np.isfinite(observed).all():
        raise RuntimeError("Model output has non-finite values")
    error = float(np.abs(expected.astype(np.float64) - observed).max())
    if error >= atol:
        raise RuntimeError(f"Maximum absolute error {error:.8g} must be < {atol:g}")
    return error


def build_model(name, source, weights, audioset_labels=None, *, binary=False):
    """Build one upstream architecture per process (both repositories use 'models')."""
    import torch
    import torchaudio
    from torch import nn
    from torch.nn import functional as F

    source = Path(source).resolve()
    if not (source / "models").is_dir():
        raise ValueError(f"Expected an upstream source checkout with models/: {source}")
    sys.path.insert(0, str(source))
    try:
        if name == "frame_mn10":
            from data_util.audioset_classes import as_strong_train_classes
            from models.frame_mn.Frame_MN_wrapper import FrameMNWrapper
            from models.prediction_wrapper import PredictionsWrapper

            native_labels = as_strong_train_classes
            base = FrameMNWrapper(1.0)
            embed_dim = base.state_dict()["frame_mn.features.16.1.bias"].numel()
            core = PredictionsWrapper(base, n_classes_strong=len(native_labels), embed_dim=embed_dim)
            native_front = base.mel
            mel, _ = torchaudio.compliance.kaldi.get_mel_banks(128, 512, 16000, 0, 7000,
                                                             100.0, -500.0, 1.0)
            mel = F.pad(mel, (0, 1)).T
            window = torch.hann_window(400, periodic=False)
            window = F.pad(window, (56, 56))
            original_head = core.strong_head
            top = core.model.frame_mn.features[-1]
        else:
            from models import ced_tiny

            native_labels = audioset_labels
            core = ced_tiny(pretrained=False, pooling="logit")
            native_front = core.front_end
            mel = native_front[0].mel_scale.fb.detach().clone()
            window = torch.hann_window(512)
            original_head = core.outputlayer[-1]
            top = core.blocks[-1]
    finally:
        sys.path.pop(0)

    is_frame = name == "frame_mn10"
    if weights is not None:
        checkpoint = torch.load(weights, map_location="cpu", weights_only=True)
        state = checkpoint.get("model", checkpoint)
        # Upstream CED can omit fixed torchaudio buffers from its checkpoint.
        if is_frame:
            core.load_state_dict(state, strict=True)
        else:
            missing, extra = nn.Module.load_state_dict(core, state, strict=False)
            if extra or any(not key.startswith("front_end.") for key in missing):
                raise ValueError(f"Unexpected CED checkpoint keys: missing={missing}, extra={extra}")

    order = output_labels = None
    if binary:
        head = nn.Linear(original_head.in_features, 1)
        if weights is not None:
            index = list(native_labels).index("Whistle")
            with torch.no_grad():
                head.weight.copy_(original_head.weight[index:index + 1])
                head.bias.copy_(original_head.bias[index:index + 1])
        if is_frame:
            core.strong_head = head
        else:
            core.outputlayer[-1] = head
    else:
        order, output_labels = class_mapping(native_labels, audioset_labels)
        head = original_head

    class WaveformModel(nn.Module):
        def __init__(self):
            super().__init__()
            self.core = core
            self.register_buffer("window", window)
            self.register_buffer("mel", mel)
            self.register_buffer("order", torch.tensor(
                [i if i >= 0 else len(native_labels) for i in order], dtype=torch.int64)
                if order is not None else None)

        def scores(self, features):
            if is_frame:
                logits = self.core(features[:, None])[0].transpose(1, 2)
            else:
                logits = self.core.forward_spectrogram(features)
            if self.order is not None:
                logits = torch.cat((logits, torch.full_like(logits[..., :1], -30.0)), dim=-1)
                logits = logits.index_select(-1, self.order)
            return logits

        def native(self, waveform):
            features = native_front(waveform)
            return self.scores(features[:, 0] if is_frame else features)

        def forward(self, waveform):
            if is_frame:
                waveform = waveform[:, 1:] - .97 * waveform[:, :-1]
            padded = F.pad(waveform[:, None], (256, 256), mode="reflect")[:, 0]
            # Explicit padding and real/imag STFT export directly to ONNX opset 17.
            spectrum = torch.stft(padded, 512, hop_length=160, win_length=512,
                                  window=self.window, center=False, return_complex=False)
            power = spectrum.square().sum(dim=-1)
            features = torch.matmul(self.mel.T, power)
            if is_frame:
                features = (features.clamp_min(1e-7).log() + 4.5) / 5
            else:
                features = 10 * features.clamp_min(1e-10).log10()
                features = torch.maximum(features, features.amax(dim=(-2, -1), keepdim=True) - 120)
            return self.scores(features)

    return WaveformModel(), head, top, order, output_labels


def export_model(model, name, output_dir, *, binary, provenance, example=None):
    import onnx
    import onnxruntime as ort
    import torch

    output_dir = Path(output_dir)
    path = output_dir / f"{name}.onnx"
    destinations = (path, path.with_suffix(".meta.json"), path.with_suffix(".training.meta.json"))
    if any(item.exists() for item in destinations):
        raise FileExistsError(f"Use a new output directory; export exists: {path}")
    output_dir.mkdir(parents=True, exist_ok=True)
    model = model.cpu().float().eval()
    samples = waveform_samples(name)
    rng = np.random.default_rng(42)
    time = np.arange(samples) / 16000
    signal = .02 * rng.standard_normal(samples)
    signal[samples // 3:samples // 2] += .15 * np.sin(2 * np.pi * 3200 * time[samples // 3:samples // 2])
    cases = [torch.from_numpy(signal.astype(np.float32)[None]), torch.zeros(1, samples)]
    if example is not None:
        cases.append(torch.as_tensor(example, dtype=torch.float32).reshape(1, samples))
    expected_shape = ((1, 250, 1 if binary else 527) if name == "frame_mn10"
                      else (1, 1 if binary else 527))
    native_errors, ort_errors = [], []
    with TemporaryDirectory(dir=output_dir) as staging, torch.inference_mode():
        temporary = Path(staging) / path.name
        torch.onnx.export(model, (cases[0],), str(temporary), opset_version=17, dynamo=False,
                          input_names=["waveform"], output_names=["logits"])
        onnx.checker.check_model(str(temporary))
        session = ort.InferenceSession(str(temporary), providers=["CPUExecutionProvider"])
        for waveform in cases:
            expected = model(waveform).numpy()
            if expected.shape != expected_shape:
                raise RuntimeError(f"Expected {expected_shape}, got {expected.shape}")
            native_errors.append(check_outputs(model.native(waveform).numpy(), expected, atol=1e-3))
            observed = session.run(["logits"], {"waveform": waveform.numpy()})[0]
            ort_errors.append(check_outputs(expected, observed))
        write_metadata(temporary, name, binary=binary, provenance=provenance | {
            "onnx_max_abs_error": max(ort_errors), "native_max_abs_error": max(native_errors),
            "validation_inputs": len(cases), "onnx_opset": 17,
        })
        published = []
        try:
            for item in destinations:
                os.link(Path(staging) / item.name, item)
                published.append(item)
        except OSError:
            for item in published:
                item.unlink()
            raise
    print(f"{path}: ORT max absolute error {max(ort_errors):.8g}")
    return path


def model_arguments(parser):
    parser.add_argument("--model", choices=MODELS, required=True)
    parser.add_argument("--source", required=True, type=Path, help="Local PretrainedSED or CED checkout")
    parser.add_argument("--weights", type=Path, help="Local official upstream weights")
    parser.add_argument("--audioset-labels", required=True, type=Path, help="Official class_labels_indices.csv")
    parser.add_argument("--output-dir", required=True, type=Path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    model_arguments(parser)
    parser.add_argument("--checkpoint", type=Path, help="Export a fine-tuned best.pt instead of upstream weights")
    args = parser.parse_args(argv)
    if (args.weights is None) == (args.checkpoint is None):
        parser.error("Provide exactly one of --weights and --checkpoint")
    try:
        import torch

        labels = read_audioset_labels(args.audioset_labels)
        binary = args.checkpoint is not None
        if binary:
            saved = torch.load(args.checkpoint, map_location="cpu", weights_only=True)
            if saved.get("model_name") != args.model:
                raise ValueError("Checkpoint model does not match --model")
            model, _, _, _, _ = build_model(args.model, args.source, None, labels, binary=True)
            model.load_state_dict(saved["state_dict"])
            provenance = saved["provenance"] | {"checkpoint_sha256": sha256(args.checkpoint)}
        else:
            model, _, _, order, output_labels = build_model(args.model, args.source, args.weights, labels)
            provenance = {"upstream_weights_sha256": sha256(args.weights), "output_labels": output_labels,
                          "upstream_index_by_output": order,
                          "audioset_whistle_index": labels.index("Whistle")}
        export_model(model, args.model, args.output_dir, binary=binary, provenance=provenance)
    except (ImportError, OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
