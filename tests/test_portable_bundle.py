import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from scripts import build_portable_windows as builder
from scripts import doctor_portable as doctor


@pytest.fixture
def project(tmp_path, monkeypatch):
    root = tmp_path / "模拟 开发目录"
    sources = {
        "backend/app/main.py": "app = None",
        "backend/alembic/versions/0006.py": "revision = '0006'",
        "backend/alembic.ini": "[alembic]",
        "backend/pyproject.toml": '[project]\nversion = "0.1.0"\n',
        "frontend/dist/index.html": "<html></html>",
        "frontend/dist/assets/index.js": "export {}",
        "scripts/doctor_portable.py": "# doctor",
        "backend/app/.env": "VLM_API_KEY=fixture-secret",
        "backend/app/__pycache__/main.pyc": "cache",
        "backend/app/.ssh/id_ed25519": "key",
        "backend/.venv/Scripts/activate.bat": "absolute developer path",
        "frontend/dist/.env.local": "VLM_API_KEY=fixture-secret",
        "data/app.sqlite3": "private database",
        "data/files/match.mp4": "private video",
        "models/frame_mn10.onnx": "fine-tuned",
        "models/pretrained_backup/frame_mn10.onnx": "old",
        "models/model.onnx.part": "partial",
        "tools/python.exe": "python fixture",
        "tools/ffmpeg.exe": "ffmpeg fixture",
        "tools/ffprobe.exe": "ffprobe fixture",
    }
    for relative, content in sources.items():
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    weight = root / "models/frame_mn10.onnx"
    weight.with_suffix(".meta.json").write_text(json.dumps({"sha256": doctor.sha256(weight)}), encoding="utf-8")
    monkeypatch.setattr(builder, "python_files", lambda _: ({
        Path("runtime/python/python.exe"): root / "tools/python.exe"
    }, "python314._pth", ".\n../../app/backend\nimport site\n", "3.14.3"))
    return root


def test_dry_run_outputs_plan_without_writing_and_reports_missing_frontend(tmp_path, project, capsys):
    output = tmp_path / "还不存在" / "临场"
    args = ["--output-dir", str(output), "--dry-run", "--ffmpeg-dir", str(project / "tools")]
    assert builder.main(args, project=project) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["mode"] == "full" and result["estimated_bytes"] > 0
    assert {"app/backend", "runtime/python", "data"} <= set(result["components"])
    assert not output.parent.exists()
    (project / "frontend/dist/index.html").unlink()
    assert builder.main(args, project=project) == 1
    assert "npm run build" in json.loads(capsys.readouterr().out)["missing"][0]
    assert not output.parent.exists()


def test_app_update_zip_excludes_runtime_and_data(tmp_path, project, monkeypatch):
    target = tmp_path / "临场 应用更新"
    monkeypatch.setattr(builder, "python_files", lambda _: pytest.fail("增量包无需探测 Python"))
    assert builder.main(["--output-dir", str(target), "--app-only", "--zip", "--no-models"], project=project) == 0
    assert not (target / "runtime").exists() and not (target / "data").exists()
    with ZipFile(target.with_name(target.name + "-app-update.zip")) as archive:
        assert archive.testzip() is None
        assert {"升级说明.txt", "启动临场.cmd", "环境自检.cmd", "app/backend/alembic/versions/0006.py"} <= set(archive.namelist())
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["package_type"] == "app-only" and manifest["models"] == []
        assert not any(name.startswith(("data/", "runtime/")) for name in archive.namelist())


@pytest.fixture
def full_bundle(tmp_path, project):
    target = tmp_path / "临场 测试包"
    assert builder.main(["--output-dir", str(target), "--ffmpeg-dir", str(project / "tools"), "--skip-verify"],
                        project=project) == 0
    return target


def test_full_package_privacy_layout_and_model_manifest(full_bundle):
    target = full_bundle
    assert {p.name for p in (target / "data").iterdir()} == {".gitkeep"}
    assert not any(doctor.excluded(p.name) for p in target.rglob("*"))
    assert not (target / "app/models/pretrained_backup").exists()
    manifest = json.loads((target / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == "0.1.0" and manifest["python_version"] == "3.14.3"
    assert manifest["ffmpeg"] == {"included": True, "verified": False}
    weight = target / "app/models/frame_mn10.onnx"
    assert manifest["models"] == [{"name": weight.name, "sha256": doctor.sha256(weight)}]
    assert "import site" in (target / "runtime/python/python314._pth").read_text()
    launch = (target / "启动临场.cmd").read_text(encoding="utf-8")
    assert r'"%~dp0runtime\python\python.exe"' in launch
    assert r'"PATH=%~dp0runtime\ffmpeg;%PATH%"' in launch
    assert r'"DATA_DIR=%~dp0data"' in launch
    assert "instance_lock" in launch and "pause" in launch and "--launch" in launch


def test_doctor_success_existing_user_data_and_failures(full_bundle, monkeypatch, capsys):
    target = full_bundle
    calls = []

    def fake_run(args, env, cwd):
        calls.append(args)
        assert env["DB_PATH"] == str(target / "data/app.sqlite3")
        assert env["FILES_DIR"] == str(target / "data/files")
        assert "VLM_API_KEY" not in env
        assert cwd == target / "app/backend"
        return "3.14.3" if "-c" in args else "ffmpeg fixture version"

    monkeypatch.setenv("VLM_API_KEY", "never copy fixture token")
    monkeypatch.setattr(doctor, "run_checked", fake_run)
    monkeypatch.setattr(doctor, "smoke_test", lambda _: {"/": 200})
    (target / "data/app.sqlite3").write_text("user's existing data", encoding="utf-8")
    args = ["--bundle-root", str(target), "--smoke", "--json"]
    assert doctor.main(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["ok"] and report["smoke"] == {"/": 200} and len(calls) == 3
    assert all(str(target) in args[0] for args in calls)
    assert "user's existing data" == (target / "data/app.sqlite3").read_text(encoding="utf-8")
    (target / "app/models/frame_mn10.onnx").write_bytes(b"corrupt")
    (target / "app/frontend/dist/index.html").unlink()
    assert doctor.main(args) == 1
    errors = json.loads(capsys.readouterr().out)["errors"]
    assert any("SHA-256 不匹配" in msg for msg in errors)
    assert any("缺少关键文件" in msg for msg in errors)


def test_failed_release_verification_does_not_publish(tmp_path, project, monkeypatch):
    def failed_smoke(command, **kwargs):
        assert command[-1] == "--smoke"
        assert kwargs["check"]
        raise builder.subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(builder.subprocess, "run", failed_smoke)
    target = tmp_path / "临场 失败包"
    assert builder.main(["--output-dir", str(target), "--ffmpeg-dir", str(project / "tools"), "--zip"],
                        project=project) == 1
    assert not target.exists()
    assert not target.with_suffix(".zip").exists()
    assert not list(tmp_path.glob(".portable-*"))
