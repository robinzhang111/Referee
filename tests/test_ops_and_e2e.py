"""WO-015 packaging, installation and independent-server smoke tests."""

import hashlib
import json
from pathlib import Path
import socket
import subprocess
import sys
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest

from scripts import sync_3090_bundle as bundle
from test_whistle_onnx import tiny_identity_onnx

ROOT = Path(__file__).resolve().parents[1]


def cli(script, *args, cwd):
    return subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / script), *map(str, args)],
                          cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=120)


def model(directory, name="frame_mn10", **extra):
    path = directory / f"{name}.onnx"
    tiny_identity_onnx(path, samples=2)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    path.with_suffix(".meta.json").write_text(json.dumps({"sha256": digest} | extra), encoding="utf-8")
    return path, digest


def test_training_zip_is_clean_and_keeps_lf(tmp_path):
    output = tmp_path / "3090.zip"
    result = cli("sync_3090_bundle.py", "pack-training", "--output", output, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    with ZipFile(output) as package:
        assert package.testzip() is None
        paths = package.namelist()
        assert set(paths) == {f"training/{kit}/{name}" for kit, files in bundle.KIT_FILES.items()
                              for name in bundle.COMMON + files}
        scripts = [name for name in paths if name.endswith(".sh")]
        assert len(scripts) == 4
        for name in scripts:
            raw = package.read(name)
            assert raw == (ROOT / name).read_bytes()
            assert raw.startswith(b"#!/usr/bin/env bash\n") and b"\r" not in raw


def test_install_cli_dry_run_and_atomic_replace(tmp_path):
    import onnxruntime as ort
    import numpy as np

    source, target = tmp_path / "returned", tmp_path / "deployment" / "models"
    source.mkdir()
    path, digest = model(source, target_class_indices=[0])
    vision, _ = model(source, "possession_det", input_width=640, ball_class_ids=[0])
    vision_meta = vision.with_suffix(".meta.json")
    common = ("install-models", "--from-dir", source, "--models-dir", target)
    result = cli("sync_3090_bundle.py", *common, "--dry-run", cwd=tmp_path)
    assert result.returncode == 0 and "dry-run" in result.stdout, result.stderr
    assert digest in result.stdout and "onnx_frame_mn10" in result.stdout
    assert "benchmark_possession.py" in result.stdout and "benchmark_whistle.py" in result.stdout
    assert not target.parent.exists()
    target.mkdir(parents=True)
    old = target / path.name
    old.write_bytes(b"previous model")
    (target / "notes.txt").write_text("keep", encoding="utf-8")
    result = cli("sync_3090_bundle.py", *common, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert old.read_bytes() == path.read_bytes()
    assert (target / "notes.txt").read_text() == "keep"
    assert not (target.parent / ".models.install-lock").exists()
    assert "sha256" in json.loads(vision_meta.read_text())
    assert "sha256" not in json.loads((target / vision_meta.name).read_text())
    session = ort.InferenceSession(str(old), providers=["CPUExecutionProvider"])
    assert session.run(None, {"audio": np.array([[1, 2]], np.float32)})[0].tolist() == [[1., 2.]]


@pytest.mark.parametrize("damage", ["digest", "onnx", "missing-meta"])
def test_bad_bundle_leaves_all_deployed_files_untouched(tmp_path, damage):
    source, target = tmp_path / "returned", tmp_path / "models"
    source.mkdir()
    target.mkdir()
    ok, _ = model(source, "ced_tiny")
    bad, _ = model(source, "frame_mn10")
    meta = bad.with_suffix(".meta.json")
    (target / ok.name).write_bytes(b"existing")
    if damage == "digest":
        meta.write_text(json.dumps({"sha256": "0" * 64}), encoding="utf-8")
        error = "SHA-256"
    elif damage == "onnx":
        bad.write_bytes(b"not a model")
        meta.write_text(json.dumps({"sha256": hashlib.sha256(bad.read_bytes()).hexdigest()}), encoding="utf-8")
        error = "ONNX Runtime"
    else:
        meta.unlink()
        error = ".meta.json"
    result = cli("sync_3090_bundle.py", "install-models", "--from-dir", source,
                 "--models-dir", target, cwd=tmp_path)
    assert result.returncode != 0 and error in result.stderr
    assert {p.name: p.read_bytes() for p in target.iterdir()} == {ok.name: b"existing"}


def test_failed_directory_publish_rolls_back_installed_bundle(tmp_path, monkeypatch):
    source, target = tmp_path / "returned", tmp_path / "models"
    source.mkdir()
    target.mkdir()
    path, _ = model(source)
    (target / path.name).write_bytes(b"existing")
    rename = Path.rename

    def fail(prepared, destination):
        if prepared.name == "prepared":
            raise OSError("injected directory publication failure")
        return rename(prepared, destination)

    monkeypatch.setattr(Path, "rename", fail)
    with pytest.raises(OSError, match="injected"):
        bundle.install_models(source, target)
    assert {p.name: p.read_bytes() for p in target.iterdir()} == {path.name: b"existing"}
    assert not (tmp_path / ".models.install-lock").exists()


def test_real_uvicorn_smoke_completes_and_cleans_up(tmp_path):
    result = cli("e2e_smoke.py", "--timeout", 35, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["status"] == "passed" and summary["uvicorn_exit_code"] == 0
    assert summary["workspace_removed"] and not Path(summary["workspace"]).exists()
    assert summary["clips_count"] == 2 and summary["reviewed_clip_count"] == 1
    assert summary["whistle_times_sec"] == pytest.approx([2, 6.5], abs=.3)
    assert summary["checks"] == [
        "spa_and_assets", "health_detectors_and_defaults", "match_and_auto_upload",
        "analysis_and_clip_sse", "range_and_thumbnail", "review_and_builtin_tags",
        "search_stats_and_csv", "backup",
    ]
    endpoint = urlsplit(summary["url"])
    with pytest.raises(OSError):
        with socket.create_connection((endpoint.hostname, endpoint.port), timeout=.5):
            pytest.fail("Uvicorn socket is still listening")
