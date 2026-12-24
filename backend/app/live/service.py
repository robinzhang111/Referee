"""Coordinate the capture session, clip persistence and live event subscribers."""

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from hashlib import file_digest, sha256
from heapq import heappop, heappush
from io import BytesIO
import json
import logging
from threading import Event, RLock, Thread
from time import monotonic
from typing import TYPE_CHECKING
import wave

from fastapi import HTTPException
from pydantic import BaseModel
from sqlalchemy import func, select

from app.db.base import new_id, utc_now
from app.db.models import Clip, Match, MediaFile, WhistleEvent
from app.live.contracts import CaptureConfig, LiveSessionState, RingBufferProtocol
from app.media import MediaError, extract_thumbnail, safe_resolve, write_stream_atomic
from app.media.ffmpeg_utils import find_executable, run_media_command
from app.schemas.live import LiveClipList, LiveClipOut, LiveDevicesOut, LiveDismissOut, LiveStatusOut
from app.services import clip_service, review_service
from app.services.maintenance_service import guard_clip_artifacts
from app.services.match_service import ensure_storage_folder, get_match
from app.services.media_service import file_path

if TYPE_CHECKING:
    from app.live.stream_whistle import StreamWhistle


logger = logging.getLogger(__name__)
LIVE_MATCH = {"event_name": "现场实时 IRS", "home_team": "实时主队", "away_team": "实时客队"}
LIVE_MEDIA = "实时采集流"
PCM_RATE = CaptureConfig.audio_sample_rate


def _capture_factory(config: CaptureConfig) -> RingBufferProtocol:
    try:
        from app.live.capture import LiveCaptureSession
    except ModuleNotFoundError as error:
        if error.name != "app.live.capture":
            raise
        raise HTTPException(503, "实时采集模块尚未安装") from error
    return LiveCaptureSession(config)


def _device_provider():
    try:
        from app.live.capture_devices import list_live_devices
    except ModuleNotFoundError as error:
        if error.name != "app.live.capture_devices":
            raise
        return {"video_devices": [], "audio_devices": [], "supports_rkmpp": False}
    return list_live_devices()


@dataclass
class _Session:
    id: str
    match_id: str
    media_id: str
    config: CaptureConfig
    capture: RingBufferProtocol
    whistle: "StreamWhistle"
    stop: Event
    worker: Thread | None = None
    started_at: float | None = None
    last_whistle_at: datetime | None = None


def _live_rows():
    # Only events created by this service qualify, including across restarts.
    return select(Clip, WhistleEvent).join(WhistleEvent, Clip.whistle_event_id == WhistleEvent.id).where(
        func.json_extract(
            func.iif(func.json_valid(WhistleEvent.evidence_json), WhistleEvent.evidence_json, "{}"),
            "$.live_session_id",
        ).is_not(None),
    )


def _clip_output(clip, event, review=None):
    manual = event.source == "manual"
    return LiveClipOut(
        **clip_service.output(clip, with_review=True, review=review).model_dump(),
        whistle_time_sec=None if manual else event.whistle_time_sec,
        confidence=event.confidence, is_manual_trigger=manual,
    )


def _enqueue(queue, item):
    if queue.full():
        # Disconnect slow readers. EventSource can reconnect and reload persisted clips.
        while not queue.empty():
            queue.get_nowait()
        item = None
    queue.put_nowait(item)


class LiveIrsService:
    def __init__(self, settings, session_factory, *,
                 capture_factory: Callable[[CaptureConfig], RingBufferProtocol] = _capture_factory,
                 device_provider: Callable = _device_provider, inference_factory: Callable | None = None):
        self.settings = settings
        self._db = session_factory
        self._capture_factory = capture_factory
        self._device_provider = device_provider
        self._inference_factory = inference_factory
        self._lock = RLock()
        self._session: _Session | None = None
        self._state: LiveSessionState = "idle"
        self._error: str | None = None
        self._subscribers: dict[asyncio.Queue, asyncio.AbstractEventLoop] = {}

    def status(self) -> LiveStatusOut:
        with self._lock:
            fields = {"state": self._state, "error_message": self._error}
            session = self._session
            if session is None:
                return LiveStatusOut(**fields)
            active = self._state == "running"
            with self._db() as db:
                count = db.scalar(select(func.count()).select_from(
                    _live_rows().where(Clip.match_id == session.match_id).subquery(),
                ))
            return LiveStatusOut(
                **fields, session_id=session.id, match_id=session.match_id, media_id=session.media_id,
                source_mode=session.config.source_mode,
                encoder=session.config.encoder,
                record_full_match=session.config.record_full_match,
                buffered_sec=session.capture.buffered_duration_sec() if active else 0,
                uptime_sec=monotonic() - session.started_at if active and session.started_at is not None else 0,
                clips_count=count, last_whistle_at=session.last_whistle_at,
            )

    def devices(self) -> LiveDevicesOut:
        return LiveDevicesOut.model_validate(self._device_provider())

    def subscribe(self, loop):
        with self._lock:
            queue = asyncio.Queue(maxsize=32)
            queue.put_nowait(("status", self.status().model_dump(mode="json")))
            self._subscribers[queue] = loop
            return queue

    def unsubscribe(self, queue):
        with self._lock:
            self._subscribers.pop(queue, None)

    def _publish(self, event, payload):
        data = payload.model_dump(mode="json") if isinstance(payload, BaseModel) else payload
        with self._lock:
            for queue, loop in list(self._subscribers.items()):
                try:
                    loop.call_soon_threadsafe(_enqueue, queue, (event, data))
                except RuntimeError:
                    self._subscribers.pop(queue, None)

    def _set_state(self, state, error=None):
        self._state, self._error = state, error
        status = self.status()
        self._publish("status", status)
        return status

    @guard_clip_artifacts
    def _bind(self, db, match_id):
        if match_id is not None:
            match = get_match(db, match_id)
        else:
            today = date.today().isoformat()
            match = db.scalar(select(Match).filter_by(match_date=today, **LIVE_MATCH)
                              .order_by(Match.created_at, Match.id).limit(1))
            if match is None:
                match = Match(match_date=today, **LIVE_MATCH)
                db.add(match)
                db.flush()
        folder = ensure_storage_folder(db, self.settings, match)
        marker = f"live/source/{match.id}"
        media = db.scalar(select(MediaFile).where(MediaFile.relative_path == marker))
        if media is None:
            media = MediaFile(
                match_id=match.id, media_type="video", source_mode="linked", display_name=LIVE_MEDIA,
                original_name=LIVE_MEDIA, relative_path=marker, file_size=0,
                sha256=sha256(marker.encode()).hexdigest(), has_audio=True,
            )
            db.add(media)
            db.flush()
        return match.id, media.id, folder

    def start(self, db, payload) -> LiveStatusOut:
        with self._lock:
            previous = self._session
            if self._state in ("starting", "running", "stopping") or (previous and previous.capture.is_running):
                raise HTTPException(409, "实时会话已启动或正在收尾")
            self._set_state("starting")
            session = None
            try:
                from app.live.stream_whistle import StreamWhistle, make_inference

                match_id, media_id, folder = self._bind(db, payload.match_id)
                session_id = new_id()
                archive = None
                if payload.record_full_match:
                    # Keep capture archives outside the orphan cleaner's managed directories.
                    archive = file_path(self.settings, f"{folder}/整场录像/实时整场_{session_id}.mp4")
                    archive.parent.mkdir(parents=True, exist_ok=True)
                config = CaptureConfig(
                    **payload.model_dump(exclude={"match_id", "sensitivity", "cooldown_sec"}),
                    full_match_output_path=archive,
                )
                capture = self._capture_factory(config)
                inference = (self._inference_factory or make_inference)(payload.sensitivity)
                whistle = StreamWhistle(inference, payload.cooldown_sec)
                session = _Session(session_id, match_id, media_id, config, capture, whistle, Event())
                capture.start(whistle.feed)
                if not capture.is_running:
                    raise RuntimeError("Capture did not start")
                db.commit()
                session.started_at = monotonic()
                self._session = session
                session.worker = Thread(target=self._listen, args=(session,), name="live-whistle", daemon=True)
                status = self._set_state("running")
                session.worker.start()
                return status
            except Exception as error:
                db.rollback()
                self._session = previous
                if session is not None:
                    try:
                        session.capture.stop()
                    except Exception:
                        self._session = session
                        logger.exception("Failed to clean up live capture after start failure")
                message = str(error.detail) if isinstance(error, HTTPException) else "无法启动实时采集"
                self._set_state("error", message)
                if isinstance(error, HTTPException):
                    raise
                logger.exception("Live capture failed to start")
                raise HTTPException(503, message) from error

    def stop(self) -> LiveStatusOut:
        with self._lock:
            if self._state == "idle" or self._state == "stopping":
                return self.status()
            session = self._session
            if session is None:
                return self._set_state("idle")
            self._set_state("stopping")
            session.stop.set()
        try:
            if session.worker is not None and session.worker.ident is not None:
                session.worker.join()
            session.capture.stop()
        except Exception as error:
            logger.exception("Live capture failed to stop")
            with self._lock:
                self._set_state("error", "无法停止实时采集")
            raise HTTPException(503, "无法停止实时采集") from error
        with self._lock:
            return self._set_state("idle")

    def shutdown(self) -> None:
        self.stop()

    def _listen(self, session):
        pending = []
        config = session.config
        while not session.stop.is_set():
            try:
                now = session.capture.current_mono_sec()
                if pending and pending[0][0] <= now:
                    end, event_id, hit = pending[0]
                    # Wait for the GOP containing the post-roll boundary to close.
                    segments = session.capture.snapshot_segments()
                    if segments and segments[-1].end_mono_sec >= end - 1e-6:
                        heappop(pending)
                        with self._lock:
                            if self._state == "running" and not session.stop.is_set():
                                with self._db() as db:
                                    self._cut(db, session, event_id, hit.whistle_time_sec, hit.confidence,
                                              config.pre_roll_sec, end, "", hit.evidence)
                        continue
                    if now > end + 2 * config.segment_duration_sec:
                        heappop(pending)
                        raise RuntimeError("Post-roll did not enter live ring buffer")
                if not session.capture.is_running:
                    with self._lock:
                        if self._state == "running":
                            self._set_state("error", "实时采集已中断")
                    return
                for hit in session.whistle.detect_next(timeout=0.05):
                    with self._lock:
                        if self._state != "running" or session.stop.is_set():
                            return
                        event_id = new_id()
                        end = hit.whistle_time_sec + config.post_roll_sec
                        observed_at = utc_now()
                        now = session.capture.current_mono_sec()
                        session.last_whistle_at = observed_at + timedelta(seconds=hit.whistle_time_sec - now)
                        heappush(pending, (end, event_id, hit))
                        self._publish("whistle_detected", {
                            "session_id": session.id, "event_id": event_id,
                            "whistle_time_sec": max(0, hit.whistle_time_sec - session.whistle.origin),
                            "confidence": hit.confidence,
                            "scheduled_cut_at": (observed_at + timedelta(seconds=end - now)).isoformat(),
                        })
            except Exception:
                logger.exception("Live whistle processing failed")
                with self._lock:
                    if self._state == "running":
                        self._set_state("running", "实时听哨或截片失败")
                if session.stop.wait(0.05):
                    return

    def trigger(self, db, payload) -> LiveClipOut:
        with self._lock:
            session = self._session
            if self._state != "running" or not session.capture.is_running:
                raise HTTPException(409, "实时采集未运行")
            pre_roll = session.config.pre_roll_sec if payload.pre_roll_sec is None else payload.pre_roll_sec
            now = session.capture.current_mono_sec()
            return self._cut(db, session, new_id(), now, None, pre_roll, now, payload.title)

    @guard_clip_artifacts
    def _cut(self, db, session, event_id, whistle_time, confidence, pre_roll, end, title, evidence=None):
        origin = session.whistle.origin
        if origin is None:
            segments = session.capture.snapshot_segments()
            if not segments:
                raise HTTPException(422, "实时缓存尚无可用片段")
            origin = segments[0].start_mono_sec
        start = max(origin, whistle_time - pre_roll)
        if start >= end:
            raise HTTPException(422, "实时片段窗口为空")
        match = get_match(db, session.match_id)
        clip_id = new_id()
        relatives = clip_service._clip_paths(db, self.settings, match, clip_id)
        video, thumbnail = paths = tuple(file_path(self.settings, relative) for relative in relatives)
        manual = evidence is None
        try:
            video.parent.mkdir(parents=True, exist_ok=True)
            result = session.capture.cut_instant_clip(start, end, video)
            extract_thumbnail(video, thumbnail, result.duration_sec / 2)
            event = WhistleEvent(
                id=event_id, media_id=session.media_id, source="manual" if manual else "auto",
                whistle_time_sec=max(0, whistle_time - origin), confidence=confidence,
                suggested_start_sec=start - origin, suggested_end_sec=end - origin,
                start_source="fallback", end_source="fallback", end_offset_sec=end - whistle_time,
                status="clipped", evidence_json=json.dumps(
                    (evidence or {}) | {"live_session_id": session.id}, ensure_ascii=False, allow_nan=False,
                ),
            )
            db.add(event)
            db.flush()
            clip = Clip(
                id=clip_id, match_id=match.id, media_id=session.media_id, whistle_event_id=event_id,
                title=title or ("手动回放" if manual else "实时哨声"), status="ready",
                start_sec=max(0, result.start_mono_sec - origin), end_sec=result.end_mono_sec - origin,
                relative_path=relatives[0], thumbnail_path=relatives[1],
            )
            with video.open("rb") as stream:
                clip.sha256 = file_digest(stream, "sha256").hexdigest()
            db.add(clip)
            db.flush()
            output = _clip_output(clip, event)
            db.commit()
        except Exception as error:
            db.rollback()
            clip_service._discard_artifacts(paths)
            if isinstance(error, (RuntimeError, ValueError)):
                raise HTTPException(422, "实时缓存尚不能生成该片段") from error
            if isinstance(error, OSError):
                raise HTTPException(500, "无法写入实时片段文件") from error
            raise
        self._publish("clip_ready", output)
        return output

    def list_clips(self, db, match_id: str | None) -> LiveClipList:
        if match_id is None:
            with self._lock:
                match_id = self._session.match_id if self._session else None
        if match_id is None:
            return LiveClipList(match_id=None, items=[])
        get_match(db, match_id)
        rows = db.execute(_live_rows().where(Clip.match_id == match_id)
                          .order_by(Clip.created_at.desc(), Clip.id.desc())).all()
        reviews = review_service.outputs_for_clips(db, [clip.id for clip, _ in rows])
        return LiveClipList(match_id=match_id, items=[
            _clip_output(clip, event, reviews.get(clip.id)) for clip, event in rows
        ])

    def dismiss_clip(self, db, clip_id: str) -> LiveDismissOut:
        with self._lock:
            output = self._dismiss(db, clip_id)
            self._publish("clip_dismissed", output)
            return output

    @guard_clip_artifacts
    def _dismiss(self, db, clip_id):
        row = db.execute(_live_rows().where(Clip.id == clip_id)).one_or_none()
        if row is None:
            raise HTTPException(404, "实时片段不存在")
        clip, event = row
        artifacts = clip_service._artifact_paths(db, self.settings, clip)
        current = self._session
        session_id = json.loads(event.evidence_json)["live_session_id"]
        samples = None
        if current and current.id == session_id and current.whistle.origin is not None:
            origin = current.whistle.origin
            samples = current.whistle.audio_between(origin + clip.start_sec, origin + clip.end_sec)
        if samples is not None:
            pcm = (samples.clip(-1, 1) * 32767).astype("<i2").tobytes()
        else:
            try:
                pcm = run_media_command([
                    find_executable("ffmpeg"), "-hide_banner", "-loglevel", "error", "-i", str(artifacts[0]),
                    "-map", "0:a:0", "-ac", "1", "-ar", str(PCM_RATE), "-f", "s16le", "pipe:1",
                ])
            except MediaError:
                logger.warning("No decodable audio for live clip %s", clip_id)
                pcm = b""
        path = None
        try:
            if pcm:
                path = safe_resolve(self.settings.data_dir, f"live_hard_negatives/{clip_id}.wav")
                buffer = BytesIO()
                with wave.open(buffer, "wb") as wav:
                    wav.setparams((1, 2, PCM_RATE, 0, "NONE", "not compressed"))
                    wav.writeframes(pcm)
                write_stream_atomic((buffer.getvalue(),), path)
            event.status = "dismissed"
            db.delete(clip)
            db.commit()
        except Exception:
            db.rollback()
            if path is not None:
                clip_service._discard_artifacts((path,))
            raise
        clip_service._discard_artifacts(artifacts)
        return LiveDismissOut(
            clip_id=clip_id, whistle_event_id=event.id, hard_negative_saved=path is not None,
            hard_negative_path=str(path) if path is not None else None,
        )

