import json
from pathlib import Path
from urllib.parse import unquote

import pytest
from sqlalchemy import select

from app.db.models import Clip, ClipKeyframe
from app.detectors import build_manual_event
from app.media import MediaError
from app.media.ffmpeg_utils import find_executable, run_media_command
from app.services import analysis_service, clip_service


@pytest.fixture
def match_media(client, match_payload, tmp_path, monkeypatch):
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path / "no-models"))
    monkeypatch.setenv("REFEREE_WHISTLE_CACHE_DIR", str(tmp_path / "whistle-cache"))
    path = tmp_path / "game.mp4"
    audio = (r"aevalsrc=0.06*sin(2*PI*400*t)"
             r"+0.55*between(t\,2\,2.4)*sin(2*PI*3200*t)"
             r"+0.55*between(t\,4.5\,4.9)*sin(2*PI*3400*t):s=16000:d=11")
    run_media_command([
        find_executable("ffmpeg"), "-v", "error", "-nostdin", "-f", "lavfi", "-i",
        "testsrc2=s=96x64:r=10:d=11", "-f", "lavfi", "-i", audio,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(path),
    ])
    match = client.post("/api/matches", json=match_payload)
    assert match.status_code == 201, match.text
    match_id = match.json()["id"]
    response = client.post(f"/api/matches/{match_id}/media/upload",
                           files={"file": ("game.mp4", path.read_bytes(), "video/mp4")})
    assert response.status_code == 201, response.text
    return match_id, response.json()["media"]["id"]


def create_event(client, media_id, time, start, end):
    response = client.post(f"/api/media/{media_id}/whistle-events", json={
        "whistle_time_sec": time, "suggested_start_sec": start, "suggested_end_sec": end,
    })
    assert response.status_code == 201, response.text
    return response.json()


def create_clip(client, match_media, event):
    match_id, media_id = match_media
    response = client.post("/api/clips", json={
        "match_id": match_id, "media_id": media_id, "whistle_event_id": event["id"],
        "start_sec": event["suggested_start_sec"], "end_sec": event["suggested_end_sec"],
    })
    assert response.status_code == 201, response.text
    return response.json()


def clip_paths(app, clip_id):
    with app.state.session_factory() as db:
        clip = db.get(Clip, clip_id)
        keyframes = list(db.scalars(select(ClipKeyframe.relative_path).where(ClipKeyframe.clip_id == clip_id)))
        return tuple(app.state.settings.files_dir / name
                     for name in (clip.relative_path, clip.thumbnail_path, *keyframes))


def test_recut_publishes_new_version_with_locked_old_video(client, app, match_media, monkeypatch, caplog):
    event = create_event(client, match_media[1], 2, 1, 4)
    clip = create_clip(client, match_media, event)
    base = f"/api/clips/{clip['id']}"
    for summary in ("第一次", "复核"):
        assert client.put(base + "/review", json={"review_status": "reviewed", "summary": summary}).status_code == 200
    review = client.get(base + "/review").json()
    revisions = client.get(base + "/review/revisions").json()
    old_video, old_thumbnail = clip_paths(app, clip["id"])
    original_unlink = Path.unlink

    def unlink(path, *args, **kwargs):
        if path == old_video:
            raise PermissionError("simulated Windows sharing violation")
        return original_unlink(path, *args, **kwargs)

    with old_video.open("rb"), monkeypatch.context() as scoped:
        scoped.setattr(Path, "unlink", unlink)
        response = client.patch(base + "/recut", json={"start_sec": 0.5, "end_sec": 5})
    assert response.status_code == 200, response.text
    updated = response.json()
    new_video, new_thumbnail = clip_paths(app, clip["id"])
    assert new_video != old_video and new_video.parent == old_video.parent and new_video.is_file()
    assert new_thumbnail != old_thumbnail and new_thumbnail.parent == old_thumbnail.parent and new_thumbnail.is_file()
    assert old_video.exists() and not old_thumbnail.exists()
    assert "simulated Windows sharing violation" in caplog.text
    assert updated["filename"] == clip["filename"]
    assert client.get(base + "/review").json() == review
    assert client.get(base + "/review/revisions").json() == revisions
    assert client.get(updated["stream_url"]).content == new_video.read_bytes()
    result = client.get(updated["stream_url"], headers={"Range": "bytes=0-63"})
    assert result.status_code == 206 and result.content == new_video.read_bytes()[:64]
    download = client.get(updated["download_url"])
    assert download.content == new_video.read_bytes()
    assert clip["filename"] in unquote(download.headers["content-disposition"])
    second = client.patch(base + "/recut", json={"start_sec": 1, "end_sec": 5.5})
    assert second.status_code == 200 and second.json()["filename"] == clip["filename"]
    newest_video, _ = clip_paths(app, clip["id"])
    assert newest_video.stem.count("_r") == 1 and newest_video != new_video
    assert not new_video.exists()


def analyze(client, media_id, params=None):
    response = client.post(f"/api/media/{media_id}/analysis-runs", json={
        "run_type": "whistle", "possession_detector": None, "params": params or {},
    })
    assert response.status_code == 202, response.text
    run_id = response.json()["id"]
    stream = client.get(f"/api/analysis-runs/{run_id}/events-stream")
    terminal = [json.loads(line[6:]) for line in stream.text.splitlines() if line.startswith("data: ")][-1]
    assert terminal["status"] == "completed", terminal
    listing = client.get(f"/api/media/{media_id}/whistle-events", params={"run_id": run_id})
    assert listing.status_code == 200
    return listing.json()["items"]


def test_real_close_whistles_merge_in_analysis_and_targeted_search(client, match_media):
    media_id = match_media[1]
    separate = analyze(client, media_id, {"merge_play_gap_sec": 0})
    assert [item["whistle_time_sec"] for item in separate] == pytest.approx([2, 4.5], abs=0.2)
    merged, = analyze(client, media_id)
    assert merged["evidence"]["merged_whistles"] == [item["whistle_time_sec"] for item in separate]
    assert merged["whistle_time_sec"] == separate[0]["whistle_time_sec"]
    assert merged["confidence"] == separate[0]["confidence"]
    assert merged["suggested_start_sec"] == min(item["suggested_start_sec"] for item in separate)
    assert merged["suggested_end_sec"] == max(item["suggested_end_sec"] for item in separate)
    targeted = client.post(f"/api/media/{media_id}/targeted-whistle-search", json={
        "windows": [{"center_sec": 4, "radius_sec": 4}], "whistle_detector": "baseline_narrowband",
    })
    assert targeted.status_code == 201, targeted.text
    local, = targeted.json()["items"]
    assert local["evidence"]["merged_whistles"] == pytest.approx([2, 4.5], abs=0.2)


def test_merge_gap_uses_sorted_adjacent_times_and_preserves_wide_gap(client, match_media, monkeypatch):
    def detect(ctx, *args, **kwargs):
        events = [build_manual_event(time, ctx.duration_sec, 1, 1) for time in (10, 5.5, 2, 4.5)]
        events[1].suggested_start_sec = 0.5
        events[1].start_source = "ai_possession"
        events[1].end_source = "ai_reporting"
        return events

    monkeypatch.setattr(analysis_service, "run_detection_pipeline", detect)
    merged, distinct = analyze(client, match_media[1])
    assert merged["evidence"]["merged_whistles"] == [2, 4.5, 5.5]
    assert (merged["suggested_start_sec"], merged["suggested_end_sec"], merged["end_offset_sec"]) == (0.5, 6.5, 4.5)
    assert (merged["start_source"], merged["end_source"]) == ("ai_possession", "ai_reporting")
    assert distinct["whistle_time_sec"] == 10 and "merged_whistles" not in distinct["evidence"]
    one, = analyze(client, match_media[1], {"merge_play_gap_sec": 4.5})
    assert one["evidence"]["merged_whistles"] == [2, 4.5, 5.5, 10]
    endpoint = f"/api/media/{match_media[1]}/analysis-runs"
    for invalid in (-0.1, True, "3.5"):
        assert client.post(endpoint, json={"params": {"merge_play_gap_sec": invalid}}).status_code == 422


def test_dismiss_removes_clips_and_counts_hard_negatives(client, app, match_media, monkeypatch, caplog):
    _, media_id = match_media
    create_event(client, media_id, 1, 0, 2)
    single = create_event(client, media_id, 3, 1, 4)
    batch = create_event(client, media_id, 5, 3, 6)
    first, second, third = (create_clip(client, match_media, event) for event in (single, batch, batch))
    for clip in (first, second, third):
        response = client.post(f"/api/clips/{clip['id']}/keyframes",
                               data={"frame_sec": "1"}, files={"image": ("frame.jpg", b"\xff\xd8\xffdata")})
        assert response.status_code == 201, response.text
    first_paths = clip_paths(app, first["id"])
    batch_paths = clip_paths(app, second["id"]) + clip_paths(app, third["id"])
    original_unlink = Path.unlink

    def unlink(path, *args, **kwargs):
        if path == first_paths[0]:
            raise PermissionError("locked false positive")
        return original_unlink(path, *args, **kwargs)

    with monkeypatch.context() as scoped:
        scoped.setattr(Path, "unlink", unlink)
        dismissed = client.patch(f"/api/whistle-events/{single['id']}", json={"status": "dismissed"})
    assert dismissed.status_code == 200 and dismissed.json()["clip_id"] is None
    assert first_paths[0].exists() and all(not path.exists() for path in first_paths[1:])
    assert "locked false positive" in caplog.text
    endpoint = "/api/whistle-events/batch-dismiss"
    assert client.post(endpoint, json={"event_ids": []}).status_code == 422
    body = {"event_ids": [batch["id"], "missing", batch["id"], single["id"], "missing"]}
    response = client.post(endpoint, json=body)
    assert response.status_code == 200
    assert response.json() == {
        "dismissed_count": 2, "deleted_clips_count": 2, "event_ids": [batch["id"], single["id"]],
        "missing_ids": ["missing"],
    }
    assert client.post(endpoint, json=body).json()["deleted_clips_count"] == 0
    assert all(not path.exists() for path in batch_paths)
    for clip in (first, second, third):
        assert client.get(f"/api/clips/{clip['id']}").status_code == 404
    events = client.get(f"/api/media/{media_id}/whistle-events", params={"status": "dismissed"}).json()["items"]
    assert {item["id"] for item in events} == {single["id"], batch["id"]}
    assert client.get("/api/system/whistle-dataset/preview").json()["total_hard_negatives"] == 2


def test_manual_merge_preserves_second_whistle_and_replaces_clips(client, app, match_media, monkeypatch):
    match_id, media_id = match_media
    first = create_event(client, media_id, 3, 1.5, 5)
    second = create_event(client, media_id, 5, 0.5, 8)
    before = [create_clip(client, match_media, event) for event in (first, second)]
    paths = [path for clip in before for path in clip_paths(app, clip["id"])]
    endpoint = "/api/clips/merge"
    payload = {"media_id": media_id, "event_ids": [second["id"], first["id"], second["id"]]}
    assert client.post(endpoint, json=payload | {"event_ids": [first["id"]] * 2}).status_code == 422
    assert client.post(endpoint, json=payload | {"event_ids": [first["id"], "missing"]}).status_code == 404

    def fail(*args):
        raise MediaError("encode failure")

    with monkeypatch.context() as scoped:
        scoped.setattr(clip_service, "_encode_files", fail)
        assert client.post(endpoint, json=payload).status_code == 422
    assert all(path.is_file() for path in paths)
    assert len(client.get(f"/api/matches/{match_id}/clips").json()["items"]) == 2

    result = client.post(endpoint, json=payload)
    assert result.status_code == 201, result.text
    clip = result.json()
    assert (clip["whistle_event_id"], clip["start_sec"], clip["end_sec"], clip["title"]) == (
        first["id"], 0.5, 8, "合并哨声 00:03",
    )
    assert [item["id"] for item in client.get(f"/api/matches/{match_id}/clips").json()["items"]] == [clip["id"]]
    assert all(not path.exists() for path in paths)
    assert client.get(clip["stream_url"], headers={"Range": "bytes=0-63"}).status_code == 206
    events = client.get(f"/api/media/{media_id}/whistle-events").json()["items"]
    assert [item["status"] for item in events] == ["clipped", "confirmed"]
    assert events[1]["evidence"]["merged_into_clip_id"] == clip["id"]
    dataset = client.get("/api/system/whistle-dataset/preview").json()
    assert (dataset["total_positive_whistles"], dataset["total_hard_negatives"]) == (2, 0)
