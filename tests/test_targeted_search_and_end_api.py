import json
from pathlib import Path
from types import SimpleNamespace

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.models import AnalysisRun
from app.db.session import create_db_engine
from app.detectors import DetectorInfo, NarrowbandWhistleDetector, PossessionSuggestion, ReportingEndSuggestion
from app.media.ffmpeg_utils import find_executable, run_media_command
from app.services import analysis_service


@pytest.fixture
def uploaded(client, match_payload, tmp_path, monkeypatch):
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path / "no-models"))
    path = tmp_path / "match.mp4"
    audio = (r"aevalsrc=0.06*sin(2*PI*400*t)+0.55*between(t\,3\,3.4)*sin(2*PI*3200*t)"
             r"+0.55*between(t\,13\,13.4)*sin(2*PI*3200*t):s=16000:d=16")
    run_media_command([
        find_executable("ffmpeg"), "-v", "error", "-nostdin", "-f", "lavfi", "-i",
        "color=c=blue:s=96x64:r=10:d=16", "-f", "lavfi", "-i", audio,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
    ])
    match = client.post("/api/matches", json=match_payload)
    assert match.status_code == 201
    response = client.post(f"/api/matches/{match.json()['id']}/media/upload",
                           files={"file": ("match.mp4", path.read_bytes(), "video/mp4")})
    assert response.status_code == 201, response.text
    assert response.json().get("auto_run_id") is None
    media = response.json()["media"]
    assert client.get(f"/api/media/{media['id']}/analysis-runs").json() == {"items": []}
    return media


def target(client, media, windows):
    return client.post(f"/api/media/{media['id']}/targeted-whistle-search", json={"windows": windows})


def terminal(client, run):
    response = client.get(f"/api/analysis-runs/{run['id']}/events-stream")
    assert response.status_code == 200
    events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[-1]["status"] == "completed", events
    assert [event["progress"] for event in events] == sorted(event["progress"] for event in events)
    return events[-1]


def test_upgrade_existing_database_preserves_clip_links_and_validates_end_source(tmp_path):
    path = tmp_path / "upgrade.sqlite3"
    engine = create_db_engine(path)
    backend = Path(__file__).resolve().parents[1] / "backend"
    config = Config(str(backend / "alembic.ini"))
    config.set_main_option("script_location", str(backend / "alembic"))

    def migrate(action, version):
        with engine.begin() as connection:
            config.attributes["connection"] = connection
            action(config, version)

    try:
        migrate(command.upgrade, "0001")
        with engine.begin() as db:
            db.exec_driver_sql("INSERT INTO matches (id, match_date, home_team, away_team, created_at, updated_at)"
                               " VALUES ('m','2026-12-14','A','B',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)")
            db.exec_driver_sql("INSERT INTO media_files (id, match_id, media_type, original_name, display_name,"
                               " relative_path, file_size, sha256, imported_at)"
                               " VALUES ('v','m','video','v','v','v.mp4',1,'hash',CURRENT_TIMESTAMP)")
            db.exec_driver_sql("INSERT INTO whistle_events (id, media_id, source, whistle_time_sec,"
                               " suggested_start_sec, start_source, suggested_end_sec, created_at)"
                               " VALUES ('e','v','manual',3,0,'manual',6,CURRENT_TIMESTAMP)")
            db.exec_driver_sql("INSERT INTO clips (id, match_id, media_id, whistle_event_id, start_sec, end_sec,"
                               " created_at) VALUES ('c','m','v','e',0,6,CURRENT_TIMESTAMP)")
        migrate(command.upgrade, "head")
        with engine.connect() as db:
            assert db.scalar(text("SELECT version_num FROM alembic_version")) == "0006"
            assert db.execute(text("SELECT storage_folder FROM matches")).one() == (None,)
            assert db.scalar(text("SELECT end_source FROM whistle_events")) == "fallback"
            assert db.scalar(text("SELECT whistle_event_id FROM clips")) == "e"
            assert db.exec_driver_sql("PRAGMA foreign_key_check").all() == []
            for invalid in ("unknown", None):
                with pytest.raises(IntegrityError):
                    db.execute(text("UPDATE whistle_events SET end_source = :value"), {"value": invalid})
                db.rollback()
            for valid in ("ai_reporting", "vlm_reporting", "fallback", "manual"):
                db.execute(text("UPDATE whistle_events SET end_source = :value"), {"value": valid})
            db.commit()
        migrate(command.downgrade, "0001")
        with engine.connect() as db:
            assert db.scalar(text("SELECT whistle_event_id FROM clips")) == "e"
            assert "end_source" not in db.exec_driver_sql("SELECT * FROM whistle_events").keys()
    finally:
        engine.dispose()


def test_on_demand_defaults_and_vlm_credential_readiness(client, settings, monkeypatch, tmp_path):
    endpoint = "/api/system/pipeline-defaults"
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path))
    for key in ("VLM_API_KEY", "VLM_BASE_URL", "VLM_MODEL"):
        monkeypatch.delenv(key, raising=False)
    data = client.get(endpoint).json()
    resolved = data.pop("resolved")
    assert (data["auto_process_on_upload"], data["auto_clip_on_upload"]) == (False, False)
    assert (data["pre_roll_sec"], data["post_roll_sec"], data["targeted_window_radius_sec"]) == (12, 8, 90)
    assert data["reporting_end_detector"] == "auto" and resolved["reporting_end_detector"] == "video_reporting_end"
    assert resolved["weights"] == dict.fromkeys((
        "frame_mn10.onnx", "ced_tiny.onnx", "possession_det.onnx", "wasb_ball.onnx", "referee_pose.onnx",
    ), False)
    (tmp_path / "referee_pose.onnx").touch()
    (tmp_path / "wasb_ball.onnx").touch()
    secret = "ephemeral-vlm-secret"
    monkeypatch.setenv("VLM_API_KEY", secret)
    monkeypatch.setenv("VLM_MODEL", "test-model")
    assert client.get(endpoint).json()["resolved"]["vlm_configured"] is False
    data["vlm_base_url"] = "https://example.invalid/v1"
    saved = client.put(endpoint, json=data)
    assert saved.status_code == 200
    assert saved.json()["resolved"]["vlm_configured"]
    assert saved.json()["resolved"]["reporting_end_detector"] == "onnx_reporting_end"
    assert saved.json()["resolved"]["weights"]["wasb_ball.onnx"]
    assert secret not in saved.text
    persisted = settings.data_dir / "pipeline_defaults.json"
    before = persisted.read_text(encoding="utf-8")
    for invalid in ({"vlm_model": secret}, {"vlm_base_url": f"https://{secret}@host/v1"}, {"api_key": secret}):
        response = client.put(endpoint, json={**data, **invalid})
        assert response.status_code == 422 and secret not in response.text
    assert persisted.read_text(encoding="utf-8") == before and secret not in before
    assert "fallback_end_window" in {item["name"] for item in client.get("/api/detectors").json()["reporting_end"]}


def test_local_search_reuses_window_decoder_and_refines_only_selected_whistle(client, uploaded, monkeypatch):
    media_id = uploaded["id"]
    original_detect = NarrowbandWhistleDetector.detect
    decoded = []

    def spy(self, ctx, params=None, on_progress=None):
        decoded.append(params["search_windows"])
        return original_detect(self, ctx, params, on_progress)

    monkeypatch.setattr(NarrowbandWhistleDetector, "detect", spy)
    selected = target(client, uploaded, [{"center_sec": 13, "radius_sec": 2, "label": "走步"}])
    assert selected.status_code == 201, selected.text
    data = selected.json()
    assert data["searched_windows"] == [[11, 15]] and decoded == [[(11, 15)]]
    assert data["run"]["status"] == "completed" and data["run"]["run_type"] == "whistle"
    event, = data["items"]
    assert event["whistle_time_sec"] == pytest.approx(13, abs=.25)
    assert event["evidence"]["memory_label"] == "走步"
    assert event["start_source"] == event["end_source"] == "fallback"
    full = target(client, uploaded, [{"center_sec": 3, "radius_sec": 2, "label": "前场"}])
    other, = full.json()["items"]
    assert other["whistle_time_sec"] == pytest.approx(3, abs=.25)

    calls = []
    original_lookup = analysis_service.resolve_detector

    def get_detector(name, kind, weights):
        if kind == "whistle":
            return original_lookup(name, kind, weights)
        detector_name = "video_motion_start" if kind == "possession" else "video_reporting_end"

        def detect(ctx, time, params):
            calls.append((kind, time, params))
            if kind == "possession":
                return PossessionSuggestion(11, "ai_possession", .9, {"boundary_reason": "同队控球"})
            return ReportingEndSuggestion(15, "ai_reporting", .8, {"selected_rule": "离开记录台"})

        return SimpleNamespace(info=DetectorInfo(detector_name, "test", kind, ""), detect=detect)

    monkeypatch.setattr(analysis_service, "resolve_detector", get_detector)
    endpoint = f"/api/media/{media_id}/refine-boundaries"
    for body in ({"event_ids": [event["id"], "missing"]}, {"event_ids": []},
                 {"event_ids": [event["id"]], "table_zone": [0.7, 0, 0.2, 1]}):
        assert client.post(endpoint, json=body).status_code == 422
    payload = {"event_ids": [event["id"], event["id"]], "table_zone": [0.1, .75, .9, 1.], "auto_clip": True}
    response = client.post(endpoint, json=payload)
    assert response.status_code == 202, response.text
    last = terminal(client, response.json())
    assert (last["events_count"], last["clips_count"], last["total_events"]) == (1, 1, 1)
    assert calls == [("possession", event["whistle_time_sec"], {}),
                     ("reporting_end", event["whistle_time_sec"], {"post_roll_sec": 8, "table_zone": payload["table_zone"]})]
    all_events = {row["id"]: row for row in client.get(f"/api/media/{media_id}/whistle-events").json()["items"]}
    edited = all_events[event["id"]]
    assert all_events[other["id"]] == other and edited["run_id"] == event["run_id"]
    assert (edited["suggested_start_sec"], edited["suggested_end_sec"], edited["status"]) == (11, 15, "clipped")
    assert (edited["start_source"], edited["end_source"]) == ("ai_possession", "ai_reporting")
    assert edited["evidence"]["memory_label"] == "走步"
    assert edited["evidence"]["reporting_end_reason"] == "离开记录台"
    clips = client.get(f"/api/matches/{uploaded['match_id']}/clips").json()["items"]
    clip, = clips
    assert clip["whistle_event_id"] == event["id"] and clip["status"] == "ready"
    assert client.get(clip["stream_url"], headers={"Range": "bytes=0-63"}).status_code == 206
    assert client.get(clip["thumbnail_url"]).content.startswith(b"\xff\xd8")
    patched = client.patch(f"/api/whistle-events/{event['id']}", json={"suggested_end_sec": 15.5}).json()
    assert patched["end_source"] == "manual" and patched["start_source"] == "ai_possession"


def test_targeted_window_merges_clips_and_filters_legacy_detector(client, uploaded, monkeypatch):
    class LegacyDetector:
        info = DetectorInfo("legacy", "1", "whistle", "Full scan")

        def detect(self, ctx, params=None):
            assert params is None
            return [SimpleNamespace(whistle_time_sec=time, confidence=.9, duration_sec=.2,
                                    peak_freq_hz=None, evidence={}) for time in (3., 13.)]

    monkeypatch.setattr(analysis_service, "resolve_detector", lambda *args: LegacyDetector())
    response = target(client, uploaded, [
        {"center_sec": 13, "radius_sec": 2, "label": "最近"},
        {"center_sec": 15, "radius_sec": 3, "label": "较远"},
        {"center_sec": 35, "radius_sec": 1},
    ])
    assert response.status_code == 201, response.text
    assert response.json()["searched_windows"] == [[11, 16]]
    assert [row["evidence"]["memory_label"] for row in response.json()["items"]] == ["最近"]
    for windows in ([], [{"center_sec": 30, "radius_sec": 1}],
                    [{"center_sec": 1, "radius_sec": 1}] * 21, [{"center_sec": 5, "radius_sec": 0}]):
        assert target(client, uploaded, windows).status_code == 422


def test_refinement_joint_vlm_and_invalid_boundaries_fall_back(client, uploaded, app, monkeypatch):
    event = target(client, uploaded, [{"center_sec": 13, "radius_sec": 2}]).json()["items"][0]
    endpoint = f"/api/media/{uploaded['id']}/refine-boundaries"
    monkeypatch.delenv("VLM_API_KEY", raising=False)
    payload = {"event_ids": [event["id"]], "use_vlm": True, "table_zone": [.1, .7, .9, 1],
               "pre_roll_sec": 4, "post_roll_sec": 2}
    assert client.post(endpoint, json=payload).status_code == 422
    monkeypatch.setenv("VLM_API_KEY", "private-vision-key")
    monkeypatch.setenv("VLM_BASE_URL", "https://example.invalid/v1")
    monkeypatch.setenv("VLM_MODEL", "fake-vision")
    calls = []

    def combined(ctx, time, params):
        calls.append(params)
        return (PossessionSuggestion(time + 1, "ai_possession", .6, {"possession_reason": "越界"}),
                ReportingEndSuggestion(15, "vlm_reporting", .8, {"reporting_end_reason": "报号结束"}))

    monkeypatch.setattr(analysis_service.detector_plugins, "detect_boundaries_with_vlm", combined)
    response = client.post(endpoint, json=payload)
    assert response.status_code == 202, response.text
    last = terminal(client, response.json())
    assert last["clips_count"] == 0
    assert calls == [{"post_roll_sec": 2, "table_zone": payload["table_zone"],
                      "base_url": "https://example.invalid/v1", "model": "fake-vision"}]
    with app.state.session_factory() as db:
        run = db.get(AnalysisRun, response.json()["id"])
        assert "private-vision-key" not in run.params_json
    edited, = client.get(f"/api/media/{uploaded['id']}/whistle-events").json()["items"]
    assert edited["start_source"] == "fallback" and edited["end_source"] == "vlm_reporting"
    assert edited["suggested_start_sec"] == pytest.approx(event["whistle_time_sec"] - 4)
    assert edited["evidence"]["reporting_end_reason"] == "报号结束"
