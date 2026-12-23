"""WO-009 local checks. No Torch, model weights, downloads or CUDA."""

import ast
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
import wave

import pytest

from app.detectors import CedTinyWhistleDetector, FrameMN10WhistleDetector
from app.detectors.whistle_onnx import load_model_spec
from training.whistle_3090 import dataset, export_onnx, finetune

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / "training/whistle_3090"


@pytest.fixture
def np():
    return pytest.importorskip("numpy")


@pytest.fixture
def manifest(tmp_path):
    rows = [("m1", "camera A.wav", "a.csv", "noise.json"),
            ("m2", "camera B.wav", "b.json", ""),
            ("m1", "camera C.wav", "c.json", ""),
            ("m3", "camera D.wav", "c.json", "")]
    for _, filename, _, _ in rows:
        (tmp_path / filename).touch()
    (tmp_path / "a.csv").write_text("whistle_time_sec\n01:02.5\n2.25\n2.25\n", encoding="utf-8")
    (tmp_path / "b.json").write_text('[{"whistle_time_sec":"0:03.2"}]', encoding="utf-8")
    (tmp_path / "c.json").write_text("[]", encoding="utf-8")
    (tmp_path / "noise.json").write_text('[{"hard_negative_time_sec":"00:05.5"}, 9]', encoding="utf-8")
    path = tmp_path / "manifest.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("match_id", "audio_path", "gt_whistles_path", "hard_negatives_path"))
        writer.writerows(rows)
    return path


def test_manifest_and_seeded_split_keep_multi_camera_matches_together(manifest):
    rows = dataset.read_manifest(manifest)
    assert rows[0].path == manifest.parent / "camera A.wav"
    assert rows[0].whistles == (2.25, 62.5)
    assert rows[0].hard_negatives == (5.5, 9.0)
    assert rows[1].whistles == (3.2,) and rows[1].hard_negatives == ()
    counts = {row.path: 16000 * 100 for row in rows}
    train, val = dataset.split_recordings(rows, counts, seed=5)
    train_matches, val_matches = ({x.recording.match_id for x in group} for group in (train, val))
    assert train_matches.isdisjoint(val_matches)
    assert train_matches | val_matches == {"m1", "m2", "m3"}
    train2, val2 = dataset.split_recordings(rows[::-1], counts, seed=5)
    assert set(train2) == set(train) and set(val2) == set(val)
    manifest.write_text(manifest.read_text(encoding="utf-8-sig") + "m4,camera A.wav,a.csv,\n", encoding="utf-8")
    with pytest.raises(ValueError, match="duplicate media"):
        dataset.read_manifest(manifest)


@pytest.mark.parametrize("invalid", [True, -1, "1:60", "1:60:00", "nan", "0:inf", None])
def test_rejects_invalid_timestamps(invalid):
    with pytest.raises(ValueError):
        dataset.parse_time(invalid)


def test_single_match_requires_opt_in_and_guard_survives_sliding_windows(manifest):
    rows = dataset.read_manifest(manifest)[:1]
    counts = {rows[0].path: 16000 * 100}
    with pytest.raises(ValueError, match="allow-single-match-split"):
        dataset.split_recordings(rows, counts)
    with pytest.warns(UserWarning, match="smoke testing"):
        train, val = dataset.split_recordings(rows, counts, allow_single_match_split=True)
    assert val[0].start - train[0].stop == 5 * 16000
    train_windows = dataset.make_windows(train, 16000, 10, 1)
    val_windows = dataset.make_windows(val, 16000, 10, 1)
    assert min(w.start for w in val_windows) - max(w.stop for w in train_windows) >= 5 * 16000
    extra = dataset.read_manifest(manifest)[2]
    with pytest.raises(ValueError, match="shared timeline"):
        dataset.split_recordings([rows[0], extra], counts | {extra.path: 1600000},
                                 allow_single_match_split=True)


def test_label_alignment_hard_negatives_and_sampling(np, tmp_path):
    row = dataset.Recording("m", tmp_path / "audio.wav", (1.25, 2.0, 4.99), (1.4, 6.2, 10.1))
    region = dataset.Region(row, 0, 1100)
    val = dataset.make_windows([region], 100, 2, 2)
    assert [w.kind for w in val] == [
        "positive", "positive", "positive", "hard_negative", "background", "hard_negative",
    ]
    assert [bool(dataset.window_targets(w, 100)[0]) for w in val] == [True] * 3 + [False] * 3
    frames, mask = dataset.window_targets(val[0], 100, frame_count=50)
    assert np.flatnonzero(frames).tolist() == list(range(31, 38))
    assert mask.all()
    boundary, _ = dataset.window_targets(val[1], 100, frame_count=50)
    assert boundary[0] == 1 and boundary[-1] == 0
    frames, mask = dataset.window_targets(val[-1], 100, frame_count=50)
    assert not frames.any() and mask.sum() == 25
    train = dataset.make_windows([region], 100, 2, 2, training=True, random_negatives_per_positive=0)
    assert len(train) == 5 and sum(w.kind == "hard_negative" for w in train) == 2
    assert all(w.start != 800 for w in train)
    sampled = dataset.make_windows([region], 100, 2, 2, training=True, seed=2)
    assert sampled == dataset.make_windows([region], 100, 2, 2, training=True, seed=2)
    assert any(w.kind == "background" for w in sampled)


def test_decode_and_prepare_split_without_model(np, tmp_path):
    rows = []
    for index in range(2):
        path = tmp_path / f"audio {index}.wav"
        with wave.open(str(path), "wb") as wav:
            wav.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            wav.writeframes(np.full(8000 * 5, 8192, dtype="<i2").tobytes())
        rows.append(dataset.Recording(str(index), path, (1.1,), (3.1,)))
    before = rows[0].path.read_bytes()
    audio = dataset.decode_recordings(rows, tmp_path, 16000)
    assert np.allclose(audio[rows[0].path][100:-100], .25, atol=1e-5)
    args = SimpleNamespace(model="ced_tiny", hop_sec=1., val_fraction=.25, seed=42,
                           allow_single_match_split=False, negative_ratio=2.)
    size, split = finetune.prepare_split(args, rows, audio)
    assert size == 32000
    assert split["val"][1].tolist() == [1, 1, 0, 0]
    assert {w.recording.match_id for w in split["train"][0]}.isdisjoint(
        {w.recording.match_id for w in split["val"][0]})
    assert rows[0].path.read_bytes() == before
    audio.clear()


def test_binary_f1_and_tie_aware_average_precision(np):
    results = finetune.binary_metrics([1, 0, 0, 1], [.9, .8, .4, .4])
    assert (results["tp"], results["fp"], results["fn"]) == (1, 1, 1)
    assert results["f1"] == .5 and results["ap"] == .75
    assert finetune.binary_metrics([1, 0], [.5, .5])["ap"] == .5
    assert finetune.binary_metrics([0], [.2])["ap"] == 0
    with pytest.raises(ValueError):
        finetune.binary_metrics([1], [float("nan")])


@pytest.mark.parametrize("name,detector,shape", [
    ("frame_mn10", FrameMN10WhistleDetector(), ("BTC", 128, 400, .04)),
    ("ced_tiny", CedTinyWhistleDetector(), ("BC", 64, 512, None)),
])
@pytest.mark.parametrize("binary", [False, True])
def test_export_sidecar_loads_using_real_wo006_loader(tmp_path, name, detector, shape, binary):
    path = tmp_path / f"{name}.onnx"
    path.write_bytes(b"fixture to verify metadata and hashing")
    export_onnx.write_metadata(path, name, binary=binary,
                               provenance={"trained_matches_count": 2, "val_f1": .9})
    loaded = load_model_spec(path, detector.spec)
    assert loaded.target_class_indices == ([0] if binary else [396])
    assert loaded.model_name == detector.info.name
    assert (loaded.output_layout, loaded.n_mels, loaded.win_length, loaded.frame_step_sec) == shape
    assert (loaded.sample_rate, loaded.n_fft, loaded.hop_length) == (16000, 512, 160)
    assert loaded.input_kind == "waveform" and loaded.output_activation == "sigmoid"
    assert loaded.sha256 == hashlib.sha256(path.read_bytes()).hexdigest()
    provenance = json.loads(path.with_suffix(".training.meta.json").read_text())
    assert provenance == {"trained_matches_count": 2, "val_f1": .9, "sha256": loaded.sha256}


def test_official_class_order_remaps_whistle_to_wo006_slot(tmp_path):
    labels = [f"class {i}" for i in range(527)]
    labels[396], labels[402] = "Siren", "Whistle"
    csv_path = tmp_path / "classes.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("index", "mid", "display_name"))
        writer.writerows((i, "id", labels[i]) for i in reversed(range(527)))
    assert export_onnx.read_audioset_labels(csv_path) == labels
    mapping, ordered = export_onnx.class_mapping(labels, labels)
    assert mapping[396] == 402 and mapping[402] == 396
    assert ordered[396] == "Whistle"
    mapping, _ = export_onnx.class_mapping(["Whistle", "Siren"], labels)
    assert mapping[396] == 0 and mapping[402] == 1 and mapping[0] == -1
    with pytest.raises(ValueError, match="Whistle"):
        export_onnx.class_mapping(["Siren"], labels)


def test_parity_is_strict_and_checks_all_values(np):
    assert export_onnx.check_outputs([[0., 0.]], [[0., 9e-5]]) == 9e-5
    with pytest.raises(RuntimeError, match="Maximum absolute error"):
        export_onnx.check_outputs([0], [1e-4])
    with pytest.raises(RuntimeError, match="shapes"):
        export_onnx.check_outputs([0], [[0]])
    with pytest.raises(RuntimeError, match="non-finite"):
        export_onnx.check_outputs([0], [np.inf])


@pytest.mark.parametrize("name", ["dataset.py", "export_onnx.py", "finetune.py"])
def test_cli_help_and_ast_without_torch(name, tmp_path):
    path = KIT / name
    compile(ast.parse(path.read_text(encoding="utf-8"), filename=str(path)), str(path), "exec")
    code = """
import sys, runpy
from pathlib import Path

class BlockTorch:
    def find_spec(self, fullname, *args):
        if fullname.split('.')[0] in ('torch', 'torchaudio', 'onnx', 'onnxruntime'):
            raise AssertionError(f'Optional dependency imported by --help: {fullname}')

sys.meta_path.insert(0, BlockTorch())
sys.path.insert(0, str(Path(sys.argv[1]).parent))
sys.argv = [sys.argv[1], '--help']
runpy.run_path(sys.argv[0], run_name='__main__')
"""
    process = subprocess.run([sys.executable, "-B", "-c", code, str(path)], cwd=tmp_path,
                             capture_output=True, text=True, encoding="utf-8",
                             env=os.environ | {"CUDA_VISIBLE_DEVICES": ""}, timeout=20)
    assert process.returncode == 0, process.stderr
    assert "usage:" in process.stdout


def test_linux_scripts_are_lf_and_fail_fast():
    scripts = sorted(KIT.glob("*.sh"))
    assert [p.name for p in scripts] == ["run_export_pretrained.sh", "run_finetune.sh"]
    for path in scripts:
        raw = path.read_bytes()
        assert raw.startswith(b"#!/usr/bin/env bash\nset -euo pipefail\n")
        assert b"\r" not in raw and raw.endswith(b"\n")
