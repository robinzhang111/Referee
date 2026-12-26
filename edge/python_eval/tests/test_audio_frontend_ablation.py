import json
import sys

import numpy as np
import pytest

from edge.python_eval import audio_frontend as af
from edge.python_eval import rir_ablation as cli
from edge.python_eval.noise_mixer import write_wav


def test_rir():
    h = af.synthesize_rir(.3, direct_to_reverb_db=6)
    np.testing.assert_array_equal(h, af.synthesize_rir(.3, direct_to_reverb_db=6))
    assert h.dtype == np.float32 and not np.array_equal(h, af.synthesize_rir(.3, seed=7))
    assert 20 * np.log10(h[0] / np.linalg.norm(h[1:])) == pytest.approx(6)
    x = np.zeros(5000, np.float32)
    x[5] = .25
    np.testing.assert_allclose(af.apply_rir(x, h), np.pad(h * .25, (5, len(x) - len(h) - 5)), atol=1e-6)
    assert np.max(np.abs(af.apply_rir(np.ones(8192), h))) <= 1
    with pytest.raises(ValueError):
        af.synthesize_rir(0)


@pytest.mark.parametrize("mode", af.MODES)
def test_frontend(mode):
    x = np.random.default_rng(4).uniform(-1, 1, 12345).astype(np.float32)
    y = af.apply_frontend(x, mode)
    assert y.dtype == np.float32 and y.shape == x.shape and np.max(np.abs(y)) <= 1
    assert np.any(y) and np.isfinite(y).all()
    if mode == "none":
        np.testing.assert_array_equal(y, x)
    else:
        assert not np.array_equal(y, x)
    if mode == "agc_dereverb":
        assert np.max(np.abs(y[:352])) < 1e-5
    # Changing all subsequent hops cannot affect any already emitted hop.
    np.testing.assert_array_equal(y[:1600], af.apply_frontend(x[:1600], mode))
    assert not af.apply_frontend(np.zeros(333), mode).any()


def test_config():
    x = np.random.default_rng(7).normal(0, .02, 16000)
    quiet = af.apply_frontend(x, "agc", {"max_gain": 1})
    assert np.linalg.norm(quiet) < np.linalg.norm(af.apply_frontend(x, "agc"))
    with pytest.raises(ValueError):
        af.apply_frontend(x, "agc", {"attack": 1})


def test_golden(tmp_path):
    af.export_frontend_golden(tmp_path)
    params = json.loads((tmp_path / "frontend_golden.json").read_text())
    pcm = np.fromfile(tmp_path / "input_pcm.bin", "<f4")
    assert params["samples"] == len(pcm) == 160000
    assert params["hop"] == 160 and params["fft_size"] == 512
    for mode in af.MODES[1:]:
        ref = np.fromfile(tmp_path / f"out_{mode}.bin", "<f4")
        np.testing.assert_array_equal(ref, af.apply_frontend(pcm, mode))


@pytest.mark.parametrize("source", ["--synthetic-smoke", "--manifest"])
def test_cli(tmp_path, monkeypatch, source):
    args = ["rir_ablation", "--output-dir", str(tmp_path), source]
    if source == "--manifest":
        audio = tmp_path / "recording.wav"
        write_wav(audio, np.random.default_rng(4).normal(0, .05, 4 * 16000))
        (tmp_path / "gt.csv").write_text("whistle_time_sec\n2\n")
        manifest = tmp_path / "manifest.json"
        manifest.write_text(json.dumps({"media": [dict(media_id="a", path=str(audio), media_exists=True,
                                                        gt_csv="gt.csv")]}))
        args.extend([str(manifest), "--rt60", ".3", "--snr", "5"])
    monkeypatch.setattr(sys, "argv", args)
    cli.main()
    report = json.loads((tmp_path / "ablation_report.json").read_text())
    rows = report["results"]
    assert len(rows) == (3 if source == "--manifest" else 18)
    assert {row["mode"] for row in rows} == set(af.MODES)
    for row in rows:
        assert row["tp"] + row["fn"] == (1 if source == "--manifest" else 3)
        assert row["fa_per_hour"] == pytest.approx(row["fp"] * 3600 / report["duration_sec"])
        assert 0 <= row["recall"] <= 1 and 0 <= row["f1"] <= 1
    assert len((tmp_path / "ablation_report.md").read_text().splitlines()) == len(rows) + 4
