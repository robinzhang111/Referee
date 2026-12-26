import csv
import json
import sqlite3
from contextlib import closing

import numpy as np
import onnx
import pytest

from edge.python_eval.export_mel_backbone import BACKBONE, export
from edge.python_eval.export_sqlite_gt import export_gt
from edge.python_eval.noise_mixer import RATE, write_wav
from edge.python_eval.real_match_benchmark import benchmark


@pytest.fixture
def database(tmp_path):
    db = tmp_path / "app #1.sqlite3"
    with closing(sqlite3.connect(db)) as conn:
        conn.executescript("""
            CREATE TABLE media_files(id TEXT, relative_path TEXT, external_path TEXT, duration_sec REAL);
            CREATE TABLE whistle_events(media_id TEXT, whistle_time_sec REAL, status TEXT,
                                        confidence REAL, source TEXT);
            INSERT INTO whistle_events VALUES
                ('a', 4, 'clipped', .8, 'auto'),
                ('a', 1, 'confirmed', .9, 'auto'),
                ('a', 1, 'confirmed', .7, 'auto'),
                ('a', 2, 'pending', NULL, 'manual'),
                ('a', 3, 'pending', .6, 'auto'),
                ('a', 7, 'dismissed', .5, 'manual'),
                ('a', 6, 'dismissed', .4, 'auto'),
                ('c', 1, 'confirmed', .9, 'auto');
        """)
        conn.executemany("INSERT INTO media_files VALUES (?,?,?,?)", [
            ("a", "比赛.wav", str(tmp_path / "other.wav"), 22),
            ("b", "missing.wav", str(tmp_path / "other.wav"), 11),
            ("c", "lost.wav", None, 11),
        ])
        conn.commit()
    return db


def test_read_only_export(tmp_path, database, monkeypatch):
    original = sqlite3.connect
    before = database.read_bytes()

    def check_connect(filename, **kwargs):
        assert filename.endswith("?mode=ro") and kwargs["uri"]
        conn = original(filename, **kwargs)
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute("DELETE FROM media_files")
        return conn

    monkeypatch.setattr(sqlite3, "connect", check_connect)
    (tmp_path / "比赛.wav").touch()
    (tmp_path / "other.wav").touch()
    root = tmp_path / "out"
    manifest = export_gt(database, tmp_path, root)
    a, b, c = json.loads(manifest.read_text("utf8"))["media"]
    assert database.read_bytes() == before
    assert a["path"] == str(tmp_path / "比赛.wav") and a["positive_count"] == 3
    assert b["path"] == str(tmp_path / "other.wav") and b["media_exists"]
    assert not c["media_exists"] and c["positive_count"] == 1
    assert a["dismissed_count"] == 2
    assert list(csv.reader((root / "a_gt.csv").read_text().splitlines())) == [
        ["whistle_time_sec", "status", "confidence"], ["1.0", "confirmed", "0.9"],
        ["2.0", "pending", ""], ["4.0", "clipped", "0.8"]]
    assert (root / "a_hard_neg.csv").read_text().splitlines() == [
        "hard_negative_time_sec,status,confidence", "6.0,dismissed,0.4", "7.0,dismissed,0.5"]
    assert len((root / "b_gt.csv").read_text().splitlines()) == 1


def test_real_benchmark(tmp_path, database):
    rng = np.random.default_rng(42)
    pcm = rng.normal(0, .03, 22 * RATE)
    pcm[RATE:RATE + 4000] += .3 * np.sin(2 * np.pi * 3200 * np.arange(4000) / RATE)
    write_wav(tmp_path / "比赛.wav", pcm)
    write_wav(tmp_path / "other.wav", rng.normal(0, .02, 11 * RATE))
    manifest = export_gt(database, tmp_path, tmp_path / "labels")
    export(tmp_path)
    root = tmp_path / "bench"
    report = benchmark(manifest, tmp_path / BACKBONE, root, count=4)
    assert json.loads((root / "real_match_benchmark.json").read_text()) == report
    assert set(report["errors"]) == {"synthetic", "real"}
    assert set(report["matches"]) == {"a"}
    assert report["matches"]["a"]["noise"]["media_id"] == "b"
    assert {w["media_id"] for w in report["calibration_windows"]} == {"a", "b"}
    levels = report["matches"]["a"]["levels"]
    assert set(levels) == {"clean", "-5", "0", "5", "10"}
    for models in levels.values():
        assert set(models) == {"FP32", "INT8"}
        for sweep in models.values():
            assert len(sweep["curve"]) == 19
            assert sweep["best_f1"]["gt_count"] == 3
    assert "|clean|INT8|" in (root / "real_match_benchmark.md").read_text("utf8")
    model = onnx.load(root / "frame_mn10_mel_int8_realcal.onnx")
    assert any(node.op_type == "QuantizeLinear" for node in model.graph.node)
    files = (root / "dataset.txt").read_text().splitlines()
    assert len(files) == 4
    assert all(np.load(root / name).shape == (1, 1, 128, 1000) for name in files)
