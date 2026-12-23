"""Inspect local ONNX weights, prepare sidecars and print offline export guidance."""

import argparse
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.detectors import CedTinyWhistleDetector, FrameMN10WhistleDetector
from app.detectors.whistle_onnx import create_session, load_model_spec, model_sha256

PRESETS = {detector.info.name: detector for detector in
           (FrameMN10WhistleDetector(), CedTinyWhistleDetector())}

EXPORT_GUIDE = """Offline export (export tooling belongs in a separate environment, never the backend runtime):
1. Obtain authorized upstream code/checkpoints before going offline:
   EfficientAT: https://github.com/fschmid56/EfficientAT
   CED: https://github.com/RicherMans/CED (see its export_onnx.py and README).
2. EfficientAT frame_mn10: export the trained frame-level classifier in eval/CPU/float32
   mode, selecting classification logits (not embeddings or clip pooling). Use
   torch.onnx.export in the export environment, batch=1, named input/output and a
   supported ORT opset. Export [1,T,C] or [1,C,T]; measure frame_step_sec against
   the original model. Do not rename an arbitrary clip model into frame_mn10.
   CED-Tiny: upstream documents `python3 export_onnx.py -m ced_tiny`; inspect the
   actual exported I/O. Use BC with window_sec=2.0/hop_sec=0.25, or declare BTC/BCT
   when exporting a trained frame classifier. Confirm support for the chosen duration.
3. Recommended: bundle the exact training frontend in a waveform [B,N] graph.
   Otherwise adapt/export for this plugin's log_mel frontend: centered zero pad,
   periodic Hann, power STFT, unnormalised HTK filters, ln(max(mel,1e-10)), no
   pre-emphasis or extra normalization. Matching sample rate/mel count alone does
   NOT establish parity with upstream frontends. Fold any required transformations
   into the graph and verify numerically against the original model before use.
4. Copy exports as models/frame_mn10.onnx and models/ced_tiny.onnx. Run inspect
   --model <file> --preset <name> --write-meta, then review the sidecar: input_kind,
   input_layout, output_layout, logits=sigmoid / probabilities=prob, frame_step_sec
   and all frontend values. Shape inspection cannot determine activation or timing.
   Fixed input dimensions require matching chunk_sec/window_sec; tails are zero padded.
5. Confirm zero-based target_class_indices from the checkpoint's ordered labels and
   AudioSet class_labels_indices.csv (display_name=Whistle, default 396). Reordered
   or fine-tuned class heads require their own mapping. Never assume all exports use 396.
6. Run verify-presets, then benchmark the same local media and ground truth against
   baseline_narrowband. Record accuracy and CPU timing before selecting a model.
   Runtime requires only onnxruntime + numpy + local ffmpeg, no torch or downloads.
"""


def inspect_model(path, detector, write_meta=False):
    if not path.is_file():
        raise RuntimeError(f"ONNX weights missing: {path}")
    spec = load_model_spec(path, detector.spec)
    session = create_session(path)
    inputs, outputs = session.get_inputs(), session.get_outputs()
    if len(inputs) != 1:
        raise ValueError("Require one float32 audio input")
    node = inputs[0]
    if node.type != "tensor(float)":
        raise ValueError("Require float32 audio input")
    output = next((out for out in outputs if out.name == spec.output_name), None) if spec.output_name else outputs[0]
    if output is None:
        raise ValueError("Sidecar output_name is absent from graph")
    updates = {"sha256": model_sha256(path), "input_name": node.name, "output_name": output.name}
    if len(node.shape) == 2:
        updates["input_kind"] = "waveform"
    elif len(node.shape) in (3, 4):
        updates["input_kind"] = "log_mel"
        if len(node.shape) == 4 and node.shape[1] != 1:
            raise ValueError("Log-Mel rank 4 requires singleton channel dimension")
        if node.shape[-2] == spec.n_mels:
            updates["input_layout"] = "B1FT" if len(node.shape) == 4 else "BFT"
        elif node.shape[-1] == spec.n_mels:
            updates["input_layout"] = "B1TF" if len(node.shape) == 4 else "BTF"
        elif len(node.shape) != (4 if spec.input_layout.startswith("B1") else 3):
            raise ValueError("Ambiguous Mel layout; provide a matching sidecar before inspection")
    else:
        raise ValueError("Expected waveform [B,N] or rank 3/4 log-Mel input")
    if len(output.shape) == 2:
        updates["output_layout"] = "BC"
    elif len(output.shape) == 3:
        updates["output_layout"] = "BCT" if spec.output_layout == "BCT" else "BTC"
        if type(output.shape[1]) is int and output.shape[1] == 527 and output.shape[2] != 527:
            updates["output_layout"] = "BCT"
    else:
        raise ValueError("Expected rank 2/3 classification output")
    spec = replace(spec, **updates)
    result = {"inputs": [{"name": n.name, "shape": n.shape, "type": n.type} for n in inputs],
              "outputs": [{"name": n.name, "shape": n.shape, "type": n.type} for n in outputs],
              "metadata": asdict(spec),
              "review_required": "Confirm frontend parity, class order, output layout/activation and frame timing"}
    if write_meta:
        path.with_suffix(".meta.json").write_text(
            json.dumps(asdict(spec), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect")
    inspect.add_argument("--model", type=Path, required=True)
    inspect.add_argument("--preset", choices=PRESETS, default="onnx_frame_mn10")
    inspect.add_argument("--write-meta", action="store_true")
    verify = sub.add_parser("verify-presets")
    verify.add_argument("--models-dir", type=Path)
    sub.add_parser("export-guide")
    args = parser.parse_args(argv)
    try:
        if args.command == "export-guide":
            print(EXPORT_GUIDE)
        elif args.command == "inspect":
            print(json.dumps(inspect_model(args.model, PRESETS[args.preset], args.write_meta),
                             indent=2, ensure_ascii=False))
        else:
            directory = args.models_dir or Path(os.environ.get("REFEREE_MODELS_DIR") or ROOT / "models")
            for name, detector in PRESETS.items():
                path = directory / detector.default_filename
                if not path.is_file():
                    print(f"{name}: MISSING {path}")
                    continue
                spec = load_model_spec(path, detector.spec)
                digest = model_sha256(path)
                if spec.sha256 and spec.sha256 != digest:
                    raise ValueError(f"SHA-256 mismatch: {path.name}")
                print(f"{name}: metadata valid; sha256={digest}; "
                      f"{spec.input_kind}/{spec.input_layout} -> {spec.output_layout}; "
                      f"sidecar={'present' if path.with_suffix('.meta.json').exists() else 'absent (preset defaults)'}")
            print("PowerShell: $env:REFEREE_MODELS_DIR = " + "'" + str(directory).replace("'", "''") + "'")
            print('python scripts/benchmark_whistle.py --media "<media>" --ground-truth "<labels.json>" '
                  '--detectors baseline_narrowband onnx_frame_mn10 onnx_ced_tiny '
                  '--output-md "benchmark.md" --output-json "benchmark.json"')
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
