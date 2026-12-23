from array import array
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from datetime import datetime
import hashlib
from urllib.parse import unquote
import json
import math
from queue import Empty, Queue
from threading import Event, Timer
import time
import wave

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import AnalysisRun, Clip, MediaFile, WhistleEvent
from app.detectors import PipelineEvent
from app.media import MediaError, probe_media
from app.media.ffmpeg_utils import find_executable, run_media_command
from app.services import analysis_service, clip_service
from app.workers import BackgroundTaskRunner


RUN_FIELDS = {"id", "media_id", "run_type", "detector_name", "detector_version", "status",
              "progress", "error_message", "created_at", "started_at", "finished_at"}
EVENT_FIELDS = {"id", "run_id", "media_id", "source", "whistle_time_sec", "confidence",
                "suggested_start_sec", "start_source", "suggested_end_sec", "end_source", "end_offset_sec",
                "status", "evidence", "clip_id", "created_at"}
CLIP_FIELDS = {"id", "match_id", "media_id", "whistle_event_id", "title", "start_sec",
               "end_sec", "status", "created_at", "stream_url", "thumbnail_url", "filename", "download_url"}


def wait_until(function, timeout=10):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = function()
        if result:
            return result
        time.sleep(0.02)
    pytest.fail("Background work did not finish before the test deadline")


def wait_run(client, run_id):
    def terminal():
        response = client.get(f"/api/analysis-runs/{run_id}")
        assert response.status_code == 200
        data = response.json()
        return data if data["status"] in ("completed", "failed") else None
    return wait_until(terminal)


def sse_events(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]


@pytest.fixture
def uploaded(client, match_payload, tmp_path):
    samples = array("h")
    for index in range(160000):
        t = index / 16000
        value = 0.08 * math.sin(2 * math.pi * 400 * t)
        if 2 <= t < 2.4:
            value += 0.5 * math.sin(2 * math.pi * 3200 * t)
        if 6.5 <= t < 6.9:
            value += 0.5 * math.sin(2 * math.pi * 3800 * t)
        samples.append(round(value * 32767))
    audio = tmp_path / "哨声.wav"
    with wave.open(str(audio), "wb") as stream:
        stream.setnchannels(1)
        stream.setsampwidth(2)
        stream.setframerate(16000)
        stream.writeframes(samples.tobytes())
    video = tmp_path / "原始 比赛.mp4"
    run_media_command([
        find_executable("ffmpeg"), "-v", "error", "-nostdin", "-y", "-f", "lavfi", "-i",
        "color=c=blue:s=64x48:r=10:d=10", "-i", str(audio), "-c:v", "libx264", "-preset",
        "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(video),
    ])
    match = client.post("/api/matches", json=match_payload)
    assert match.status_code == 201
    with video.open("rb") as stream:
        response = client.post(f"/api/matches/{match.json()['id']}/media/upload",
                               files={"file": (video.name, stream, "video/mp4")})
    assert response.status_code == 201
    return response.json()["media"]


def manual_event(client, media, time_sec=6, **fields):
    response = client.post(f"/api/media/{media['id']}/whistle-events",
                           json={"whistle_time_sec": time_sec, **fields})
    assert response.status_code == 201, response.text
    return response.json()


def clip_payload(media, event=None):
    return {"match_id": media["match_id"], "media_id": media["id"],
            "whistle_event_id": event["id"] if event else None, "title": "Q2 掩护犯规",
            "start_sec": 1.0, "end_sec": 4.0}


def test_detectors_contract(client):
    response = client.get("/api/detectors")
    assert response.status_code == 200
    detectors = response.json()
    assert set(detectors) == {"whistle", "possession", "reporting_end"}
    assert "baseline_narrowband" in [item["name"] for item in detectors["whistle"]]
    assert "fallback_window" in [item["name"] for item in detectors["possession"]]
    for item in detectors["whistle"] + detectors["possession"] + detectors["reporting_end"]:
        assert set(item) == {"name", "version", "kind", "description", "default_params"}
    json.dumps(detectors, allow_nan=False)


def test_uploaded_video_analysis_sse_events_and_isolated_rerun(client, uploaded, settings):
    media_id = uploaded["id"]
    folder = client.get(f"/api/matches/{uploaded['match_id']}").json()["storage_folder"]
    source = next((settings.files_dir / folder / "原始素材").glob("*.mp4"))
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    response = client.post(f"/api/media/{media_id}/analysis-runs", json={"run_type": "full"})
    assert response.status_code == 202
    queued = response.json()
    assert set(queued) == RUN_FIELDS
    assert queued["status"] == "queued" and queued["progress"] == 0
    assert queued["detector_name"] == "baseline_narrowband"
    assert queued["detector_version"] == "1.0.0"
    assert queued["started_at"] is None and queued["finished_at"] is None
    live = sse_events(client.get(f"/api/analysis-runs/{queued['id']}/events-stream"))
    assert live[-1]["status"] == "completed" and live[-1]["events_count"] == 2
    assert all(set(item) == {"status", "progress", "message", "events_count"} for item in live)
    assert [item["progress"] for item in live] == sorted(item["progress"] for item in live)
    run = wait_run(client, queued["id"])
    assert run["status"] == "completed" and run["progress"] == 1
    assert run["error_message"] == ""
    for name in ("created_at", "started_at", "finished_at"):
        assert datetime.fromisoformat(run[name]).utcoffset().total_seconds() == 0
    events = client.get(f"/api/media/{media_id}/whistle-events", params={"run_id": run["id"]}).json()["items"]
    assert len(events) == 2
    for event, expected in zip(events, [2, 6.5]):
        assert set(event) == EVENT_FIELDS
        assert abs(event["whistle_time_sec"] - expected) < 0.25
        assert event["start_source"] == "fallback" and event["source"] == "auto"
        assert event["status"] == "pending" and event["clip_id"] is None
        assert event["suggested_start_sec"] == 0
        assert 0 < event["confidence"] <= 1
        assert event["evidence"]["pre_roll_sec"] == 12
    terminal = sse_events(client.get(f"/api/analysis-runs/{run['id']}/events-stream"))
    assert len(terminal) == 1 and terminal[0]["progress"] == 1
    again = client.post(f"/api/media/{media_id}/analysis-runs", json={"run_type": "whistle"}).json()
    assert wait_run(client, again["id"])["status"] == "completed"
    assert len(client.get(f"/api/media/{media_id}/analysis-runs").json()["items"]) == 2
    all_events = client.get(f"/api/media/{media_id}/whistle-events").json()["items"]
    assert len(all_events) == 4 and {event["run_id"] for event in all_events} == {run["id"], again["id"]}
    assert hashlib.sha256(source.read_bytes()).hexdigest() == digest


def test_custom_windows_and_detector_parameters(client, uploaded):
    response = client.post(f"/api/media/{uploaded['id']}/analysis-runs", json={
        "possession_detector": None,
        "params": {"pre_roll_sec": 1, "post_roll_sec": 20,
                   "whistle_params": {"min_duration_sec": 0.2}},
    })
    run = wait_run(client, response.json()["id"])
    assert run["status"] == "completed", run
    events = client.get(f"/api/media/{uploaded['id']}/whistle-events").json()["items"]
    assert len(events) == 2
    for event in events:
        assert event["suggested_start_sec"] == pytest.approx(event["whistle_time_sec"] - 1)
        assert event["suggested_end_sec"] == pytest.approx(uploaded["duration_sec"])
        assert event["end_offset_sec"] == 20
        assert event["evidence"]["fallback_reason"] == "no_possession_detector"


def test_analysis_failure_is_durable_and_terminal_sse_closes(client, uploaded, monkeypatch):
    def fail(*args, on_progress, **kwargs):
        on_progress(0.25, "Starting model")
        raise RuntimeError("model exploded")
    monkeypatch.setattr(analysis_service, "run_detection_pipeline", fail)
    response = client.post(f"/api/media/{uploaded['id']}/analysis-runs", json={})
    run = wait_run(client, response.json()["id"])
    assert run["status"] == "failed" and "model exploded" in run["error_message"]
    assert run["started_at"] and run["finished_at"]
    assert run["progress"] == 0.25
    events = sse_events(client.get(f"/api/analysis-runs/{run['id']}/events-stream"))
    assert len(events) == 1 and events[0]["status"] == "failed"
    assert events[0]["message"] == "model exploded" and events[0]["events_count"] == 0
    assert client.get(f"/api/media/{uploaded['id']}/whistle-events").json() == {"items": []}


def test_live_sse_broadcasts_to_multiple_subscribers(client, uploaded, monkeypatch):
    started, release = Event(), Event()
    def controlled(*args, on_progress, **kwargs):
        on_progress(0.2, "Waiting for model")
        started.set()
        assert release.wait(5)
        return [PipelineEvent(2, 0.9, 0, "fallback", 5, 3, {"test": True})]
    monkeypatch.setattr(analysis_service, "run_detection_pipeline", controlled)
    run = client.post(f"/api/media/{uploaded['id']}/analysis-runs", json={}).json()
    assert started.wait(5)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            requests = [pool.submit(client.get, f"/api/analysis-runs/{run['id']}/events-stream") for _ in range(2)]
            wait_until(lambda: len(client.app.state.task_runner._subscribers.get(run["id"], ())) == 2)
            release.set()
            for request in requests:
                events = sse_events(request.result(timeout=5))
                assert events[0]["status"] == "running"
                assert events[-1]["status"] == "completed"
                assert events[-1]["events_count"] == 1
    finally:
        release.set()
    assert client.app.state.task_runner._subscribers == {}


def test_sse_ignores_queued_snapshot_older_than_database(client, uploaded, db_session, monkeypatch):
    run = AnalysisRun(media_id=uploaded["id"], run_type="full", detector_name="baseline_narrowband",
                      detector_version="1.0.0", status="running", progress=0)
    db_session.add(run)
    db_session.commit()
    inbox = Queue()
    for status, progress in [("queued", 0), ("completed", 1)]:
        inbox.put({"status": status, "progress": progress, "message": status, "events_count": 0})
    monkeypatch.setattr(client.app.state.task_runner, "subscribe", lambda task_id: nullcontext(inbox))
    events = sse_events(client.get(f"/api/analysis-runs/{run.id}/events-stream"))
    assert [event["status"] for event in events] == ["running", "completed"]


@pytest.mark.parametrize("payload", [
    {"whistle_detector": "missing"}, {"possession_detector": "missing"},
    {"whistle_detector": "fallback_window"}, {"params": {"pre_roll_sec": -1}},
    {"params": {"post_roll_sec": "bad"}}, {"params": {"whistle_params": []}},
])
def test_invalid_analysis_submission_has_no_run(client, uploaded, payload, db_session):
    response = client.post(f"/api/media/{uploaded['id']}/analysis-runs", json=payload)
    assert response.status_code == 422
    assert db_session.scalar(select(func.count()).select_from(AnalysisRun)) == 0


def test_manual_event_defaults_patch_and_filters(client, uploaded):
    event = manual_event(client, uploaded, 9)
    assert set(event) == EVENT_FIELDS
    assert event["source"] == event["start_source"] == "manual"
    assert event["run_id"] is None and event["confidence"] is None
    assert event["suggested_start_sec"] == 0 and event["suggested_end_sec"] == 10
    updated = client.patch(f"/api/whistle-events/{event['id']}", json={
        "suggested_start_sec": 2, "suggested_end_sec": 9.5, "end_offset_sec": 0.5, "status": "confirmed",
    })
    assert updated.status_code == 200
    result = updated.json()
    assert (result["suggested_start_sec"], result["start_source"], result["status"]) == (2, "manual", "confirmed")
    assert result["evidence"]["fallback_reason"] == event["evidence"]["fallback_reason"]
    assert client.get(f"/api/media/{uploaded['id']}/whistle-events?status=pending").json() == {"items": []}
    assert client.get(f"/api/media/{uploaded['id']}/whistle-events?status=confirmed").json()["items"] == [result]


def test_patching_ai_start_preserves_original_evidence(client, uploaded, db_session):
    event = manual_event(client, uploaded)
    row = db_session.get(WhistleEvent, event["id"])
    row.start_source = "ai_possession"
    row.suggested_start_sec = 1
    row.evidence_json = '{"model": "test_ai", "score": 0.95}'
    db_session.commit()
    changed = client.patch(f"/api/whistle-events/{row.id}", json={"suggested_start_sec": 2}).json()
    assert changed["start_source"] == "manual"
    assert changed["evidence"]["model"] == "test_ai"
    assert changed["evidence"]["original_start"] == {"suggested_start_sec": 1, "start_source": "ai_possession"}


@pytest.mark.parametrize("payload", [
    {"whistle_time_sec": -1}, {"whistle_time_sec": 11},
    {"whistle_time_sec": 4, "suggested_start_sec": 5, "suggested_end_sec": 2},
    {"whistle_time_sec": 4, "suggested_end_sec": 11},
    {"whistle_time_sec": 4, "suggested_start_sec": None},
])
def test_invalid_manual_windows(client, uploaded, payload):
    assert client.post(f"/api/media/{uploaded['id']}/whistle-events", json=payload).status_code == 422


def test_invalid_patch_does_not_modify_event(client, uploaded):
    event = manual_event(client, uploaded)
    for payload in [{"suggested_start_sec": 11}, {"suggested_end_sec": 0},
                    {"end_offset_sec": -1}, {"status": "bad"}, {"status": None}]:
        assert client.patch(f"/api/whistle-events/{event['id']}", json=payload).status_code == 422
    assert client.get(f"/api/media/{uploaded['id']}/whistle-events").json()["items"] == [event]


def test_single_clip_frozen_fields_range_thumbnail_and_delete(client, uploaded, db_session, settings):
    event = manual_event(client, uploaded)
    response = client.post("/api/clips", json=clip_payload(uploaded, event))
    assert response.status_code == 201, response.text
    clip = response.json()
    assert set(clip) == CLIP_FIELDS and clip["status"] == "ready"
    row = db_session.get(Clip, clip["id"])
    video, thumbnail = settings.files_dir / row.relative_path, settings.files_dir / row.thumbnail_path
    folder = client.get(f"/api/matches/{uploaded['match_id']}").json()["storage_folder"]
    prefix = folder.rsplit("_", 1)[0]
    assert video == settings.files_dir / folder / "片段" / f"{prefix}_片段001.mp4"
    assert thumbnail == settings.files_dir / folder / ".cache" / f"{row.id}.jpg"
    assert clip["filename"] == video.name
    assert clip["download_url"] == f"/api/clips/{row.id}/download"
    download = client.get(clip["download_url"])
    assert download.content == video.read_bytes()
    assert unquote(download.headers["content-disposition"]) == f"attachment; filename*=utf-8''{video.name}"
    assert probe_media(video).duration_sec == pytest.approx(3, abs=0.1)
    assert hashlib.sha256(video.read_bytes()).hexdigest() == row.sha256
    full = client.get(clip["stream_url"])
    assert full.status_code == 200 and full.content == video.read_bytes()
    for header, expected in [("bytes=0-99", full.content[:100]),
                              ("bytes=100-", full.content[100:]), ("bytes=-50", full.content[-50:])]:
        part = client.get(clip["stream_url"], headers={"Range": header})
        assert part.status_code == 206 and part.content == expected
        assert part.headers["accept-ranges"] == "bytes"
        assert part.headers["content-range"].endswith(f"/{len(full.content)}")
    for header in [f"bytes={len(full.content)}-", "bytes=1-0", "bytes=0-1,4-5"]:
        invalid = client.get(clip["stream_url"], headers={"Range": header})
        assert invalid.status_code == 416
        assert invalid.headers["content-range"] == f"bytes */{len(full.content)}"
    image = client.get(clip["thumbnail_url"])
    assert image.status_code == 200 and image.content.startswith(b"\xff\xd8")
    assert image.content == thumbnail.read_bytes()
    assert image.headers["content-type"] == "image/jpeg"
    detail = client.get(f"/api/clips/{row.id}").json()
    assert detail == clip | {"review": None}
    assert client.get(f"/api/matches/{uploaded['match_id']}/clips").json() == {"items": [detail]}
    events = client.get(f"/api/media/{uploaded['id']}/whistle-events").json()["items"]
    assert events[0]["clip_id"] == row.id and events[0]["status"] == "clipped"
    assert client.delete(f"/api/clips/{row.id}").status_code == 204
    assert not video.exists() and not thumbnail.exists()
    assert client.get(f"/api/clips/{row.id}").status_code == 404
    after = client.get(f"/api/media/{uploaded['id']}/whistle-events").json()["items"][0]
    assert after["status"] == "confirmed" and after["clip_id"] is None


def test_pure_manual_clip_and_latest_event_clip(client, uploaded):
    manual = client.post("/api/clips", json=clip_payload(uploaded))
    assert manual.status_code == 201 and manual.json()["whistle_event_id"] is None
    event = manual_event(client, uploaded)
    clips = [client.post("/api/clips", json=clip_payload(uploaded, event)).json() for _ in range(2)]
    route = f"/api/media/{uploaded['id']}/whistle-events"
    assert client.get(route).json()["items"][0]["clip_id"] == clips[-1]["id"]
    assert client.delete(f"/api/clips/{clips[-1]['id']}").status_code == 204
    remaining = client.get(route).json()["items"][0]
    assert remaining["clip_id"] == clips[0]["id"] and remaining["status"] == "clipped"


def test_batch_generation_skip_existing_and_force_repeat(client, uploaded):
    events = [manual_event(client, uploaded, t, suggested_start_sec=t - 1,
                           suggested_end_sec=t + 1) for t in (2, 6)]
    payload = {"media_id": uploaded["id"], "event_ids": [event["id"] for event in events]}
    response = client.post("/api/clips/batch", json=payload)
    assert response.status_code == 202 and response.json()["queued_count"] == 2
    job = response.json()["job_id"]
    runner = client.app.state.task_runner
    wait_until(lambda: (runner.snapshot(job) or {}).get("status") in ("completed", "failed"))
    assert runner.snapshot(job)["status"] == "completed"
    listing = client.get(f"/api/matches/{uploaded['match_id']}/clips").json()["items"]
    assert len(listing) == 2
    assert all(set(clip) == CLIP_FIELDS | {"review"} for clip in listing)
    for clip in listing:
        assert client.get(clip["stream_url"], headers={"Range": "bytes=0-31"}).status_code == 206
        assert client.get(clip["thumbnail_url"]).content.startswith(b"\xff\xd8")
    skipped = client.post("/api/clips/batch", json=payload)
    assert skipped.status_code == 202 and skipped.json()["queued_count"] == 0
    wait_until(lambda: (runner.snapshot(skipped.json()["job_id"]) or {}).get("status") == "completed")
    repeated = client.post("/api/clips/batch", json=payload | {"skip_existing": False}).json()
    assert repeated["queued_count"] == 2
    wait_until(lambda: (runner.snapshot(repeated["job_id"]) or {}).get("status") == "completed")
    assert len(client.get(f"/api/matches/{uploaded['match_id']}/clips").json()["items"]) == 4


def test_batch_duplicates_are_deduplicated(client, uploaded):
    event = manual_event(client, uploaded)
    response = client.post("/api/clips/batch", json={"media_id": uploaded["id"], "event_ids": [event["id"]] * 2})
    assert response.status_code == 202 and response.json()["queued_count"] == 1
    runner = client.app.state.task_runner
    wait_until(lambda: (runner.snapshot(response.json()["job_id"]) or {}).get("status") == "completed")
    assert len(client.get(f"/api/matches/{uploaded['match_id']}/clips").json()["items"]) == 1


@pytest.mark.parametrize("stage", ["cut", "thumbnail", "commit"])
def test_clip_failure_rolls_back_and_cleans_files(client, uploaded, settings, db_session, monkeypatch, stage):
    event = manual_event(client, uploaded)
    before = {path for path in settings.files_dir.rglob("*") if path.is_file()}
    if stage == "commit":
        def fail_commit(self):
            raise IntegrityError("test insert", {}, RuntimeError("commit failed"))
        monkeypatch.setattr(Session, "commit", fail_commit)
        expected = 409
    else:
        def fail(*args, **kwargs):
            raise MediaError("ffmpeg failed")
        monkeypatch.setattr(clip_service, "cut_clip" if stage == "cut" else "extract_thumbnail", fail)
        expected = 422
    response = client.post("/api/clips", json=clip_payload(uploaded, event))
    assert response.status_code == expected
    assert {path for path in settings.files_dir.rglob("*") if path.is_file()} == before
    assert db_session.scalar(select(func.count()).select_from(Clip)) == 0
    db_session.expire_all()
    assert db_session.get(WhistleEvent, event["id"]).status == "pending"


def test_batch_failure_keeps_successful_clips_and_records_error(client, uploaded, monkeypatch):
    events = [manual_event(client, uploaded, time) for time in (2, 6)]
    original = clip_service.cut_clip
    calls = []
    def first_fails(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise MediaError("one clip failed")
        return original(*args, **kwargs)
    monkeypatch.setattr(clip_service, "cut_clip", first_fails)
    response = client.post("/api/clips/batch", json={
        "media_id": uploaded["id"], "event_ids": [event["id"] for event in events],
    })
    runner = client.app.state.task_runner
    job_id = response.json()["job_id"]
    wait_until(lambda: (runner.snapshot(job_id) or {}).get("status") == "failed")
    assert "one clip failed" in runner.snapshot(job_id)["message"]
    assert runner.snapshot(job_id)["events_count"] == 1
    assert len(client.get(f"/api/matches/{uploaded['match_id']}/clips").json()["items"]) == 1


def test_cross_match_media_and_event_ownership_rejected(client, uploaded, match_payload, db_session):
    other = client.post("/api/matches", json=match_payload).json()
    media = db_session.get(MediaFile, uploaded["id"])
    foreign = MediaFile(match_id=other["id"], media_type="video", original_name="other.mp4",
                        display_name="other", relative_path="matches/other.mp4", file_size=1,
                        sha256="f" * 64, duration_sec=10, has_audio=True)
    db_session.add(foreign)
    db_session.commit()
    foreign_event = manual_event(client, {"id": foreign.id})
    assert client.post("/api/clips", json=clip_payload(uploaded) | {"match_id": other["id"]}).status_code == 422
    assert client.post("/api/clips", json=clip_payload(uploaded) | {"whistle_event_id": foreign_event["id"]}).status_code == 422
    assert client.post("/api/clips/batch", json={"media_id": media.id, "event_ids": [foreign_event["id"]]}).status_code == 422
    for start, end in [(3, 2), (-1, 2), (0, 11)]:
        assert client.post("/api/clips", json=clip_payload(uploaded) | {"start_sec": start, "end_sec": end}).status_code == 422


def test_missing_source_files_and_missing_resources(client, uploaded, settings, db_session):
    media = db_session.get(MediaFile, uploaded["id"])
    (settings.files_dir / media.relative_path).unlink()
    assert client.post(f"/api/media/{media.id}/analysis-runs", json={}).status_code == 404
    assert client.post("/api/clips", json=clip_payload(uploaded)).status_code == 404
    assert client.post("/api/clips/batch", json={"media_id": media.id}).status_code == 404
    for path in ["/api/analysis-runs/missing", "/api/analysis-runs/missing/events-stream",
                 "/api/media/missing/analysis-runs", "/api/media/missing/whistle-events",
                 "/api/clips/missing", "/api/clips/missing/stream", "/api/clips/missing/thumbnail",
                 "/api/matches/missing/clips"]:
        assert client.get(path).status_code == 404
    assert client.post("/api/media/missing/analysis-runs", json={}).status_code == 404
    assert client.post("/api/media/missing/whistle-events", json={"whistle_time_sec": 1}).status_code == 404
    assert client.patch("/api/whistle-events/missing", json={"status": "confirmed"}).status_code == 404
    assert client.delete("/api/clips/missing").status_code == 404


def test_missing_clip_files_and_path_escape(client, uploaded, db_session, settings):
    clip = client.post("/api/clips", json=clip_payload(uploaded)).json()
    row = db_session.get(Clip, clip["id"])
    (settings.files_dir / row.relative_path).unlink()
    (settings.files_dir / row.thumbnail_path).unlink()
    assert client.get(clip["stream_url"]).status_code == 404
    assert client.get(clip["thumbnail_url"]).status_code == 404
    row.relative_path = "../private.mp4"
    db_session.commit()
    assert client.get(clip["stream_url"]).status_code == 400


def test_runner_broadcast_coalesces_and_shutdown_drains_queue():
    runner = BackgroundTaskRunner()
    release = Event()
    completed = []
    try:
        with runner.subscribe("test") as first, runner.subscribe("test") as second:
            for progress in (0.2, 0.5, 1.0):
                runner.publish("test", {"status": "completed" if progress == 1 else "running",
                                        "progress": progress, "message": "test", "events_count": 1})
            assert first.get_nowait()["status"] == second.get_nowait()["status"] == "completed"
            with pytest.raises(Empty):
                first.get_nowait()
        assert runner._subscribers == {}
        def work(number):
            assert release.wait(5)
            completed.append(number)
        runner.submit("first", work, 1)
        runner.submit("second", work, 2)
        timer = Timer(0.1, release.set)
        timer.start()
        runner.shutdown()
        timer.join()
        assert completed == [1, 2]
        with pytest.raises(RuntimeError):
            runner.submit("closed", work, 3)
    finally:
        release.set()
        runner.shutdown()
