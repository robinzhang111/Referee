import json

import pytest
from edge.python_eval import export_mel_backbone as exporter
from edge.python_eval.eval_harness import session


def test_real_export(tmp_path):
    info = exporter.export(tmp_path)
    path = tmp_path / exporter.BACKBONE
    model = session(path)
    x, = model.get_inputs()
    y, = model.get_outputs()
    assert (x.name, x.shape, x.type) == ("mel", [1, 1, 128, 1000], "tensor(float)")
    assert (y.name, y.shape, y.type) == ("logits", [1, 250, 1], "tensor(float)")
    assert info == json.loads(path.with_suffix(".meta.json").read_text())
    assert info["sha256"] == exporter.sha256(path)
    assert info["source_waveform_onnx_sha256"] == exporter.sha256(exporter.SOURCE)
    assert info["input_kind"] == "log_mel" and info["frontend"]["n_mels"] == 128
    assert max(info["weight_errors"].values()) < 1e-5
    assert len(info["logits_errors"]) == 3 and max(info["logits_errors"].values()) < 1e-4


def test_failure_cleanup(tmp_path, monkeypatch):
    monkeypatch.setattr(exporter, "compute_log_mel", lambda x: exporter.np.zeros((128, 1000), "f"))
    with pytest.raises(ValueError, match="absolute error"):
        exporter.export(tmp_path)
    assert not list(tmp_path.iterdir())
