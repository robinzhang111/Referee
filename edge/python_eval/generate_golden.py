"""Write and independently reopen the SPEC 4.3 little-endian reference package."""
import argparse
import json
import wave
from dataclasses import asdict
from pathlib import Path

import numpy as np

from .eval_harness import session, sigmoid
from .export_mel_backbone import (INPUT, OUTPUT, SAMPLES, SOURCE, audio_window, cases,
                                  max_error, save_json, sha256)
from .mel_frontend import (FRAME_MN10_CONFIG, build_hann_window, build_kaldi_mel_filterbank,
                           compute_log_mel, to_b1ft)
from .noise_mixer import RATE, read_audio, write_wav

SHAPES = {"pcm": [SAMPLES], "mel": INPUT, "logits": OUTPUT, "probs": OUTPUT}


def verify(root, backbone, source=SOURCE):
    manifest = json.loads((root / "manifest.json").read_text("utf8"))
    wave_model, core = session(source), session(backbone)
    if manifest["waveform_sha256"] != sha256(source) or manifest["backbone_sha256"] != sha256(backbone):
        raise ValueError("Model SHA-256 mismatch")
    for name, meta in manifest["files"].items():
        path = root / name
        if sha256(path) != meta["sha256"]:
            raise ValueError(f"SHA-256 mismatch: {name}")
        if path.suffix == ".wav":
            with wave.open(str(path)) as f:
                if (f.getnchannels(), f.getframerate(), f.getsampwidth()) != (1, RATE, 2):
                    raise ValueError("Invalid WAV format")
            data = read_audio(path)
        else:
            if path.stat().st_size != 4 * np.prod(meta["shape"]):
                raise ValueError(f"Size mismatch: {name}")
            data = np.fromfile(path, "<f4").reshape(meta["shape"])
        if list(data.shape) != meta["shape"]:
            raise ValueError(f"Shape mismatch: {name}")
    max_error(np.fromfile(root / "mel_filterbank.f32", "<f4").reshape(128, 257), build_kaldi_mel_filterbank())
    max_error(np.fromfile(root / "hann_window.f32", "<f4"), build_hann_window())
    errors = {}
    for name in manifest["cases"]:
        folder = root / "cases" / name
        values = {k: np.fromfile(folder / f"{k}.f32", "<f4").reshape(shape) for k, shape in SHAPES.items()}
        pcm = values["pcm"]
        max_error(read_audio(folder / "pcm.wav"), pcm, 1 / 32768 + 1e-8)
        mel_error = max_error(values["mel"], to_b1ft(compute_log_mel(pcm)))
        ref, = wave_model.run(None, {"waveform": pcm[None]})
        logits, = core.run(None, {"mel": values["mel"]})
        max_error(logits, values["logits"])
        max_error(sigmoid(logits), values["probs"])
        errors[name] = dict(mel_max_abs_err=mel_error, logits_max_abs_err=max_error(ref, logits))
    return errors


def generate(root, backbone, source=SOURCE, extra_wav=()):
    root.mkdir(parents=True, exist_ok=True)
    core = session(backbone)
    files = {}
    manifest = dict(schema_version="1.0", seed=42, dtype="<f4", order="C",
                    frontend=asdict(FRAME_MN10_CONFIG), waveform_sha256=sha256(source),
                    backbone_sha256=sha256(backbone), cases=[], files=files,
                    tolerances=dict(mel_max_abs_err=1e-4, logits_max_abs_err=1e-4))

    def write(path, array):
        if path.suffix == ".wav":
            write_wav(path, array)
        else:
            array.astype("<f4").tofile(path)
        files[path.relative_to(root).as_posix()] = dict(shape=list(array.shape), sha256=sha256(path))

    write(root / "mel_filterbank.f32", build_kaldi_mel_filterbank())
    write(root / "hann_window.f32", build_hann_window())
    examples = list(cases())
    for i, path in enumerate(extra_wav):
        examples.append((f"extra_{i:03d}", audio_window(path)))
    for name, pcm in examples:
        folder = root / "cases" / name
        folder.mkdir(parents=True, exist_ok=True)
        manifest["cases"].append(name)
        mel = to_b1ft(compute_log_mel(pcm))
        logits, = core.run(None, {"mel": mel})
        write(folder / "pcm.wav", pcm)
        for key, data in dict(pcm=pcm, mel=mel, logits=logits, probs=sigmoid(logits)).items():
            write(folder / f"{key}.f32", data)
    save_json(root / "manifest.json", manifest)
    return verify(root, backbone, source)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mel-model", type=Path, required=True)
    parser.add_argument("--waveform-model", type=Path, default=SOURCE)
    parser.add_argument("--extra-wav", type=Path, action="append", default=[])
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    print(generate(args.output_dir, args.mel_model, args.waveform_model, args.extra_wav))
