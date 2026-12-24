import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
from threading import Event
from time import monotonic, sleep
import wave

from fastapi.testclient import TestClient
import numpy as np
import pytest
from sqlalchemy import func, select

from app.api import live as live_api
from app.config import Settings
from app.db.models import Clip, Match, MediaFile, WhistleEvent
from app.detectors.schemas import WhistleCandidate
from app.live.contracts import AudioChunk, InstantClipResult, RingSegment
from app.live.stream_whistle import SAMPLE_RATE, StreamWhistle, make_inference
from app.main import create_app
from app.media.ffmpeg_utils import find_executable, run_media_command


ORIGIN = 10_000.0
DEVICES = {
    "video_devices": [{"id": "camera", "label": "Fake camera", "backend": "dshow"}],
    "audio_devices": [{"id": "mic", "label": "Fake microphone", "backend": "dshow"}],
    "supports_rkmpp": False,
}


class FakeRing:
    def __init__(self, config, media):
        self.config = config
        self.media = media
        self.is_running = False
        self.now = 0.0
        self.closed = 0.0
        self.cuts = []
        self.stop_calls = 0
        self.fail_cut = False

    def start(self, on_audio):
        self.on_audio = on_audio
        self.is_running = True

    def stop(self):
        self.stop_calls += 1
        self.is_running = False
        if self.config.full_match_output_path:
            self.config.full_match_output_path.write_bytes(self.media.read_bytes())

    def current_mono_sec(self):
        return ORIGIN + self.now

    def buffered_duration_sec(self):
        return self.closed

    def snapshot_segments(self):
        return [RingSegment(0, self.media, ORIGIN, ORIGIN + self.closed, self.closed)] if self.closed else []

    def cut_instant_clip(self, start, end, output_path):
        self.cuts.append((start - ORIGIN, end - ORIGIN))
        output_path.write_bytes(self.media.read_bytes())
        if self.fail_cut:
            raise RuntimeError("simulated cut failure")
        return InstantClipResult(output_path, start, end, end - start, 1, 1)

    def feed(self, start, end, *, pulse=False):
        samples = np.zeros(round((end - start) * SAMPLE_RATE), dtype=np.float32)
        if pulse:
            samples[SAMPLE_RATE:SAMPLE_RATE + SAMPLE_RATE // 10] = 0.25
        self.now = end
        self.on_audio(AudioChunk(samples, SAMPLE_RATE, ORIGIN + start, ORIGIN + end))


@pytest.fixture
def live_system(tmp_path):
    data = tmp_path / "data"
    settings = Settings(data_dir=data, files_dir=tmp_path / "files", db_path=data / "app.sqlite3")
    app = create_app(settings)
    media = tmp_path / "capture.mp4"
    run_media_command([
        find_executable("ffmpeg"), "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=size=96x64:rate=15:duration=5",
        "-f", "lavfi", "-i", "sine=frequency=4000:sample_rate=32000:duration=5",
        "-c:v", "libx264", "-threads", "1", "-c:a", "aac", str(media),
    ])
    rings = []

    def capture(config):
        ring = FakeRing(config, media)
        rings.append(ring)
        return ring

    def infer(samples):
        positive = np.flatnonzero(samples > 0)
        return [WhistleCandidate(int(positive[0]) / SAMPLE_RATE, 0.1, 0.92)] if len(positive) else []

    with TestClient(app) as client:
        service = app.state.live_service
        service._capture_factory = capture
        service._device_provider = lambda: DEVICES
        service._inference_factory = lambda _: infer
        yield app, client, rings
    assert all(not ring.is_running for ring in rings)


def _wait_until(action):
    deadline = monotonic() + 6
    while monotonic() < deadline:
        result = action()
        if result:
            return result
        sleep(0.02)
    pytest.fail("Timed out waiting for IRS state")


def test_devices_and_initial_status(live_system):
    _, client, _ = live_system
    assert client.get("/api/live/devices").json() == DEVICES
    status = client.get("/api/live/status").json()
    assert status == {
        "state": "idle", "session_id": None, "match_id": None, "media_id": None, "source_mode": None,
        "encoder": None, "record_full_match": False, "buffered_sec": 0, "uptime_sec": 0,
        "clips_count": 0, "last_whistle_at": None, "error_message": None,
    }
    assert client.get("/api/live/clips").json() == {"match_id": None, "items": []}
    assert client.post("/api/live/trigger", json={}).status_code == 409
    assert client.post("/api/live/start", json={"match_id": "unknown"}).status_code == 404
    assert client.post("/api/live/start", json={"cooldown_sec": -1}).status_code == 422


def test_delayed_whistle_and_sse_dismiss(live_system, monkeypatch):
    app, client, rings = live_system
    monkeypatch.setattr(live_api, "HEARTBEAT_SEC", 0.05)
    seen = []
    heartbeat = Event()
    detected = Event()

    async def finite_sse(scope, receive, send):
        # TestClient buffers streaming responses. End only after the actual SSE
        # route has sent dismissal, then emulate the browser disconnect.
        ended = asyncio.Event()

        async def receive_until_disconnect():
            await ended.wait()
            return {"type": "http.disconnect"}

        async def send_until_dismiss(message):
            body = message.get("body", b"")
            if body:
                event, data = body.decode().splitlines()[:2]
                event = event.removeprefix("event: ")
                seen.append((event, json.loads(data.removeprefix("data: "))))
                if event == "heartbeat":
                    heartbeat.set()
                if event == "whistle_detected":
                    detected.set()
                if event == "clip_dismissed":
                    await send(message | {"more_body": False})
                    ended.set()
                    return
            await send(message)

        await asyncio.wait_for(app(scope, receive_until_disconnect, send_until_dismiss), timeout=10)

    with ThreadPoolExecutor() as pool:
        # This second client shares the live application without starting a second lifespan.
        response = pool.submit(TestClient(finite_sse).get, "/api/live/events")
        assert heartbeat.wait(4)
        start = client.post("/api/live/start", json={})
        assert start.status_code == 200, start.text
        active = start.json()
        assert client.post("/api/live/start", json={}).status_code == 409
        ring = rings[0]
        ring.feed(0, 2, pulse=True)
        assert detected.wait(4)
        assert ring.cuts == []
        ring.feed(2, 3.99)
        ring.closed = 3.99
        assert client.get("/api/live/clips").json()["items"] == []
        ring.feed(3.99, 4.1)
        ring.closed = 4.1
        clip, = _wait_until(lambda: client.get("/api/live/clips").json()["items"])
        assert ring.cuts == [(0, 4)]
        assert clip["whistle_time_sec"] == 1
        assert clip["confidence"] == 0.92
        assert clip["is_manual_trigger"] is False
        assert client.get(clip["stream_url"]).status_code == 200
        assert client.get(clip["thumbnail_url"]).status_code == 200
        assert client.get("/api/live/status").json()["clips_count"] == 1

        with app.state.session_factory() as db:
            match = db.get(Match, active["match_id"])
            media = db.get(MediaFile, active["media_id"])
            event = db.get(WhistleEvent, clip["whistle_event_id"])
            row = db.get(Clip, clip["id"])
            artifacts = [app.state.settings.files_dir / rel for rel in (row.relative_path, row.thumbnail_path)]
            assert (match.event_name, match.home_team, match.away_team) == ("现场实时 IRS", "实时主队", "实时客队")
            assert (media.media_type, media.source_mode, media.display_name) == ("video", "linked", "实时采集流")
            assert (event.source, event.start_source, event.end_source, event.status) == (
                "auto", "fallback", "fallback", "clipped",
            )
            assert artifacts[0].parent.name == "片段"

        dismissed = client.post(f"/api/live/clips/{clip['id']}/dismiss").json()
        assert dismissed["hard_negative_saved"] is True
        path = app.state.settings.data_dir / "live_hard_negatives" / f"{clip['id']}.wav"
        assert Path(dismissed["hard_negative_path"]) == path
        with wave.open(str(path), "rb") as wav:
            assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (32_000, 1, 2)
            assert wav.getnframes() == 4 * SAMPLE_RATE
            assert any(wav.readframes(wav.getnframes()))
        with app.state.session_factory() as db:
            assert db.get(Clip, clip["id"]) is None
            assert db.get(WhistleEvent, clip["whistle_event_id"]).status == "dismissed"
        assert all(not path.exists() for path in artifacts)
        assert client.get("/api/live/status").json()["clips_count"] == 0
        assert client.post(f"/api/live/clips/{clip['id']}/dismiss").status_code == 404

        stream = response.result(timeout=10)
        assert stream.headers["content-type"].startswith("text/event-stream")
        assert seen[0][0] == "status" and seen[0][1]["state"] == "idle"
        events = {name: data for name, data in seen}
        assert events["whistle_detected"]["event_id"] == clip["whistle_event_id"]
        assert events["whistle_detected"]["whistle_time_sec"] == 1
        assert events["clip_ready"] == clip
        assert events["clip_dismissed"] == dismissed


def test_manual_trigger_retry_reuse_and_dismiss_from_video(live_system):
    app, client, rings = live_system
    first = client.post("/api/live/start", json={"record_full_match": True}).json()
    ring = rings[0]
    ring.now = ring.closed = 4
    ring.fail_cut = True
    trigger = {"title": "挑战回放", "pre_roll_sec": 2, "post_roll_sec": 3}
    assert client.post("/api/live/trigger", json=trigger).status_code == 422
    assert client.get("/api/live/clips").json()["items"] == []
    with app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(WhistleEvent)) == 0
    assert not list(app.state.settings.files_dir.rglob("*.mp4"))
    ring.fail_cut = False
    response = client.post("/api/live/trigger", json=trigger)
    assert response.status_code == 200, response.text
    clip = response.json()
    assert ring.cuts == [(2, 4), (2, 4)]
    assert clip["title"] == "挑战回放"
    assert clip["is_manual_trigger"] is True and clip["whistle_time_sec"] is None
    assert clip["start_sec"] == 2 and clip["end_sec"] == 4
    assert client.post("/api/live/stop").json()["state"] == "idle"
    assert ring.stop_calls == 1 and ring.config.full_match_output_path.is_file()
    second = client.post("/api/live/start", json={}).json()
    assert first["session_id"] != second["session_id"]
    assert (first["match_id"], first["media_id"]) == (second["match_id"], second["media_id"])
    assert client.get("/api/live/clips", params={"match_id": first["match_id"]}).json()["items"] == [clip]
    dismissed = client.post(f"/api/live/clips/{clip['id']}/dismiss").json()
    assert dismissed["hard_negative_saved"]
    with wave.open(dismissed["hard_negative_path"], "rb") as wav:
        assert wav.getnframes() > 0
    assert ring.config.full_match_output_path.is_file()


def test_stop_cancels_scheduled_cut_and_binds_existing_match(live_system):
    app, client, rings = live_system
    with app.state.session_factory.begin() as db:
        match = Match(match_date="2026-12-20", home_team="甲", away_team="乙")
        db.add(match)
        db.flush()
        match_id = match.id
    response = client.post("/api/live/start", json={"match_id": match_id})
    assert response.json()["match_id"] == match_id
    ring, = rings
    ring.feed(0, 2, pulse=True)
    _wait_until(lambda: client.get("/api/live/status").json()["last_whistle_at"])
    assert client.post("/api/live/stop").json()["state"] == "idle"
    ring.now = ring.closed = 5
    assert ring.cuts == []
    assert client.get("/api/live/clips").json() == {"match_id": match_id, "items": []}


def test_physical_4khz_sliding_windows_and_cooldown(tmp_path, monkeypatch):
    monkeypatch.setenv("REFEREE_MODELS_DIR", str(tmp_path))
    stream = StreamWhistle(make_inference("balanced"))
    rate = SAMPLE_RATE
    audio = np.zeros(7 * rate, dtype=np.float32)
    pulse = 0.5 * np.sin(2 * np.pi * 4_000 * np.arange(rate // 5) / rate)
    for onset in (1.1, 2.6, 5.1):
        index = round(onset * rate)
        audio[index:index + len(pulse)] = pulse
    hits = []
    for offset in range(0, len(audio), rate // 2):
        chunk = audio[offset:offset + rate // 2]
        stream.feed(AudioChunk(chunk, rate, ORIGIN + offset / rate, ORIGIN + (offset + len(chunk)) / rate))
        hits.extend(stream.detect_next(timeout=0))
    assert [hit.whistle_time_sec - ORIGIN for hit in hits] == pytest.approx([1.1, 5.1], abs=0.032)
    assert np.array_equal(stream.audio_between(ORIGIN + 1, ORIGIN + 2), audio[rate:2 * rate])

