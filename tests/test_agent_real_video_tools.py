import base64
import json

import pytest

from app.agent import run_agent_analysis, sample_frames, zoom_contact_region
from app.media.ffmpeg_utils import find_executable, run_media_command


@pytest.fixture
def video(settings, db_session, populated_graph):
    media = populated_graph["media"]
    path = settings.files_dir / media.relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    run_media_command([
        find_executable("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
        "color=black:s=640x360:r=10:d=2[still];testsrc2=s=640x360:r=10:d=2[moving];"
        "[still][moving]concat=n=2:v=1:a=0", "-c:v", "libx264", "-preset", "ultrafast", str(path),
    ])
    media.width, media.height, media.fps, media.duration_sec = 640, 360, 10, 4
    media.file_size = path.stat().st_size
    db_session.commit()
    return media


def jpeg(url):
    prefix, encoded = url.split(",", 1)
    assert prefix == "data:image/jpeg;base64"
    raw = base64.b64decode(encoded, validate=True)
    assert raw.startswith(b"\xff\xd8") and raw.endswith(b"\xff\xd9")
    return raw


def test_sampling(video, settings, db_session):
    data = sample_frames(video.id, 0, 4, 4, db=db_session, settings=settings)["data"]
    assert data["source"] == "ffmpeg"
    frames = data["frames"]
    assert len(frames) == 16
    assert max(f["motion_score"] for f in frames[:8]) < .001
    assert min(f["motion_score"] for f in frames[9:]) > .005
    encoded = [f for f in frames if f.get("jpeg_bytes")]
    assert len(encoded) == len(data["image_data_urls"]) == 8
    assert [f["frame_index"] for f in encoded] == [round(i * 15 / 7) for i in range(8)]
    for frame, url in zip(encoded, data["image_data_urls"]):
        assert (frame["width"], frame["height"]) == (320, 180)
        assert frame["jpeg_bytes"] == len(jpeg(url))


def test_crop(video, settings, db_session):
    data = zoom_contact_region(video.id, 9, [.25, .25, .75, .75], db=db_session, settings=settings)["data"]
    assert data["source"] == "ffmpeg" and 0 <= data["time_sec"] <= 4
    assert (data["crop_width"], data["crop_height"]) == (320, 180)
    assert data["jpeg_bytes"] == len(jpeg(data["image_data_urls"][0]))
    full = zoom_contact_region(video.id, 0, [0, 0, 1, 1], db=db_session, settings=settings)["data"]
    assert (full["crop_width"], full["crop_height"]) == (480, 270)


def test_missing_file(populated_graph, settings, db_session):
    media_id = populated_graph["media"].id
    assert sample_frames(media_id, 0, 2, db=db_session, settings=settings) == sample_frames(media_id, 0, 2)
    box = [0, 0, 1, 1]
    assert zoom_contact_region(media_id, 1, box, db=db_session, settings=settings) == zoom_contact_region(media_id, 1, box)


@pytest.mark.parametrize("fps", [1, 4])
def test_visual_round(video, settings, db_session, monkeypatch, fps):
    monkeypatch.setenv("VLM_API_KEY", "test-video-secret")
    monkeypatch.setenv("VLM_BASE_URL", "https://example.test/v1")
    requests = []

    def send(request, timeout):
        requests.append(json.loads(request.data)["messages"])
        if len(requests) == 1:
            calls = [
                ("sample_frames", dict(media_id=video.id, start_sec=0, end_sec=4, fps=fps)),
                ("zoom_contact_region", dict(media_id=video.id, time_sec=3, bbox=[0, 0, 1, 1])),
                ("search_fiba_rules", dict(query="走步", top_k=1)),
            ]
            message = dict(role="assistant", tool_calls=[
                dict(id=str(i), type="function", function=dict(name=name, arguments=json.dumps(args)))
                for i, (name, args) in enumerate(calls)])
        else:
            answer = dict(predicted_call="traveling", confidence=.8, cited_rule_ids=["FIBA-25"],
                          reasoning_zh="走步" + requests[-1][-1]["content"][1]["image_url"]["url"])
            message = dict(role="assistant", content=json.dumps(answer))
        return {"choices": [{"message": message}]}

    trace = run_agent_analysis(dict(media_id=video.id, start_sec=0, end_sec=4, backend_mode="vlm"),
                               db=db_session, settings=settings, http_send=send)
    assert trace["status"] == "completed"
    tools = requests[1][-4:-1]
    assert [m["role"] for m in tools] == ["tool"] * 3
    assert "image_data_urls" not in json.dumps(tools) and "base64" not in json.dumps(tools)
    count = min(8, 4 * fps)
    assert [json.loads(m["content"])["data"]["image_count"] for m in tools[:2]] == [count, 1]
    observation = requests[1][-1]
    assert observation["role"] == "user" and observation["content"][0]["type"] == "text"
    images = observation["content"][1:]
    assert len(images) == min(count + 1, 8)
    stored = (settings.data_dir / "agent_traces" / "traces.jsonl").read_text(encoding="utf-8")
    assert "data:image/jpeg;base64" not in stored and "image_data_urls" not in stored
    for item in images:
        assert item["type"] == "image_url" and item["image_url"]["detail"] == "low"
        url = item["image_url"]["url"]
        jpeg(url)
        assert url.split(",")[1] not in stored
    assert [s["estimated_tokens"] for s in trace["steps"][:2]] == [80 + 4 * fps * 6 + count * 85, 80 + 170]
