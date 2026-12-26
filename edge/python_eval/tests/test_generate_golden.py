import json
import wave

import numpy as np
import pytest
from edge.python_eval.export_mel_backbone import BACKBONE, export, sha256
from edge.python_eval.generate_golden import generate, verify
from edge.python_eval.noise_mixer import write_wav


def test_round_trip(tmp_path):
    export(tmp_path)
    mel = tmp_path / BACKBONE
    extra = tmp_path / "sample.wav"
    write_wav(extra, np.zeros(20))
    root = tmp_path / "golden"
    errors = generate(root, mel, extra_wav=[extra])
    manifest = json.loads((root / "manifest.json").read_text())
    assert len(errors) == 4 and max(x["logits_max_abs_err"] for x in errors.values()) < 1e-4
    assert len(manifest["files"]) == 22
    for name, info in manifest["files"].items():
        path = root / name
        assert sha256(path) == info["sha256"]
        if path.suffix == ".wav":
            with wave.open(str(path)) as f:
                assert (f.getnchannels(), f.getframerate(), f.getnframes(), f.getsampwidth()) == (1, 16000, 160000, 2)
        else:
            assert path.stat().st_size == np.prod(info["shape"]) * 4
    (root / "hann_window.f32").write_bytes(b"corrupt")
    with pytest.raises(ValueError, match="SHA-256"):
        verify(root, mel)
