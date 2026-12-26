import csv
import json
import sys

import numpy as np
from edge.python_eval.hard_negative import main, read_audio, write_wav


def test_clips(tmp_path, monkeypatch):
    audio, report = tmp_path / "a.wav", tmp_path / "report.json"
    write_wav(audio, np.zeros(48000))
    events = [dict(time_sec=t, peak_prob=.8) for t in [2.9, .2, .1]]
    point = dict(onset_threshold=.5, false_positives=events)
    report.write_text(json.dumps(dict(results={"clean": dict(best_recall_at_target_fa=point, curve=[point])})))
    monkeypatch.setattr(sys, "argv", ["extract", "--report", str(report), "--audio", str(audio),
                                      "--output-dir", str(tmp_path), "--threshold", "0.5"])
    main()
    with (tmp_path / "hard_negatives.csv").open(encoding="utf8") as f:
        rows = list(csv.DictReader(f))
    assert [r["hard_negative_time_sec"] for r in rows] == ["0.1", "2.9"]
    for r in rows:
        assert r["source_audio"] == str(audio) and r["peak_prob"] == "0.8" and r["snr_db"] == "clean"
        assert len(read_audio(r["clip_path"])) == 17600
