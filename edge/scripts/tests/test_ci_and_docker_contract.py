import json
from pathlib import Path
import shlex

import yaml

ROOT = Path(__file__).resolve().parents[3]
WORKFLOW = yaml.safe_load((ROOT / ".github/workflows/ci-quality-gate.yml").read_text("utf8"))
JOBS = WORKFLOW["jobs"]
GTEST = "-DEDGE_GTEST_DIR=/usr/src/googletest"
DOCKER = (ROOT / "edge/Dockerfile").read_text("utf8").replace("\\\n", " ")


def commands(job):
    return "\n".join(step["run"] for step in JOBS[job]["steps"] if "run" in step).replace("\\\n", " ")


def test_full_stack_workflow():
    triggers = WORKFLOW["on"]
    assert set(triggers["push"]["branches"]) == {
        "main", "feat/edge-cpp-engine", "feat/hardcore-grounding", "feat/agent-eval-harness",
    }
    assert "pull_request" in triggers and not triggers["pull_request"]
    upstream = {"backend-pytest", "frontend-build-and-test", "edge-cpp-and-eval"}
    assert set(JOBS) == upstream | {"quality-gate"}
    assert set(JOBS["quality-gate"]["needs"]) == upstream
    assert all(job["runs-on"] == "ubuntu-latest" for job in JOBS.values())
    assert all(not JOBS[name].get("needs") for name in upstream)
    gate = commands("quality-gate")
    assert "--self-check-synthetic --output-md gate_report.md" in gate
    assert 'cat gate_report.md >> "$GITHUB_STEP_SUMMARY"' in gate


def test_backend_and_frontend_commands():
    backend = commands("backend-pytest")
    for token in ("ffmpeg", "backend[dev]", "onnxruntime", "numpy", "pip check",
                  "pytest -q -p no:cacheprovider ../tests tests"):
        assert token in backend
    frontend = commands("frontend-build-and-test")
    for token in ("npm ci", "npx tsc --noEmit", "npm run test", "npm run build"):
        assert token in frontend


def test_host_build_uses_local_gtest():
    edge = commands("edge-cpp-and-eval")
    stages = ("export_mel_backbone", "generate_golden", "cmake -S edge/cpp", "cmake --build",
              "ctest --test-dir /tmp/host --output-on-failure", "pytest -q edge/python_eval/tests edge/scripts/tests")
    positions = [edge.index(stage) for stage in stages]
    assert positions == sorted(positions)
    for script in (edge, DOCKER):
        configs = [line.split("&&")[0] for line in script.splitlines() if "cmake -S" in line]
        assert configs
        for command in configs:
            assert {"-DBUILD_TARGET=HOST", "-DBUILD_TESTING=ON", GTEST} <= set(shlex.split(command))


def test_docker_build_context():
    installs = [line for line in DOCKER.splitlines() if "apt-get install" in line]
    assert len(installs) == 1
    assert {"ca-certificates", "build-essential", "cmake", "ffmpeg", "libgtest-dev"} <= set(installs[0].split())
    copies = [line for line in DOCKER.splitlines() if line.startswith("COPY ")]
    assert copies
    for line in copies:
        for source in shlex.split(line)[1:-1]:
            path = (ROOT / source).resolve()
            assert path.is_relative_to(ROOT) and path.exists(), source
    shell, flags, cmd = json.loads(DOCKER.strip().splitlines()[-1].removeprefix("CMD "))
    assert (shell, flags) == ("sh", "-ec")
    assert "pytest -q" in cmd and "ctest" in cmd and "--self-check-synthetic" in cmd
