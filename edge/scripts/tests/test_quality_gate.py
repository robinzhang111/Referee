import json
from pathlib import Path
import subprocess
import sys

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]
GATE = ROOT / "edge/scripts/quality_gate.py"
PASS = {"recall": .75, "fa_per_hour": 15, "fp32_recall": .80}


def run_gate(tmp_path, report=None, *args):
    if report is None:
        source = ["--self-check-synthetic"]
    else:
        path = tmp_path / "eval.json"
        path.write_text(json.dumps(report), encoding="utf8")
        source = ["--eval-json", path]
    cmd = [sys.executable, "-B", GATE, *source, *args, "--output-json", "gate.json",
           "--output-md", "gate.md"]
    proc = subprocess.run(cmd, cwd=tmp_path, capture_output=True, encoding="utf8")
    result = json.loads((tmp_path / "gate.json").read_text("utf8"))
    assert result == json.loads(proc.stdout)
    md = (tmp_path / "gate.md").read_text("utf8")
    assert result["status"] in md
    assert proc.returncode == (0 if result["status"] == "PASSED" else 1)
    return result, md


def test_inclusive_limits(tmp_path):
    result, _ = run_gate(tmp_path, PASS, "--golden-max-err", "1e-4")
    assert result["status"] == "PASSED" and not result["failures"]
    assert len(result["checks"]) == 4


@pytest.mark.parametrize("metrics,golden,rule,reason", [
    ({"recall": .74, "fp32_recall": .75}, "0", "min_recall", "召回率低于"),
    ({"fa_per_hour": 15.01}, "0", "max_fa_per_hour", "误报"),
    ({}, "0.000101", "max_golden_abs_err", "误差"),
    ({"fp32_recall": .81}, "0", "max_int8_recall_drop", "INT8"),
])
def test_block(tmp_path, metrics, golden, rule, reason):
    result, md = run_gate(tmp_path, PASS | metrics, "--golden-max-err", golden)
    assert result["status"] == "BLOCKED"
    failure, = result["failures"]
    assert failure["rule"] == rule and reason in failure["reason"]
    assert rule in md and reason in md
    assert str(failure["actual"]) in md and str(failure["threshold"]) in md


def test_all_snr_and_override(tmp_path):
    config = tmp_path / "limits.json"
    config.write_text('{"min_recall": 0.9}')
    report = {"results": {"clean": {"best_f1": {"recall": 1, "fa_per_hour": 0}},
                          "-5": {"best_f1": {"recall": .8, "fa_per_hour": 16}}}}
    result, _ = run_gate(tmp_path, report, "--thresholds-json", config)
    assert {item["rule"] for item in result["failures"]} == {"min_recall", "max_fa_per_hour"}
    assert all(item["source"] == "-5" for item in result["failures"])


def test_match_comparison(tmp_path):
    levels = {"clean": {"FP32": {"best_f1": {"recall": .9}},
                        "INT8": {"best_f1": {"recall": .8, "fa_per_hour": 0}}}}
    result, _ = run_gate(tmp_path, {"matches": {"game": {"levels": levels}}})
    failure, = result["failures"]
    assert failure["source"] == "game/clean" and failure["actual"] == .1


@pytest.mark.parametrize("config", ['{"min_recal": 1}', '{"min_recall": 2}',
                                    '{"max_fa_per_hour": NaN}', '[]', '{'])
def test_invalid_config(tmp_path, config):
    path = tmp_path / "limits.json"
    path.write_text(config)
    result, md = run_gate(tmp_path, PASS, "--thresholds-json", path)
    assert result["status"] == "BLOCKED" and result["error"] in md


@pytest.mark.parametrize("report", [{"results": {}}, {"recall": 1}, PASS | {"recall": float("nan")},
                                    PASS | {"fa_per_hour": -1}, PASS | {"recall": True}])
def test_invalid_report(tmp_path, report):
    result, _ = run_gate(tmp_path, report)
    assert result["status"] == "BLOCKED" and result["error"]


def test_quant_report(tmp_path):
    report = {"reference": "FP32 Pure-Mel ONNX",
              "models": {"FP32 Pure-Mel ONNX": {"recall": .9},
                         "INT8 Pure-Mel ONNX": {"recall": .83, "fa_per_hour": 3}}}
    result, _ = run_gate(tmp_path, report)
    failure, = result["failures"]
    assert failure["rule"] == "max_int8_recall_drop" and failure["actual"] == .07


def test_synthetic(tmp_path):
    result, _ = run_gate(tmp_path)
    assert result["status"] == "PASSED"
    assert {c["rule"] for c in result["checks"]} == {
        "min_recall", "max_fa_per_hour", "max_golden_abs_err", "max_int8_recall_drop"}


def test_workflow():
    workflow = yaml.safe_load((ROOT / ".github/workflows/ci-quality-gate.yml").read_text("utf8"))
    assert {"main", "feat/edge-cpp-engine", "feat/hardcore-grounding", "feat/agent-eval-harness"} <= set(
        workflow["on"]["push"]["branches"]
    )
    assert "pull_request" in workflow["on"]
    jobs = workflow["jobs"]
    upstream = {"backend-pytest", "frontend-build-and-test", "edge-cpp-and-eval"}
    assert set(jobs) == upstream | {"quality-gate"}
    assert set(jobs["quality-gate"]["needs"]) == upstream
    assert all(job["runs-on"] == "ubuntu-latest" for job in jobs.values())
    commands = {name: "\n".join(step.get("run", "") for step in job["steps"])
                for name, job in jobs.items()}
    assert "pytest -q" in commands["edge-cpp-and-eval"]
    assert "ctest" in commands["edge-cpp-and-eval"]
    assert "--self-check-synthetic --output-md gate_report.md" in commands["quality-gate"]
    assert "GITHUB_STEP_SUMMARY" in commands["quality-gate"]


def test_dockerfile():
    dockerfile = (ROOT / "edge/Dockerfile").read_text("utf8").replace("\\\n", " ")
    instructions = [line.split(maxsplit=1) for line in dockerfile.splitlines()
                    if line and not line.startswith("#")]
    assert instructions[0] == ["FROM", "python:3.11-slim"]
    for op, body in instructions:
        assert op in {"FROM", "WORKDIR", "ENV", "RUN", "COPY", "CMD"}
        if op == "COPY":
            assert (ROOT / body.split()[0]).exists()
    assert all(token in dockerfile for token in ("build-essential", "libgtest-dev", "ffmpeg",
                                               "numpy", "pytest", "onnxruntime", "-DBUILD_TARGET=HOST",
                                               "cmake --build", "generate_golden"))
    assert dockerfile.index("COPY edge/python_eval/") < dockerfile.index("cmake --build")
    assert dockerfile.index("ENV EDGE_GOLDEN_DIR=") < dockerfile.index("cmake -S")
    op, body = instructions[-1]
    assert op == "CMD"
    shell, flags, command = json.loads(body)
    assert (shell, flags) == ("sh", "-ec")
    assert "pytest -q" in command and "ctest" in command and "--self-check-synthetic" in command
