import json

from app.media.ffmpeg_utils import find_executable, run_media_command
from app.services import clip_service


DEFAULTS_URL = "/api/system/pipeline-defaults"


def test_pipeline_defaults_persist_and_resolve(client, settings, tmp_path, monkeypatch):
    models = tmp_path / "models"
    models.mkdir()
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(models))
    data = client.get(DEFAULTS_URL).json()
    resolved = data.pop("resolved")
    assert data == {
        "auto_process_on_upload": False, "auto_clip_on_upload": False, "whistle_detector": "auto",
        "possession_detector": "auto", "reporting_end_detector": "auto", "pre_roll_sec": 12,
        "post_roll_sec": 8, "targeted_window_radius_sec": 90, "vlm_base_url": "", "vlm_model": "",
    }
    assert resolved["whistle_detector"] == "baseline_narrowband"
    assert resolved["possession_detector"] == "video_motion_start"
    assert not any(resolved["weights"].values())
    for filename, kind, expected in (
        ("ced_tiny.onnx", "whistle", "onnx_ced_tiny"),
        ("frame_mn10.onnx", "whistle", "hybrid_whistle"),
        ("possession_det.onnx", "possession", "onnx_possession_start"),
    ):
        (models / filename).touch()
        resolved = client.get(DEFAULTS_URL).json()["resolved"]
        assert resolved[f"{kind}_detector"] == expected
        assert resolved["weights"][filename]
    data.update(pre_roll_sec=8.5, auto_clip_on_upload=False, whistle_detector="baseline_narrowband")
    saved = client.put(DEFAULTS_URL, json=data)
    assert saved.status_code == 200
    assert saved.json()["resolved"]["whistle_detector"] == "baseline_narrowband"
    assert client.get(DEFAULTS_URL).json() == saved.json()
    assert json.loads((settings.data_dir / "pipeline_defaults.json").read_text()) == data
    for change in ({"whistle_detector": "video_motion_start"}, {"post_roll_sec": -1}, {"resolved": {}}):
        assert client.put(DEFAULTS_URL, json={**data, **change}).status_code == 422
    assert client.get(DEFAULTS_URL).json() == saved.json()


def make_video(tmp_path):
    video = tmp_path / "比赛.mp4"
    audio = (r"aevalsrc=0.08*sin(2*PI*400*t)+0.5*between(t\,2\,2.4)*sin(2*PI*3200*t)"
             r"+0.5*between(t\,6.5\,6.9)*sin(2*PI*3800*t):s=16000:d=10")
    run_media_command([
        find_executable("ffmpeg"), "-v", "error", "-nostdin", "-f", "lavfi", "-i",
        "color=c=blue:s=64x48:r=10:d=10", "-f", "lavfi", "-i", audio,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(video),
    ])
    return ("比赛.mp4", video.read_bytes(), "video/mp4")


def terminal(client, run_id):
    response = client.get(f"/api/analysis-runs/{run_id}/events-stream")
    assert response.status_code == 200
    messages = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert messages[-1]["status"] == "completed", messages
    assert [item["progress"] for item in messages] == sorted(item["progress"] for item in messages)
    return messages[-1]


def test_upload_auto_pipeline_generates_playable_clips(client, match_payload, tmp_path, monkeypatch):
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path / "missing-models"))
    match = client.post("/api/matches", json=match_payload).json()["id"]
    url = f"/api/matches/{match}/media/upload"
    files = {"file": make_video(tmp_path)}
    flags = {"auto_process": "true", "auto_clip": "true"}
    response = client.post(url, files=files, data=flags)
    assert response.status_code == 201, response.text
    run_id = response.json()["auto_run_id"]
    last = terminal(client, run_id)
    assert last["phase"] == "completed"
    assert last["clips_count"] == last["events_count"] == 2
    assert client.get(f"/api/analysis-runs/{run_id}").json()["detector_name"] == "baseline_narrowband"
    media = response.json()["media"]
    events = client.get(f"/api/media/{media['id']}/whistle-events").json()["items"]
    assert all(event["status"] == "clipped" and event["start_source"] == "fallback" for event in events)
    clips = client.get(f"/api/matches/{match}/clips").json()["items"]
    assert len(clips) == 2
    for clip in clips:
        assert clip["status"] == "ready"
        assert client.get(clip["thumbnail_url"]).content.startswith(b"\xff\xd8")
        stream = client.get(clip["stream_url"], headers={"Range": "bytes=0-63"})
        assert stream.status_code == 206 and b"ftyp" in stream.content
    duplicate = client.post(url, files=files, data=flags)
    assert duplicate.status_code == 200 and duplicate.json().get("auto_run_id") is None
    assert len(client.get(f"/api/media/{media['id']}/analysis-runs").json()["items"]) == 1


def test_opt_in_manual_run_keeps_other_clips_when_one_fails(client, match_payload, tmp_path, monkeypatch):
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path / "missing-models"))
    match = client.post("/api/matches", json=match_payload).json()["id"]
    uploaded = client.post(f"/api/matches/{match}/media/upload", files={"file": make_video(tmp_path)})
    assert uploaded.status_code == 201 and uploaded.json().get("auto_run_id") is None
    url = f"/api/media/{uploaded.json()['media']['id']}/analysis-runs"
    assert client.get(url).json() == {"items": []}
    original = clip_service.create_clip
    attempted = []

    def fail_first(db, settings, payload):
        attempted.append(payload.whistle_event_id)
        if len(attempted) == 1:
            raise RuntimeError("first clip failed")
        return original(db, settings, payload)

    monkeypatch.setattr(clip_service, "create_clip", fail_first)
    result = client.post(url, json={"whistle_detector": "auto", "possession_detector": "auto", "auto_clip": True})
    assert result.status_code == 202, result.text
    last = terminal(client, result.json()["id"])
    assert len(attempted) == last["events_count"] == 2
    assert last["clips_count"] == 1
