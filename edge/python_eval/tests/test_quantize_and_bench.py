import json

import numpy as np
import onnx
import pytest
from edge.python_eval.export_mel_backbone import BACKBONE, export
from edge.python_eval.noise_mixer import write_wav
from edge.python_eval.quantize_and_bench import benchmark


@pytest.mark.parametrize("fmt,op", [("QDQ", "QuantizeLinear"), ("QOperator", "QLinearConv")])
def test_quantization(tmp_path, fmt, op):
    export(tmp_path)
    root = tmp_path / "quant"
    audio = tmp_path / "clean.wav"
    gt = tmp_path / "gt.csv"
    write_wav(audio, np.zeros(16000))
    gt.write_text("time_sec\n0.2\n")
    report = benchmark(root, tmp_path / BACKBONE, count=3, dry_run=True, runs=1,
                       format_name=fmt, audio=audio, ground_truth=gt)
    model = onnx.load(root / "frame_mn10_mel_int8.onnx")
    assert any(n.op_type == op for n in model.graph.node)
    row = report["models"]["INT8 Pure-Mel ONNX"]
    assert row["latency_ms"] > 0 and row["logits_mae"] > 0 and row["recall"] == 0
    assert json.loads((root / "quant_benchmark.json").read_text()) == report
    assert "pending_linux_rknn_toolkit2" in (root / "quant_benchmark.md").read_text("utf8")
    script = root / "convert_to_rknn.py"
    compile(script.read_text(), str(script), "exec")
    lines = (root / "dataset.txt").read_text().splitlines()
    assert len(lines) == 3
    for name in lines:
        assert np.load(root / name).shape == (1, 1, 128, 1000)
    assert json.loads((root / "rknn_export_config.json").read_text())["target_platform"] == "rk3588"
