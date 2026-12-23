import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from threading import Barrier, Lock, get_ident

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text

from app.config import Settings
from app.db.instance_lock import InstanceAlreadyRunning, instance_lock, read_instance_metadata
from app.db.session import create_db_engine
from app.main import create_app
from app.media import clipper, probe_media
from app.media.ffmpeg_utils import find_executable, run_media_command
from app.services import clip_service, maintenance_service
from app.services.media_service import RANGE_BUFFER_BYTES, iter_file_range


BACKEND = Path(__file__).resolve().parents[1] / "backend"
INDEX_COLUMNS = {
    "ix_whistle_events_media_time": ("whistle_events", ["media_id", "whistle_time_sec"]),
    "ix_clips_match_status": ("clips", ["match_id", "status"]),
    "ix_clips_media_event": ("clips", ["media_id", "whistle_event_id"]),
    "ix_clip_tags_tag_id": ("clip_tags", ["tag_id"]),
    "ix_reviews_status_call": ("reviews", ["review_status", "call_result"]),
    "ix_analysis_runs_media_created": ("analysis_runs", ["media_id", "created_at"]),
}


def test_query_indexes_upgrade_and_downgrade(tmp_path):
    engine = create_db_engine(tmp_path / "migration.sqlite3")
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))

    def migrate(action, version):
        with engine.begin() as db:
            config.attributes["connection"] = db
            action(config, version)

    try:
        migrate(command.upgrade, "0002")
        migrate(command.upgrade, "0003")
        with engine.connect() as db:
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0003"
            rows = dict(db.execute(text("SELECT name, tbl_name FROM sqlite_master WHERE type = 'index'")).all())
            for index, (table, columns) in INDEX_COLUMNS.items():
                assert rows[index] == table
                assert [row[2] for row in db.exec_driver_sql(f"PRAGMA index_info({index})")] == columns
            plan = db.exec_driver_sql(
                "EXPLAIN QUERY PLAN SELECT * FROM whistle_events WHERE media_id='m' ORDER BY whistle_time_sec"
            ).all()
            assert any("ix_whistle_events_media_time" in row[3] for row in plan)
        migrate(command.downgrade, "0002")
        with engine.connect() as db:
            names = set(db.scalars(text("SELECT name FROM sqlite_master WHERE type = 'index'")))
            assert INDEX_COLUMNS.keys().isdisjoint(names)
            assert "end_source" in db.exec_driver_sql("SELECT * FROM whistle_events").keys()
    finally:
        engine.dispose()


@pytest.fixture
def source_video(tmp_path):
    path = tmp_path / "game.mp4"
    run_media_command([
        find_executable("ffmpeg"), "-v", "error", "-nostdin", "-f", "lavfi", "-i",
        "testsrc2=s=160x90:r=30:d=12", "-c:v", "libx264", "-g", "60", "-pix_fmt", "yuv420p", str(path),
    ])
    return path


def test_two_stage_seek_and_precise_clip_duration(tmp_path, source_video, monkeypatch):
    commands = []
    original = clipper.run_media_command

    def capture(command):
        commands.append(command)
        return original(command)

    monkeypatch.setattr(clipper, "run_media_command", capture)
    artifact = clipper.cut_clip(source_video, tmp_path / "cut.mp4", 8, 10.5)
    command, = commands
    input_index = command.index("-i")
    assert command[input_index - 2:input_index] == ["-ss", "6.0"]
    assert command[input_index + 2:input_index + 6] == ["-ss", "2.0", "-t", "2.5"]
    assert abs(probe_media(artifact.path).duration_sec - 2.5) < .25
    assert artifact.file_size > 0
    first_frame = ["-frames:v", "1", "-vf", "scale=32:18", "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"]
    ffmpeg = [find_executable("ffmpeg"), "-v", "error"]
    expected = run_media_command(ffmpeg + ["-i", str(source_video), "-ss", "8"] + first_frame)
    actual = run_media_command(ffmpeg + ["-i", str(artifact.path)] + first_frame)
    assert len(actual) == len(expected) == 32 * 18
    assert sum(abs(left - right) for left, right in zip(actual, expected)) / len(expected) < 5


def test_batch_parallel_ffmpeg_and_serial_database(client, match_payload, source_video, monkeypatch):
    match_id = client.post("/api/matches", json=match_payload).json()["id"]
    response = client.post(f"/api/matches/{match_id}/media/upload",
                           files={"file": ("game.mp4", source_video.read_bytes(), "video/mp4")})
    assert response.status_code == 201, response.text
    media_id = response.json()["media"]["id"]
    ids = []
    for start in (1, 3, 5, 8):
        event = client.post(f"/api/media/{media_id}/whistle-events", json={
            "whistle_time_sec": start + 1, "suggested_start_sec": start, "suggested_end_sec": start + 2,
        })
        assert event.status_code == 201, event.text
        ids.append(event.json()["id"])
    original, persist = clip_service._encode_files, clip_service._save_clip
    gate, mutex = Barrier(2, timeout=10), Lock()
    encode_threads, commit_threads = set(), []
    current = peak = 0

    def inspect_encode(*args):
        nonlocal current, peak
        with mutex:
            encode_threads.add(get_ident())
            current += 1
            peak = max(peak, current)
        try:
            gate.wait()
            return original(*args)
        finally:
            with mutex:
                current -= 1

    def inspect_write(*args):
        commit_threads.append(get_ident())
        return persist(*args)

    monkeypatch.setattr(clip_service.os, "cpu_count", lambda: 8)
    monkeypatch.setattr(clip_service, "_encode_files", inspect_encode)
    monkeypatch.setattr(clip_service, "_save_clip", inspect_write)
    accepted = client.post("/api/clips/batch", json={"media_id": media_id, "event_ids": ids})
    assert accepted.status_code == 202, accepted.text
    with client.app.state.task_runner.subscribe(accepted.json()["job_id"]) as events:
        while (last := events.get(timeout=30))["status"] not in ("completed", "failed"):
            pass
    assert last["status"] == "completed", last
    assert last["events_count"] == 4 and peak == len(encode_threads) == 2
    assert len(commit_threads) == 4 and len(set(commit_threads)) == 1
    assert encode_threads.isdisjoint(commit_threads)
    clips = client.get(f"/api/matches/{match_id}/clips").json()["items"]
    assert {clip["whistle_event_id"] for clip in clips if clip["status"] == "ready"} == set(ids)
    assert all(client.get(clip["thumbnail_url"]).content.startswith(b"\xff\xd8") for clip in clips)


def test_range_buffer_preserves_exact_bytes(tmp_path):
    path = tmp_path / "range.bin"
    data = bytes(range(251)) * 5000
    path.write_bytes(data)
    start, end = 97, 97 + 2 * RANGE_BUFFER_BYTES + 17
    chunks = list(iter_file_range(path, start, end))
    assert [len(chunk) for chunk in chunks] == [512 * 1024, 512 * 1024, 18]
    assert b"".join(chunks) == data[start:end + 1]


def test_instance_lock_rejects_second_process_and_releases(tmp_path):
    data = tmp_path / "instance"
    env = os.environ | {"DATA_DIR": str(data), "PYTHONIOENCODING": "utf-8",
                        "PYTHONDONTWRITEBYTECODE": "1"}

    def check():
        return subprocess.run([sys.executable, "-B", "-m", "app.db.instance_lock"],
                              cwd=BACKEND, env=env, capture_output=True, encoding="utf-8", timeout=20)

    with instance_lock(data, 8042):
        assert read_instance_metadata(data) == {"pid": os.getpid(), "port": 8042}
        with pytest.raises(InstanceAlreadyRunning, match="http://127.0.0.1:8042/"):
            with instance_lock(data, 8043):
                pytest.fail("duplicate lock was acquired")
        child = check()
        assert child.returncode == 2, child.stderr
        assert "已有" in child.stdout and "http://127.0.0.1:8042/" in child.stdout
    assert not (data / ".server.json").exists() and (data / ".server.lock").exists()
    assert check().returncode == 0
    with instance_lock(data, 8043):
        assert read_instance_metadata(data)["port"] == 8043


def test_lifespan_locks_each_data_directory_independently(tmp_path, settings):
    first_settings = settings.model_copy(update={"server_port": 8042})
    other = tmp_path / "separate"
    second_settings = Settings(data_dir=other, files_dir=other / "files",
                               db_path=other / "app.sqlite3", server_port=8043)
    with TestClient(create_app(first_settings)) as first:
        assert first.get("/api/health").json()["status"] == "ok"
        with pytest.raises(InstanceAlreadyRunning, match="8042"):
            with TestClient(create_app(first_settings)):
                pytest.fail("second lifespan unexpectedly started")
        with TestClient(create_app(second_settings)) as second:
            assert second.get("/api/health").json()["status"] == "ok"
            assert read_instance_metadata(other)["port"] == 8043
    with TestClient(create_app(first_settings)) as restarted:
        assert restarted.get("/api/health").json()["status"] == "ok"


def test_log_rotation_tail_events_and_credential_redaction(app, settings, tmp_path, monkeypatch):
    secret = "vlm-credential-for-test-only"
    monkeypatch.setenv("VLM_API_KEY", secret)
    with TestClient(app, raise_server_exceptions=False) as client:
        logger = app.state.runtime_logger
        handler, = logger.handlers
        assert (handler.maxBytes, handler.backupCount, handler.encoding) == (5 * 1024 * 1024, 3, "utf-8")
        logger.info("before rotation")
        handler.doRollover()
        logger.info("injected=%s Authorization: Bearer some-other-secret", secret)
        result = client.post("/api/system/backup", json={"target_dir": str(tmp_path / "backup")})
        assert result.status_code == 200, result.text

        def fail(*args):
            raise RuntimeError(secret)

        monkeypatch.setattr(maintenance_service, "storage_summary", fail)
        assert client.get("/api/system/storage-summary").status_code == 500
        raw = settings.log_path.read_text(encoding="utf-8")
        assert secret not in raw and "some-other-secret" not in raw
        assert "operation=backup status=200" in raw
        assert "unhandled_exception" in raw and "RuntimeError" in raw
        with settings.log_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({"message": secret, "nested": {"api_key": "legacy-key"}}) + "\n")
        all_logs = client.get("/api/system/logs", params={"lines": 100}).json()
        assert all_logs["log_path"] == str(settings.log_path)
        assert any("before rotation" in line for line in all_logs["lines"])
        assert secret not in json.dumps(all_logs) and "legacy-key" not in json.dumps(all_logs)
        assert len(client.get("/api/system/logs?lines=1").json()["lines"]) == 1
        assert client.get("/api/system/logs?lines=0").status_code == 422
        assert client.get("/api/system/logs?lines=501").status_code == 422
        assert all(isinstance(json.loads(line), dict) for line in all_logs["lines"])
    assert "service_stop" in settings.log_path.read_text(encoding="utf-8")


def test_missing_log_file_returns_empty(app, settings):
    with TestClient(app) as client:
        # Temporarily point the diagnostics reader at an empty isolated folder.
        settings.data_dir = settings.data_dir / "not-created"
        assert client.get("/api/system/logs").json() == {"log_path": str(settings.log_path), "lines": []}


def test_start_cmd_embedded_powershell_parses():
    command = shutil.which("powershell.exe") or shutil.which("pwsh")
    if command is None:
        pytest.skip("PowerShell runtime is not installed on this host")
    batch = (BACKEND.parent / "start.cmd").read_text(encoding="utf-8")
    scripts = re.findall(r'-Command "([^"]+)"', batch)
    assert len(scripts) == 2 and "-m app.db.instance_lock" in batch
    script = """
$errorsFound = @()
foreach ($line in ($env:REVIEW_PS_SNIPPETS | ConvertFrom-Json)) {
    $tokens = $null
    $parseErrors = $null
    [System.Management.Automation.Language.Parser]::ParseInput($line, [ref]$tokens, [ref]$parseErrors) | Out-Null
    $errorsFound += $parseErrors
}
if ($errorsFound.Count) { $errorsFound | Write-Output; exit 1 }
"""
    result = subprocess.run([command, "-NoProfile", "-NonInteractive", "-Command", script],
                            env=os.environ | {"REVIEW_PS_SNIPPETS": json.dumps(scripts)},
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0, result.stdout + result.stderr
