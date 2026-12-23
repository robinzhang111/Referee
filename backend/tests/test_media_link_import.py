import json
from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.config import Settings
from app.db.base import Base
from app.db.models import Clip, MediaFile
from app.db.session import create_db_engine
from app.main import create_app
from app.media.ffmpeg_utils import find_executable, run_media_command


BACKEND = Path(__file__).resolve().parents[1]


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path / "no-weights"))
    settings = Settings(data_dir=tmp_path / "data", files_dir=tmp_path / "files",
                        db_path=tmp_path / "data" / "app.sqlite3")
    with TestClient(create_app(settings)) as test_client:
        yield test_client


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "带 空格的原片.mp4"
    audio = (r"aevalsrc=0.08*sin(2*PI*400*t)+0.5*between(t\,2\,2.4)*sin(2*PI*3200*t)"
             r":s=16000:d=6")
    run_media_command([
        find_executable("ffmpeg"), "-v", "error", "-nostdin", "-f", "lavfi", "-i",
        "color=c=blue:s=64x48:r=10:d=6", "-f", "lavfi", "-i", audio,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(path),
    ])
    return path


def make_match(client):
    response = client.post("/api/matches", json={
        "match_format": "5v5", "match_date": "2026-12-16", "home_team": "甲", "away_team": "乙",
    })
    assert response.status_code == 201, response.text
    return response.json()


def link(client, match, path, **options):
    return client.post(f"/api/matches/{match['id']}/media/link", json={"source_path": str(path), **options})


def cut(client, match, media):
    response = client.post("/api/clips", json={
        "match_id": match["id"], "media_id": media["id"], "start_sec": 1.0, "end_sec": 3.0,
    })
    assert response.status_code == 201, response.text
    return response.json()


def test_link_play_waveform_cut_delete(client, source):
    match = make_match(client)
    settings = client.app.state.settings
    original = source.read_bytes()
    response = link(client, match, f'  "{source}"  ', camera_label="主机位", period_label="上半场", notes="原片")
    assert response.status_code == 201, response.text
    media = response.json()["media"]
    assert (media["source_mode"], media["external_path"], media["file_size"]) == (
        "linked", str(source.resolve()), len(original),
    )
    assert media["sha256"].startswith("fast:") and len(media["sha256"]) == 69
    assert (media["media_type"], media["camera_label"], media["period_label"], media["notes"]) == (
        "video", "主机位", "上半场", "原片",
    )
    assert media["has_audio"] and media["has_waveform"] and media["width"] == 64
    assert not any(path.is_file() for path in settings.files_dir.rglob("*"))
    repeat = link(client, match, source, auto_process=True, auto_clip=True)
    assert repeat.status_code == 200 and repeat.json()["duplicate"] is True
    assert repeat.json()["media"]["id"] == media["id"] and repeat.json().get("auto_run_id") is None
    copy = source.with_name("另一文件名.mp4")
    copy.write_bytes(original)
    assert link(client, match, copy).json()["media"]["id"] == media["id"]
    part = client.get(media["stream_url"], headers={"Range": "bytes=8-39"})
    assert part.status_code == 206 and part.content == original[8:40]
    assert part.headers["Content-Range"] == f"bytes 8-39/{len(original)}"
    assert client.get(media["download_url"]).content == original

    waveform = client.get(media["waveform_url"])
    assert waveform.status_code == 200 and max(waveform.json()["peaks"]) > 0.1
    clip = cut(client, match, media)
    recut = client.patch(f"/api/clips/{clip['id']}/recut", json={"start_sec": 0.5, "end_sec": 2.5})
    assert recut.status_code == 200, recut.text
    assert client.get(recut.json()["thumbnail_url"]).content.startswith(b"\xff\xd8")
    with client.app.state.session_factory() as db:
        row = db.get(MediaFile, media["id"])
        assert row.relative_path.startswith(f"linked/{media['id']}/")
        assert not (settings.files_dir / row.relative_path).exists()
        waveform_path = settings.files_dir / row.waveform_path
        clip_path = settings.files_dir / db.get(Clip, clip["id"]).relative_path
    assert waveform_path.is_file() and clip_path.is_file()
    storage = client.get("/api/system/storage-summary").json()
    assert storage["matches"][0]["media_bytes"] == waveform_path.stat().st_size
    assert client.get("/api/system/orphans").json()["items"] == []
    assert client.delete(f"/api/media/{media['id']}").status_code == 204
    assert not waveform_path.exists() and not clip_path.exists()
    assert source.read_bytes() == original


def test_link_auto_clip_and_match_deletion(client, source):
    match = make_match(client)
    original = source.read_bytes()
    response = link(client, match, source, auto_process=True, auto_clip=True)
    assert response.status_code == 201, response.text
    run_id = response.json()["auto_run_id"]
    sse = client.get(f"/api/analysis-runs/{run_id}/events-stream")
    terminal = [json.loads(line[6:]) for line in sse.text.splitlines() if line.startswith("data: ")][-1]
    assert terminal["status"] == "completed" and terminal["clips_count"] >= 1
    assert client.get(response.json()["media"]["waveform_url"]).status_code == 200
    assert client.delete(f"/api/matches/{match['id']}").status_code == 204
    assert source.read_bytes() == original and not Path(match["storage_path"]).exists()


def test_link_missing_source(client, source):
    match = make_match(client)
    media = link(client, match, source).json()["media"]
    clip = cut(client, match, media)
    assert client.get(media["waveform_url"]).status_code == 200
    source.rename(source.with_name("已移动.mp4"))
    for url in (media["stream_url"], media["download_url"], media["waveform_url"]):
        response = client.get(url)
        assert response.status_code == 404 and "本机原片已移动或不存在" in response.json()["detail"]
    for method, url, body in (
        ("POST", f"/api/media/{media['id']}/analysis-runs", {}),
        ("POST", "/api/clips", {"match_id": match["id"], "media_id": media["id"], "start_sec": 1, "end_sec": 2}),
        ("PATCH", f"/api/clips/{clip['id']}/recut", {"start_sec": 1, "end_sec": 2}),
    ):
        response = client.request(method, url, json=body)
        assert response.status_code == 404 and "本机原片已移动或不存在" in response.json()["detail"]


def test_link_rejects_invalid_and_owned_paths(client, source):
    match = make_match(client)
    invalid = source.with_name("伪造.mp4")
    invalid.write_bytes(b"not a movie")
    wrong_extension = source.with_suffix(".exe")
    wrong_extension.write_bytes(source.read_bytes())
    owned = Path(match["storage_path"]) / "原片.mp4"
    owned.parent.mkdir(parents=True)
    owned.write_bytes(source.read_bytes())
    for path in (source.parent, source.name, source.with_name("不存在.mp4"), invalid, wrong_extension, owned):
        response = link(client, match, path)
        assert response.status_code == 422, response.text
    assert client.get(f"/api/matches/{match['id']}/media").json() == {"items": []}
    assert owned.read_bytes() == source.read_bytes()


def test_link_migration_preserves_existing_media_and_dependents(tmp_path):
    config = Config(str(BACKEND / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND / "alembic"))
    engine = create_db_engine(tmp_path / "migration.sqlite3")

    def migrate(action, revision):
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            action(config, revision)

    try:
        migrate(command.upgrade, "0004")
        with engine.begin() as db:
            db.exec_driver_sql("INSERT INTO matches (id, match_date, home_team, away_team, created_at, updated_at)"
                               " VALUES ('m','2026-12-16','A','B',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)")
            db.exec_driver_sql("INSERT INTO media_files (id, match_id, media_type, original_name, display_name,"
                               " relative_path, file_size, sha256, imported_at)"
                               " VALUES ('v','m','video','v','v','v.mp4',1,'hash',CURRENT_TIMESTAMP)")
            db.exec_driver_sql("INSERT INTO clips (id, match_id, media_id, start_sec, end_sec, created_at)"
                               " VALUES ('c','m','v',0,2,CURRENT_TIMESTAMP)")
        migrate(command.upgrade, "head")
        with engine.begin() as db:
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0006"
            assert db.execute(text("SELECT source_mode, external_path FROM media_files")).one() == ("managed", None)
            assert compare_metadata(MigrationContext.configure(db), Base.metadata) == []
            with pytest.raises(IntegrityError, match="CHECK constraint"):
                db.exec_driver_sql("UPDATE media_files SET source_mode='other'")
        migrate(command.downgrade, "0005")
        with engine.connect() as db:
            assert "source_mode" not in {col["name"] for col in inspect(db).get_columns("media_files")}
            assert "storage_folder" in {col["name"] for col in inspect(db).get_columns("matches")}
        migrate(command.downgrade, "0004")
        with engine.connect() as db:
            assert db.scalar(text("SELECT relative_path FROM media_files")) == "v.mp4"
            assert db.scalar(text("SELECT media_id FROM clips")) == "v"
            assert db.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    finally:
        engine.dispose()
