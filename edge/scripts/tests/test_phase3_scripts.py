import csv
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import wave

import pytest

from edge.scripts.soak_test import check_event
from training.whistle_3090.dataset import read_points

SCRIPTS = Path(__file__).resolve().parents[1]


def run(script, *args, check=True):
    return subprocess.run([sys.executable, SCRIPTS / script, *args], check=check, capture_output=True,
                          text=True)


@pytest.fixture(scope="module")
def events(tmp_path_factory):
    cli = os.environ.get("EDGE_MULTIMODAL_CLI") or shutil.which("edge_multimodal_cli")
    if not cli:
        pytest.fail("Set EDGE_MULTIMODAL_CLI to the out-of-tree HOST executable")
    out = tmp_path_factory.mktemp("media")
    run("soak_test.py", "--cli-path", cli, "--duration-sec", "2", "--trigger-interval-sec", "1",
        "--output-dir", out)
    return out / "events"


def test_soak(events):
    report = json.loads((events.parent / "soak_report.json").read_text())
    assert report["ok"] and report["completed"] == report["valid_events"] == 1
    assert report["rss_samples_kb"] and report["remux_p95_ms"] > 0
    assert report["dropped"] == 0 and report["success_rate"] == 1
    assert (events.parent / "soak_report.md").is_file()
    assert check_event(next(events.glob("*.json")))


def test_backflow(events, tmp_path):
    source = tmp_path / "events"
    source.mkdir()
    original = next(events.glob("*.json"))
    meta = json.loads(original.read_text())
    for name, t in [("a", 1.2), ("b", 1.), ("c", 1.7)]:
        meta.update(event_id=name, onset_sec=t, mp4_file=name + ".mp4")
        (source / f"{name}.json").write_text(json.dumps(meta))
        shutil.copy(original.with_suffix(".mp4"), source / meta["mp4_file"])
    out = tmp_path / "output"
    run("backflow_event.py", "--events-dir", source, "--output-dir", out)
    csv_path = out / "hard_negatives.csv"
    assert read_points(csv_path, ("hard_negative_time_sec",)) == (1., 1.7)
    with csv_path.open(encoding="utf8") as stream:
        rows = list(csv.DictReader(stream))
    assert [r["event_id"] for r in rows] == ["b", "c"]
    for row in rows:
        assert Path(row["source_audio"]).is_file()
        assert float(row["peak_prob"]) == meta["peak_prob"]
        with wave.open(row["clip_path"]) as audio:
            assert (audio.getframerate(), audio.getnchannels(), audio.getsampwidth()) == (16000, 1, 2)
            assert audio.getnframes() >= 30000
    run("backflow_event.py", "--events-dir", source, "--output-dir", out, "--event-ids", "a")
    assert read_points(csv_path, ("hard_negative_time_sec",)) == (1.2,)


def test_reject_incomplete(events, tmp_path):
    path = next(events.glob("*.json"))
    meta = json.loads(path.read_text())
    bad = tmp_path / path.name
    video = bad.with_suffix(".mp4")
    video.touch()
    bad.write_text(json.dumps(meta))
    assert not check_event(bad)
    video.write_bytes(b"mp4")
    del meta["remux_backend"]
    bad.write_text(json.dumps(meta))
    assert not check_event(bad)
    assert run("backflow_event.py", "--events-dir", events, "--output-dir", tmp_path,
               "--event-ids", "../x", check=False).returncode != 0
