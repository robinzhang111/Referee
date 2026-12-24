"""Offline checks for the RK3588 deployment entry points."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.rk3588 import doctor_rk3588 as doctor

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts" / "rk3588"


@pytest.mark.parametrize("name", sorted(path.name for path in SCRIPTS.glob("*.sh")))
def test_shell_scripts_use_lf_and_parse(tmp_path, name):
    contents = (SCRIPTS / name).read_bytes()
    assert b"\r" not in contents and contents.endswith(b"\n")
    assert b"set -euo pipefail" in contents.splitlines()

    git_bash = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/bin/bash.exe"
    bash = str(git_bash) if os.name == "nt" and git_bash.is_file() else shutil.which("bash")
    assert bash, "Bash is required for syntax checks. On Windows use Git Bash."
    script = tmp_path / name
    script.write_bytes(contents)
    result = subprocess.run(
        [bash, "--noprofile", "--norc", "-n", name],
        cwd=tmp_path, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr


def test_templates_render_and_use_the_same_port(tmp_path):
    repo = tmp_path / "field station %i"
    templates = repo / "scripts" / "rk3588"
    templates.mkdir(parents=True)
    for name in ("referee-irs.service", "referee-irs-kiosk.desktop"):
        source = SCRIPTS / f"{name}.template"
        shutil.copyfile(source, templates / source.name)
        template = source.read_text(encoding="utf-8")
        assert "__REPO_DIR__" in template and "__PORT__" in template
    assert "User=__USER__" in (templates / "referee-irs.service.template").read_text(encoding="utf-8")

    installer = (SCRIPTS / "install_rk3588.sh").read_text(encoding="utf-8")
    renderer = installer.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    result = subprocess.run(
        [sys.executable, "-B", "-c", renderer, repo.as_posix(), "referee", "8011", str(tmp_path)],
        cwd=tmp_path, capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 0, result.stderr

    service = (tmp_path / "referee-irs.service").read_text(encoding="utf-8")
    desktop = (tmp_path / "referee-irs-kiosk.desktop").read_text(encoding="utf-8")
    assert not re.search(r"__[A-Z_]+__", service + desktop)
    escaped_repo = repo.as_posix().replace("%", "%%")
    assert f"WorkingDirectory={escaped_repo}/backend" in service
    assert "User=referee" in service
    assert "Environment=REVIEW_PORT=8011" in service
    assert (
        f'ExecStart=":{escaped_repo}/backend/.venv/bin/uvicorn" '
        "app.main:app --host 0.0.0.0 --port 8011"
    ) in service
    assert {"Restart=on-failure", "RestartSec=3", "KillMode=mixed", "TimeoutStopSec=15"} <= set(
        service.splitlines()
    )
    assert f'Exec=/bin/bash "{escaped_repo}/scripts/rk3588/kiosk_launch.sh" 8011' in desktop
    kiosk = (SCRIPTS / "kiosk_launch.sh").read_text(encoding="utf-8")
    assert 'base_url="http://127.0.0.1:$port"' in kiosk
    assert '"$base_url/api/health"' in kiosk and '"$base_url/irs"' in kiosk
    for flag in (
        "--kiosk", "--noerrdialogs", "--disable-infobars", "--overscroll-history-navigation=0",
        "--touch-events=enabled", "--autoplay-policy=no-user-gesture-required",
    ):
        assert flag in kiosk


@pytest.mark.parametrize("smoke_cut", [False, True])
def test_doctor_json_cli_without_ffmpeg(tmp_path, smoke_cut):
    env = {**os.environ, "PATH": str(tmp_path), "TEMP": str(tmp_path), "TMP": str(tmp_path),
           "TMPDIR": str(tmp_path)}
    command = [sys.executable, "-B", str(SCRIPTS / "doctor_rk3588.py"), "--json"]
    if smoke_cut:
        command.append("--smoke-cut")
    result = subprocess.run(command, cwd=tmp_path, env=env, capture_output=True, text=True, timeout=10)
    assert result.returncode == int(smoke_cut), result.stderr
    checks = json.loads(result.stdout)["checks"]
    assert {"platform", "ffmpeg", "h264_rkmpp", "devices", "storage", "model"} <= checks.keys()
    assert checks["ffmpeg"] == {"status": "warning", "ffmpeg": None, "ffprobe": None}
    assert checks["h264_rkmpp"] == {"status": "warning", "available": False}
    assert isinstance(checks["devices"]["video_devices"], list)
    assert isinstance(checks["devices"]["audio_devices"], list)
    if smoke_cut:
        assert checks["smoke_cut"]["status"] == "error"
    else:
        assert "smoke_cut" not in checks
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(("system", "machine"), [("Windows", "AMD64"), ("Linux", "aarch64")])
def test_doctor_reports_platform_devices_and_model_priority(tmp_path, monkeypatch, capsys, system, machine):
    monkeypatch.setattr(doctor, "REPO_DIR", tmp_path)
    monkeypatch.setattr(doctor.platform, "system", lambda: system)
    monkeypatch.setattr(doctor.platform, "machine", lambda: machine)
    monkeypatch.setattr(doctor.os, "access", lambda *_: False)
    monkeypatch.setattr(doctor.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setenv("LC_ALL", "C")
    backend = "v4l2" if system == "Linux" else "dshow"
    audio_backend = "alsa" if system == "Linux" else "dshow"
    devices = {
        "video_devices": [{"id": "video", "label": "UVC", "backend": backend}],
        "audio_devices": [{"id": "audio", "label": "USB Mic", "backend": audio_backend}],
        "supports_rkmpp": system == "Linux",
    }
    monkeypatch.setattr(doctor, "list_live_devices", lambda: devices)

    baseline = tmp_path / "models/frame_mn10.onnx"
    finetuned = tmp_path / "models/finetuned/frame_mn10.onnx"
    finetuned.parent.mkdir(parents=True)
    baseline.touch()
    assert doctor.check_model()["path"] == str(baseline)
    finetuned.touch()

    assert doctor.main(["--json"]) == 0
    checks = json.loads(capsys.readouterr().out)["checks"]
    assert checks["platform"]["system"] == system
    assert checks["platform"]["status"] == ("ok" if system == "Linux" else "warning")
    assert checks["devices"]["video_devices"] == devices["video_devices"]
    assert checks["devices"]["audio_devices"] == devices["audio_devices"]
    assert checks["h264_rkmpp"]["available"] == devices["supports_rkmpp"]
    assert Path(checks["storage"]["path"]) == tmp_path
    assert checks["storage"]["kind"] == "temp"
    assert checks["model"]["path"] == str(finetuned)
    assert doctor.main([]) == 0
    assert "USB Mic" in capsys.readouterr().out
