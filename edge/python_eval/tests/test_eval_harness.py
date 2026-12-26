import json
import sys

import numpy as np
from edge.python_eval import eval_harness as ev


def test_events():
    p = np.array([.6, .4, .8, 0, .9, .45, .3, 0, 0, 0, 0, 0])
    events = ev.decode_hysteresis(np.arange(len(p)) * .04, p, .6)
    assert len(events) == 1 and events[0]["time_sec"] == .16
    assert not ev.decode_hysteresis([0, .04], [.9, .9], .8)
    assert not ev.decode_hysteresis(np.arange(76) * .04, np.ones(76), .5)
    score = ev.match_events([1., 1., 2.], [1.25, 1., 1., 2.25], 1800)
    assert (score["tp"], score["fp"], score["fa_per_hour"]) == (3, 1, 2)
    assert score["false_positives"] == [1.25]
    assert ev.match_events([1, 1.2], [1.16], 1.5)["mean_abs_error_sec"] < .05


def test_curve():
    p = np.zeros(100)
    p[:3], p[-3:] = .85, .5
    result = ev.sweep_thresholds(np.arange(100) * .04, p, [0], 4)
    assert len(result["curve"]) == 19
    assert result["best_f1"]["f1"] == 1
    assert result["best_recall_at_target_fa"]["onset_threshold"] == .55
    assert result["curve"][0]["fa_per_hour"] == 900
    assert ev.sweep_thresholds([0, .04, .08], np.ones(3), [], 1)["best_recall_at_target_fa"] is None


def test_reports(tmp_path, monkeypatch):
    audio = tmp_path / "a.wav"
    ev_gt = tmp_path / "gt.csv"
    ev_gt.write_text("whistle_time_sec\n00:00.2\n")
    from edge.python_eval.noise_mixer import write_wav
    write_wav(audio, np.zeros(16000))
    monkeypatch.setattr(sys, "argv", ["eval", "--model-path", "models/frame_mn10.onnx",
                        "--audio", str(audio), "--ground-truth", str(ev_gt), "--noise-audio",
                        str(audio), "--output-dir", str(tmp_path)])
    ev.main()
    report = json.loads((tmp_path / "report.json").read_text())
    assert set(report["results"]) == {"clean", "-5", "0", "5", "10"}
    assert "best_f1" in (tmp_path / "report.md").read_text(encoding="utf8")
    gt = tmp_path / "gt.json"
    gt.write_text('[{"time_sec": "01:01.2"}]')
    assert ev.read_gt(gt) == [61.2]


def test_stitch():
    class Mock:
        calls = 0

        def get_inputs(self):
            return [type("Input", (), {"name": "mel", "shape": [1, 1, 128, 1000]})]

        def run(self, names, feed):
            self.calls += 1
            assert feed["mel"].shape == (1, 1, 128, 1000)
            return [np.zeros((1, 250, 1))]

    model = Mock()
    t, p, _ = ev.infer_audio(model, np.zeros(20 * 16000))
    ev.sweep_thresholds(t, p, [], 20)
    assert model.calls == 3
    np.testing.assert_allclose(t, np.arange(500) * .04)
