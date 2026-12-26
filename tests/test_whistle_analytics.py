import io
import json
import wave
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError

from app.db.session import create_db_engine
from app.media.ffmpeg_utils import find_executable, run_media_command
from app.services import analysis_service, review_service
from app.services.analysis_service import classify_whistle_type


def test_upgrade_backfill_and_downgrade(tmp_path):
    backend = Path(__file__).resolve().parents[1] / "backend"
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))
    engine = create_db_engine(tmp_path / "analytics.sqlite3")
    try:
        with engine.begin() as db:
            config.attributes["connection"] = db
            command.upgrade(config, "0006")
            db.exec_driver_sql("INSERT INTO matches (id, match_date, home_team, away_team, created_at, updated_at)"
                               " VALUES ('m','2026-11-20','A','B',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)")
            db.exec_driver_sql("INSERT INTO media_files (id, match_id, media_type, original_name, display_name,"
                               " relative_path, file_size, sha256, imported_at)"
                               " VALUES ('v','m','video','v','v','v.mp4',1,'hash',CURRENT_TIMESTAMP)")
            for key, evidence in [('a', '{"whistle_duration_sec":0.60}'), ('b', '{"merged_whistles":[1,2]}'),
                                  ('c', 'bad json'), ('d', '[]'), ('e', '{"whistle_duration_sec":1e400}')]:
                db.execute(text("INSERT INTO whistle_events (id, media_id, source, whistle_time_sec,"
                                " suggested_start_sec, start_source, suggested_end_sec, created_at, evidence_json)"
                                " VALUES (:key,'v','manual',3,0,'manual',6,CURRENT_TIMESTAMP,:evidence)"),
                           {"key": key, "evidence": evidence})
            db.exec_driver_sql("INSERT INTO clips (id, match_id, media_id, whistle_event_id, start_sec, end_sec,"
                               " created_at) VALUES ('c','m','v','a',0,6,CURRENT_TIMESTAMP)")
            command.upgrade(config, "head")
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0007"
            assert db.scalar(text("SELECT period_markers_json FROM media_files")) == "[]"
            assert db.execute(text("SELECT whistle_type, whistle_duration_sec FROM whistle_events ORDER BY id")).all() == [
                ("long", 0.6), ("double", None), ("short", None), ("short", None), ("short", None),
            ]
            with pytest.raises(IntegrityError):
                db.exec_driver_sql("UPDATE whistle_events SET whistle_type='invalid'")
            command.downgrade(config, "0006")
            assert "period_markers_json" not in {c["name"] for c in inspect(db).get_columns("media_files")}
            assert not {"whistle_type", "whistle_duration_sec"} & {
                c["name"] for c in inspect(db).get_columns("whistle_events")
            }
            assert db.scalar(text("SELECT whistle_event_id FROM clips")) == "a"
            assert not db.exec_driver_sql("PRAGMA foreign_key_check").all()
    finally:
        engine.dispose()


def test_classifier():
    assert classify_whistle_type(.599, {}) == ("short", .599)
    assert classify_whistle_type(.60, {}) == ("long", .60)
    assert classify_whistle_type(None, {"whistle_duration_sec": .8}) == ("long", .8)
    for evidence in ({"merged_whistles": [1, 2]}, {"is_double_peak": True}, {"peak_count": 2}):
        assert classify_whistle_type(.9, evidence) == ("double", .9)
    for invalid in (None, -1, float("inf"), float("nan"), "bad", True):
        assert classify_whistle_type(None, {"whistle_duration_sec": invalid}) == ("short", None)


@pytest.fixture
def video(client, match_payload, tmp_path, monkeypatch):
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path / "models"))
    path = tmp_path / "game.mp4"
    run_media_command([
        find_executable("ffmpeg"), "-v", "error", "-nostdin", "-f", "lavfi", "-i",
        "color=c=blue:s=96x64:r=10:d=20", "-f", "lavfi", "-i", "anullsrc=d=20",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
    ])
    match = client.post("/api/matches", json=match_payload).json()
    response = client.post(f"/api/matches/{match['id']}/media/upload",
                           files={"file": ("game.mp4", path.read_bytes(), "video/mp4")})
    assert response.status_code == 201, response.text
    return match["id"], response.json()["media"]["id"]


def test_auto_and_targeted_classification(client, video, monkeypatch):
    base = f"/api/media/{video[1]}"
    candidates = [SimpleNamespace(whistle_time_sec=t, duration_sec=d, confidence=.9,
                                  peak_freq_hz=3200, evidence={})
                  for t, d in [(2, .2), (3, .3), (12, .6)]]
    detector = SimpleNamespace(info=SimpleNamespace(name="baseline_narrowband", version="1", default_params={}),
                               detect=lambda *args, **kwargs: candidates)
    monkeypatch.setattr(analysis_service, "resolve_detector", lambda *args: detector)
    run = client.post(base + "/analysis-runs", json={"run_type": "whistle", "possession_detector": None})
    assert run.status_code == 202, run.text
    run_id = run.json()["id"]
    stream = client.get(f"/api/analysis-runs/{run_id}/events-stream")
    assert '"completed"' in stream.text, stream.text
    events = client.get(base + "/whistle-events", params={"run_id": run_id}).json()["items"]
    targeted = client.post(base + "/targeted-whistle-search", json={
        "windows": [{"center_sec": 8, "radius_sec": 8}],
    })
    assert targeted.status_code == 201, targeted.text
    for rows in (events, targeted.json()["items"]):
        assert [(row["whistle_type"], row["whistle_duration_sec"]) for row in rows] == [
            ("double", .2), ("long", .6),
        ]


def test_periods_and_corrections(client, populated_graph):
    graph = populated_graph
    uri = f"/api/media/{graph['media'].id}"
    analytics = f"/api/matches/{graph['match'].id}/whistle-analytics"
    markers = [{"label": "Q2", "start_sec": 20}, {"label": "Q1", "start_sec": 10}]
    saved = client.patch(uri, json={"period_markers": markers})
    assert saved.status_code == 200, saved.text
    assert saved.json()["period_markers"] == markers[::-1]
    for invalid in (None, markers * 2, [{"label": "Q1", "start_sec": 201}],
                    [{"label": "Q1", "start_sec": -1}], [{"label": "Q0", "start_sec": 0}]):
        assert client.patch(uri, json={"period_markers": invalid}).status_code == 422
    event = graph["events"][0]
    patch = f"/api/whistle-events/{event.id}"
    corrected = client.patch(patch, json={"whistle_type": "long", "whistle_duration_sec": 0.81})
    assert corrected.json()["whistle_duration_sec"] == .81
    assert client.patch(patch, json={"whistle_type": "bad"}).status_code == 422
    assert client.patch(patch, json={"whistle_duration_sec": -1}).status_code == 422
    new = client.post(uri + "/whistle-events", json={"whistle_time_sec": 1, "whistle_type": "double"})
    assert new.status_code == 201, new.text
    data = client.get(analytics).json()
    assert data["total_whistles"] == 3
    assert [r["period"] for r in data["by_period"]] == ["Q1", "Q2", "未分节"]
    assert data["by_period"][1]["long"] == 1
    assert data["by_period"][1]["total"] == 2
    assert data["by_whistle_type"]["double_ratio"] == .3333
    assert data["by_call_result"]["unset"] == 3
    assert data["by_referee_position"][0]["count"] == 3
    assert client.patch(uri, json={"period_markers": [], "period_label": " q3 "}).is_success
    assert client.patch(patch, json={"status": "dismissed"}).is_success
    stats = client.get(analytics).json()
    assert stats["total_whistles"] == 2
    assert stats["by_period"] == [
        {"period": "Q3", "total": 2, "short": 1, "long": 0, "double": 1, "no_call": 0},
    ]


def test_no_call_and_reports(client, video):
    match, media = video
    uri = f"/api/media/{media}/no-call"
    analytics = f"/api/matches/{match}/whistle-analytics"
    assert client.get(analytics).json()["by_period"] == []
    for payload in ({"time_sec": -1}, {"time_sec": 21}, {"time_sec": 0, "post_roll_sec": 0},
                    {"time_sec": 1, "extra": True}):
        assert client.post(uri, json=payload).status_code == 422
    response = client.post(uri, json={"time_sec": 2.8, "title": "  "})
    assert response.status_code == 201, response.text
    body = response.json()
    event, clip, review = body["event"], body["clip"], body["review"]
    assert event["whistle_type"] == "no_call" and event["status"] == "clipped"
    assert event["clip_id"] == clip["id"] == review["clip_id"]
    assert clip["start_sec"] == 0 and clip["end_sec"] == 6.8
    assert clip["title"] == review["summary"] == "漏哨 00:02"
    assert review["call_result"] == "missed" and review["review_status"] == "unreviewed"
    assert client.get(f"/api/clips/{clip['id']}/review").json()["call_result"] == "missed"
    assert client.get(f"/api/clips/{clip['id']}/stream").content
    data = client.get(analytics).json()
    assert data["total_whistles"] == 0 and data["no_call_count"] == 1
    assert data["by_period"][0]["total"] == 0 and data["by_call_result"]["missed"] == 1
    assert data["no_call_items"][0]["clip_id"] == clip["id"]
    assert client.get("/api/stats/overview").json()["no_call_clip_count"] == 1
    assert client.get("/api/stats/overview?date_from=2099-01-01").json()["no_call_clip_count"] == 0
    filters = {"whistle_type": "no_call"}
    found = client.get("/api/search/clips", params=filters).json()
    assert found["items"][0]["whistle_event_brief"]["whistle_type"] == "no_call"
    assert client.get("/api/search/clips?whistle_type=long").json()["total"] == 0
    for kind, size in (("no_call", 1), ("long", 0)):
        package = client.get("/api/export/package", params={"whistle_type": kind})
        with ZipFile(io.BytesIO(package.content)) as archive:
            assert len(json.loads(archive.read("reviews.json"))) == size
    assert "漏哨 00:02" in client.get("/api/export/report", params=filters).text
    assert "漏哨 00:02" not in client.get("/api/export/report?whistle_type=long").text
    report = client.get(f"/api/matches/{match}/report").text
    assert "本场鸣哨与分节统计" in report and "漏哨（No-call）清单" in report and "漏哨 00:02" in report


def test_training_excludes_no_calls(client, video):
    _, media = video
    for time, kind, dismissed in [(1, "short", False), (4, "no_call", False), (8, "no_call", True)]:
        result = client.post(f"/api/media/{media}/whistle-events",
                             json={"whistle_time_sec": time, "whistle_type": kind})
        assert result.status_code == 201, result.text
        if dismissed:
            assert client.patch(f"/api/whistle-events/{result.json()['id']}", json={"status": "dismissed"}).is_success
    preview = client.get("/api/system/whistle-dataset/preview").json()
    assert preview["total_positive_whistles"] == 1 and preview["total_hard_negatives"] == 0
    exported = client.get("/api/system/whistle-dataset/export")
    with ZipFile(io.BytesIO(exported.content)) as archive:
        labels = [archive.read(name) for name in archive.namelist() if name.endswith(".csv") and name != "manifest.csv"]
        assert len(labels) == 1 and labels[0].splitlines()[1:] == [b"1.000,manual,pending"]


def test_no_call_review_failure_rolls_back(client, video, monkeypatch, settings):
    match, media = video

    def fail(*args):
        raise RuntimeError("review failure")

    monkeypatch.setattr(review_service, "save_review", fail)
    before = {p for p in settings.files_dir.rglob("*") if p.is_file()}
    with pytest.raises(RuntimeError, match="review failure"):
        client.post(f"/api/media/{media}/no-call", json={"time_sec": 5})
    assert client.get(f"/api/media/{media}/whistle-events").json()["items"] == []
    assert client.get(f"/api/matches/{match}/clips").json()["items"] == []
    assert {p for p in settings.files_dir.rglob("*") if p.is_file()} == before

def test_audio_no_call_at_end(client, match_payload, tmp_path):
    path = tmp_path / "silent.wav"
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, 16000, 0, "NONE", ""))
        stream.writeframes(bytes(16000 * 2 * 16))
    match = client.post("/api/matches", json=match_payload).json()
    uploaded = client.post(f"/api/matches/{match['id']}/media/upload",
                           files={"file": (path.name, path.read_bytes(), "audio/wav")})
    assert uploaded.status_code == 201, uploaded.text
    media = uploaded.json()["media"]
    response = client.post(f"/api/media/{media['id']}/no-call", json={"time_sec": 16, "title": "最后回合"})
    assert response.status_code == 201, response.text
    clip = response.json()["clip"]
    assert (clip["start_sec"], clip["end_sec"], clip["title"]) == (6, 16, "最后回合")
    assert client.get(clip["stream_url"]).content
    assert client.get(clip["thumbnail_url"]).is_success
    assert client.get(media["download_url"]).content == path.read_bytes()
