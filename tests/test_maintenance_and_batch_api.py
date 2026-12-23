from contextlib import closing
import hashlib
import json
import sqlite3

from fastapi import HTTPException

from app.services import review_service
from test_legacy_import import LEGACY_DDL
from test_possession_detectors import tiny_detection_onnx


SYSTEM = "/api/system"


def _write(root, relative, content):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def _artifact_graph(db_session, settings, graph):
    match_id = graph["match"].id
    media, clip = graph["media"], graph["clips"][0]
    media.relative_path = f"matches/{match_id}/match.mp4"
    media.waveform_path = f"matches/{match_id}/waveform.json"
    clip.relative_path = f"clips/{match_id}/clip.mp4"
    clip.thumbnail_path = f"clips/{match_id}/thumbnail.jpg"
    clip.status = "ready"
    graph["events"][0].status = "clipped"
    paths = {}
    for name, relative in (("media", media.relative_path), ("waveform", media.waveform_path),
                           ("clip", clip.relative_path), ("thumbnail", clip.thumbnail_path)):
        paths[name] = _write(settings.files_dir, relative, name.encode())
    db_session.commit()
    return paths


def test_batch_review_preserves_fields_and_appends_revisions(client, populated_graph):
    first, second, third = [clip.id for clip in populated_graph["clips"]]
    tag = populated_graph["tag"].id
    new_tag = client.post("/api/tags", json={"group_name": "自定义", "name": "批量追加"}).json()["id"]
    endpoint = "/api/reviews/batch"
    before = client.get(f"/api/clips/{first}/review").json()
    for body in ({"clip_ids": []}, {"clip_ids": [first, "missing"]},
                 {"clip_ids": [first], "remove_tag_ids": ["missing"]}):
        assert client.post(endpoint, json=body).status_code == 422
    assert client.get(f"/api/clips/{first}/review").json() == before
    result = client.post(endpoint, json={"clip_ids": [first, second, first, third],
                                         "review_status": "reviewed", "call_result": None,
                                         "add_tag_ids": [new_tag], "remove_tag_ids": []})
    assert result.json() == {"updated_count": 3, "clip_ids": [first, second, third]}
    updated = client.get(f"/api/clips/{first}/review").json()
    assert set(updated["tag_ids"]) == {tag, new_tag}
    assert updated["summary"] == before["summary"] and updated["call_result"] == before["call_result"]
    assert updated["revision_count"] == 2
    assert client.post(endpoint, json={"clip_ids": [first], "call_result": "",
                                       "remove_tag_ids": [new_tag]}).status_code == 200
    revisions = client.get(f"/api/clips/{first}/review/revisions").json()["items"]
    assert [row["version"] for row in revisions] == [1, 2, 3]
    assert revisions[-1]["snapshot"]["tag_ids"] == [tag]


def test_batch_review_rolls_back_when_second_update_fails(client, populated_graph, monkeypatch):
    first, second = [clip.id for clip in populated_graph["clips"][:2]]
    before = client.get(f"/api/clips/{first}/review").json()
    save = review_service.save_review

    def fail_second(db, clip_id, payload):
        if clip_id == second:
            raise HTTPException(422, "injected failure")
        return save(db, clip_id, payload)

    monkeypatch.setattr(review_service, "save_review", fail_second)
    assert client.post("/api/reviews/batch", json={"clip_ids": [first, second],
                                                  "review_status": "flagged"}).status_code == 422
    assert client.get(f"/api/clips/{first}/review").json() == before


def test_batch_delete_reuses_clip_cleanup_and_reports_missing(client, db_session, settings, populated_graph):
    paths = _artifact_graph(db_session, settings, populated_graph)
    clip = populated_graph["clips"][0]
    endpoint = "/api/clips/batch-delete"
    assert client.post(endpoint, json={"clip_ids": []}).status_code == 422
    response = client.post(endpoint, json={"clip_ids": [clip.id, "missing", clip.id]})
    assert response.json() == {"deleted_count": 1, "deleted_ids": [clip.id], "missing_ids": ["missing"]}
    assert not paths["clip"].exists() and not paths["thumbnail"].exists() and paths["media"].exists()
    events = client.get(f"/api/media/{clip.media_id}/whistle-events").json()["items"]
    assert next(event for event in events if event["id"] == clip.whistle_event_id)["status"] == "confirmed"


def test_storage_orphan_preview_and_confirmed_cleanup(client, db_session, settings, populated_graph):
    paths = _artifact_graph(db_session, settings, populated_graph)
    orphan = _write(settings.files_dir, "matches/extra/unindexed.bin", b"old")
    spare = _write(settings.files_dir, "clips/extra/unindexed.mp4", b"newer")
    export = _write(settings.files_dir, "exports/package.zip", b"zip")
    summary = client.get(SYSTEM + "/storage-summary").json()
    assert summary["db_size_bytes"] == settings.db_path.stat().st_size
    assert summary["categories"] == {"matches": 16, "clips": 18, "exports": 3}
    assert summary["total_files_bytes"] == 37 and summary["matches"][0]["total_bytes"] == 26
    preview = client.get(SYSTEM + "/orphans").json()
    assert preview["total_bytes"] == 8
    assert {item["relative_path"] for item in preview["items"]} == {
        "matches/extra/unindexed.bin", "clips/extra/unindexed.mp4",
    }
    cleaner = SYSTEM + "/orphans/clean"
    for confirm, relative in ((False, "matches/extra/unindexed.bin"), (1, "matches/extra/unindexed.bin"),
                              (True, "matches/../../foreign"), (True, "exports/package.zip")):
        response = client.post(cleaner, json={"confirm": confirm, "relative_paths": [relative]})
        assert response.status_code == 422, response.text
    populated_graph["clips"][1].relative_path = "clips/extra/unindexed.mp4"
    db_session.commit()
    response = client.post(cleaner, json={"confirm": True, "relative_paths": [
        item["relative_path"] for item in preview["items"]
    ] + [paths["thumbnail"].relative_to(settings.files_dir).as_posix()]})
    assert response.json() == {"deleted_count": 1, "freed_bytes": 3}
    assert not orphan.exists() and spare.exists() and export.exists()
    assert all(path.exists() for path in paths.values())


def test_full_backup_validates_snapshot_and_refuses_overwrite(client, db_session, settings,
                                                            populated_graph, tmp_path):
    paths = _artifact_graph(db_session, settings, populated_graph)
    _write(settings.files_dir, "exports/extra.zip", b"abc")
    endpoint = SYSTEM + "/backup-full"
    destination = tmp_path / "backup"
    destination.mkdir()
    response = client.post(endpoint, json={"target_dir": str(destination), "include_files": True})
    assert response.status_code == 200, response.text
    summary = response.json()
    database = destination / "app.sqlite3"
    manifest = json.loads((destination / "backup_manifest.json").read_text(encoding="utf-8"))
    assert summary["files_copied"] == 5
    assert summary["db_sha256"] == manifest["db_sha256"] == hashlib.sha256(database.read_bytes()).hexdigest()
    assert summary["total_bytes"] == database.stat().st_size + manifest["files_bytes"]
    with closing(sqlite3.connect(database)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    for path in paths.values():
        copied = destination / "files" / path.relative_to(settings.files_dir)
        assert copied.read_bytes() == path.read_bytes()
    assert client.post(endpoint, json={"target_dir": str(destination)}).status_code == 400
    paths["waveform"].unlink()
    broken = tmp_path / "broken"
    assert client.post(endpoint, json={"target_dir": str(broken)}).status_code == 400
    assert not broken.exists()
    db_only = tmp_path / "db-only"
    result = client.post(endpoint, json={"target_dir": str(db_only), "include_files": False})
    assert result.status_code == 200 and result.json()["files_copied"] == 0
    assert not (db_only / "files").exists()


def test_model_upload_validates_runtime_and_sha_before_publish(client, tmp_path, monkeypatch):
    model_dir = tmp_path / "models"
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(model_dir))
    endpoint = SYSTEM + "/models"
    items = client.get(endpoint).json()["items"]
    assert {item["slot"] for item in items} == {"frame_mn10.onnx", "ced_tiny.onnx",
                                                "possession_det.onnx", "wasb_ball.onnx"}
    assert all(not item["installed"] for item in items)
    path = tmp_path / "tiny.onnx"
    tiny_detection_onnx(path)
    data = path.read_bytes()
    sha = hashlib.sha256(data).hexdigest()

    def upload(content, meta=None, slot="possession_det.onnx"):
        files = {"model_file": ("tiny.onnx", content)}
        if meta is not None:
            files["meta_file"] = ("tiny.meta.json", json.dumps(meta).encode())
        return client.post(endpoint + "/upload", data={"slot": slot}, files=files)

    assert upload(b"not ONNX").status_code == 422 and not model_dir.exists()
    assert upload(data, slot="../tiny.onnx").status_code == 422
    accepted = upload(data, {"sha256": sha.upper()})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json() == {"slot": "possession_det.onnx", "installed": True,
                               "size_bytes": len(data), "has_meta": True, "sha256": sha}
    assert accepted.json() in client.get(endpoint).json()["items"]
    model = model_dir / "possession_det.onnx"
    meta = model.with_suffix(".meta.json")
    before = meta.read_bytes()
    assert upload(data, {"sha256": "0" * 64}).status_code == 422
    assert upload(b"bad model").status_code == 422
    assert model.read_bytes() == data and meta.read_bytes() == before
    assert upload(data).json()["has_meta"] is False and not meta.exists()


def test_legacy_preview_and_idempotent_import(client, tmp_path, settings):
    legacy = tmp_path / "legacy"
    legacy.mkdir()
    source = legacy / "library.sqlite3"
    mid, good, broken = "a" * 32, "b" * 32, "c" * 32
    timestamp = "2026-11-20T12:00:00+00:00"
    data = b"archived media"
    relative = f"media/{mid}/original.mp4"
    tampered = f"media/{mid}/tampered.mp4"
    _write(legacy, relative, data)
    _write(legacy, tampered, data)
    with closing(sqlite3.connect(source)) as db:
        db.executescript(LEGACY_DDL)
        db.execute("INSERT INTO matches (match_id,match_date,event,home,away,group_name,cc,u1,created_at,updated_at)"
                   " VALUES (?,?,?,?,?,?,?,?,?,?)",
                   (mid, "2026-11-20", "测试旧联赛", "甲", "乙", "A", "张裁判", "李裁判", timestamp, timestamp))
        for media_id, name, sha in ((good, relative, hashlib.sha256(data).hexdigest()),
                                     (broken, tampered, "0" * 64)):
            db.execute("INSERT INTO media_items (media_id,match_id,media_type,original_name,display_name,"
                       "relative_path,file_size,sha256,imported_at) VALUES (?,?,?,?,?,?,?,?,?)",
                       (media_id, mid, "video", name.rsplit("/", 1)[-1], "录像", name, len(data), sha, timestamp))
        db.commit()
    snapshot = {path.relative_to(legacy): path.read_bytes() for path in legacy.rglob("*") if path.is_file()}
    endpoint = SYSTEM + "/legacy-import"
    assert client.post(endpoint, json={"legacy_dir": str(legacy), "dry_run": "false"}).status_code == 422
    response = client.post(endpoint, json={"legacy_dir": str(legacy), "dry_run": True})
    assert response.status_code == 200, response.text
    preview = response.json()
    assert preview["matches"]["pending"] == 1 and preview["referees"]["pending"] == 2
    assert preview["media_files"]["pending"] == preview["media_files"]["failed"] == 1
    assert [row["media_id"] for row in preview["preview"]["media_files"]] == [good]
    assert client.get("/api/matches").json()["total"] == 0
    assert not list(settings.files_dir.rglob("*.mp4"))
    first = client.post(endpoint, json={"legacy_dir": str(legacy), "dry_run": False})
    assert first.status_code == 200, first.text
    assert first.json()["media_files"]["imported"] == 1
    assert (settings.files_dir / preview["preview"]["media_files"][0]["relative_path"]).read_bytes() == data
    assert len(client.get(f"/api/matches/{mid}/media").json()["items"]) == 1
    repeat = client.post(endpoint, json={"legacy_dir": str(legacy), "dry_run": False}).json()
    assert repeat["matches"]["skipped"] == 1 and repeat["referees"]["skipped"] == 2
    assert repeat["media_files"]["skipped"] == repeat["media_files"]["failed"] == 1
    assert repeat["media_files"]["imported"] == 0
    assert {path.relative_to(legacy): path.read_bytes() for path in legacy.rglob("*") if path.is_file()} == snapshot



def test_separate_files_root_reads_and_backs_up_existing_media(tmp_path, monkeypatch, match_payload):
    from fastapi.testclient import TestClient

    from app.config import Settings
    from app.db.models import MediaFile
    from app.main import create_app

    files = tmp_path / "比赛数据"
    monkeypatch.setenv("FILES_DIR", str(files))
    settings = Settings()
    assert settings.files_dir == files
    assert settings.files_dir != settings.data_dir / "files"
    app = create_app(settings)
    with TestClient(app) as client:
        match = client.post("/api/matches", json=match_payload).json()
        relative = f"matches/{match['id']}/existing.txt"
        _write(settings.data_dir / "files", relative, b"existing")
        with app.state.session_factory.begin() as db:
            row = MediaFile(match_id=match["id"], relative_path=relative, media_type="doc",
                            original_name="existing.txt", display_name="existing.txt",
                            file_size=8, sha256="a" * 64)
            db.add(row)
            db.flush()
            media_id = row.id
        assert client.get(f"/api/media/{media_id}/download").content == b"existing"
        assert client.get("/api/system/orphans").json()["items"] == []
        backup = tmp_path / "backup"
        result = client.post("/api/system/backup-full", json={"target_dir": str(backup)})
        assert result.status_code == 200, result.text
        assert (backup / "files" / relative).read_bytes() == b"existing"
