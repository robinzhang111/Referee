import json
import sys

import numpy as np
from edge.python_eval.noise_mixer import SNR_LEVELS, main, mix_at_snr, read_audio, write_wav


def test_snr_and_seed():
    clean = np.zeros(16000, np.float32)
    clean[4000:8000] = 0.05
    noise = np.random.default_rng(1).normal(size=24000)
    for level in SNR_LEVELS:
        x = mix_at_snr(clean, noise, level, event_times_sec=[0.25])
        np.testing.assert_array_equal(x, mix_at_snr(clean, noise, level, event_times_sec=[0.25]))
        assert abs(20 * np.log10(0.05 / np.std(x - clean)) - level) < 0.5
    np.testing.assert_array_equal(mix_at_snr(clean, np.zeros(3), 0), clean)
    np.testing.assert_allclose(mix_at_snr(clean, np.array([1, -1]), 0)[:4], [.025, -.025] * 2)


def test_batch(tmp_path, monkeypatch):
    path = tmp_path / "in.wav"
    write_wav(path, np.full(100, .125))
    np.testing.assert_array_equal(read_audio(path), .125)
    monkeypatch.setattr(sys, "argv", ["mix", "--audio", str(path), "--noise-audio", str(path),
                                      "--output-dir", str(tmp_path)])
    main()
    assert len(json.loads((tmp_path / "mix_manifest.json").read_text())["files"]) == 4
