import base64
import json
import math
import struct

from fastapi import HTTPException

from app.db.models import MediaFile, WhistleEvent
from app.media.ffmpeg_utils import MediaError, find_executable, run_media_command
from app.services.media_service import resolve_media_path

from .fiba_rag import FibaRuleRag


def _result(summary, **data):
    return dict(ok=True, data=data, summary=summary, error_code=None, error_message=None)


def _invalid(message):
    return dict(ok=False, data={}, summary=message, error_code="INVALID_ARGS", error_message=message)


def _number(value):
    return type(value) in (int, float) and 0 <= value < math.inf


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _video(media_id, db, settings):
    if db is None or settings is None:
        return None
    media = db.get(MediaFile, media_id)
    if not media or media.media_type != "video":
        return None
    try:
        return resolve_media_path(settings, media), media
    except (HTTPException, OSError):
        return None


def _decode_error():
    message = "无法从视频读取有效帧，请检查时间区间、裁剪框及 FFmpeg"
    return dict(ok=False, data={}, summary=message, error_code="FFMPEG_ERROR", error_message=message)


def _jpegs(command, filters, limit):
    output = run_media_command(command + [
        "-vf", filters, "-frames:v", str(limit), "-fps_mode", "passthrough",
        "-c:v", "mjpeg", "-q:v", "6", "-f", "image2pipe", "pipe:1",
    ])
    parts = output.split(b"\xff\xd9")
    if parts[-1] or len(parts) != limit + 1:
        raise MediaError("Incomplete JPEG output")
    for part in parts[:-1]:
        # FFmpeg's baseline MJPEG encoder stores height and width in SOF0.
        marker = part.find(b"\xff\xc0")
        if not part.startswith(b"\xff\xd8") or marker < 0 or marker + 9 > len(part):
            raise MediaError("Invalid JPEG header")
        height, width = struct.unpack_from(">HH", part, marker + 5)
        jpeg = part + b"\xff\xd9"
        yield width, height, len(jpeg), "data:image/jpeg;base64," + base64.b64encode(jpeg).decode("ascii")


def _sample_video(path, start, end, fps, count):
    command = [find_executable("ffmpeg"), "-v", "error", "-ss", str(start), "-i", str(path),
               "-t", str(end - start), "-an"]
    sampling = f"trim=duration={end - start},fps={fps}:start_time=0:round=up"
    raw = run_media_command(command + ["-vf", sampling + ",scale=64:36", "-frames:v", str(count),
                                       "-pix_fmt", "gray", "-f", "rawvideo", "pipe:1"])
    size = 64 * 36
    if not raw or len(raw) % size:
        raise MediaError("Incomplete gray frames")
    frames = []
    previous = None
    for i, offset in enumerate(range(0, len(raw), size)):
        gray = raw[offset:offset + size]
        score = 0.0 if previous is None else sum(abs(a - b) for a, b in zip(gray, previous)) / (255 * size)
        frames.append(dict(frame_index=i, timestamp_sec=round(start + i / fps, 6),
                           motion_score=round(score, 6), source="ffmpeg"))
        previous = gray

    limit = min(8, len(frames))
    indices = [round(i * (len(frames) - 1) / max(1, limit - 1)) for i in range(limit)]
    select = "+".join(f"eq(n,{i})" for i in indices)
    images = []
    for index, (width, height, length, url) in zip(
            indices, _jpegs(command, f"{sampling},select='{select}',scale=320:-2", limit)):
        frames[index].update(width=width, height=height, jpeg_bytes=length)
        images.append(url)
    return _result(f"实拍采样 {len(frames)} 帧，{fps} fps", source="ffmpeg", frames=frames,
                   jpeg_bytes=sum(f.get("jpeg_bytes", 0) for f in frames), image_data_urls=images)


def sample_frames(media_id: str, start_sec: float, end_sec: float, fps: float = 1.0,
                  *, db=None, settings=None) -> dict:
    if not (_text(media_id) and _number(start_sec) and _number(end_sec) and start_sec < end_sec
            and _number(fps) and .1 <= fps <= 10):
        return _invalid("需提供媒体、有效非负时间区间和 0.1 至 10 fps 采样率")
    # Bound allocation for untrusted tool calls.
    if end_sec > 1e12 or (end_sec - start_sec) * fps > 10000:
        return _invalid("采样范围过大，单次最多 10000 帧")
    count = math.ceil(round((end_sec - start_sec) * fps, 9)) or 1
    video = _video(media_id, db, settings)
    if video:
        try:
            return _sample_video(video[0], start_sec, end_sec, fps, count)
        except MediaError:
            return _decode_error()
    frames = [
        dict(frame_index=i, timestamp_sec=round(start_sec + i / fps, 6),
             motion_score=round(1 - abs((2 * i + 1) / count - 1), 3), caption_hint="离线模拟帧")
        for i in range(count)
    ]
    return _result(f"离线模拟采样 {count} 帧，{fps} fps", frames=frames, source="mock")


def zoom_contact_region(media_id: str, time_sec: float, bbox: list[float], *, db=None, settings=None) -> dict:
    if not (_text(media_id) and _number(time_sec) and isinstance(bbox, list) and len(bbox) == 4
            and all(_number(v) for v in bbox) and bbox[0] < bbox[2] <= 1 and bbox[1] < bbox[3] <= 1):
        return _invalid("需提供媒体、非负时间和归一化接触框 [x1,y1,x2,y2]")
    video = _video(media_id, db, settings)
    if video:
        path, media = video
        if media.duration_sec:
            # Seeking exactly to EOF produces no frame.
            time_sec = min(time_sec, max(0, media.duration_sec - 1 / (media.fps or 30)))
        x, y, right, bottom = bbox
        filters = (f"crop='max(2,iw*{right - x:.12f})':'max(2,ih*{bottom - y:.12f})':iw*{x:.12f}:ih*{y:.12f},"
                   "scale='min(480,iw)':-2")
        try:
            command = [find_executable("ffmpeg"), "-v", "error", "-ss", str(time_sec), "-i", str(path), "-an"]
            width, height, length, url = next(_jpegs(command, filters, 1))
        except MediaError:
            return _decode_error()
        return _result(f"实拍裁剪 {time_sec}s 接触区 {bbox}", media_id=media_id, time_sec=time_sec,
                       bbox=bbox, source="ffmpeg", crop_width=width, crop_height=height,
                       jpeg_bytes=length, image_data_urls=[url])
    return _result(f"聚焦 {time_sec}s 接触区 {bbox}（模拟裁剪）", media_id=media_id,
                   time_sec=time_sec, bbox=bbox, width_ratio=bbox[2] - bbox[0],
                   height_ratio=bbox[3] - bbox[1], source="mock")


def get_whistle_acoustic_meta(event_id: str | None, *, db=None, fallback_whistle_sec: float | None = None) -> dict:
    if event_id is not None and not _text(event_id):
        return _invalid("事件编号须为非空字符串或 null")
    if fallback_whistle_sec is not None and not _number(fallback_whistle_sec):
        return _invalid("哨声时间须为非负有限数")
    event = db.get(WhistleEvent, event_id) if db is not None and event_id else None
    if event:
        try:
            evidence = json.loads(event.evidence_json)
        except (TypeError, ValueError):
            evidence = {}
        data = dict(source="db", whistle_time_sec=event.whistle_time_sec, confidence=event.confidence,
                    start_source=event.start_source, end_source=event.end_source, evidence=evidence)
    else:
        data = dict(source="fallback", whistle_time_sec=fallback_whistle_sec or 0.0, confidence=0.0,
                    start_source="fallback", end_source="fallback", evidence={})
    return _result(f"哨声 {data['whistle_time_sec']}s，置信度 {data['confidence']}（{data['source']}）", **data)


def search_fiba_rules(query: str, top_k: int = 3, *, rag: FibaRuleRag | None = None) -> dict:
    if not _text(query) or type(top_k) is not int or top_k < 0:
        return _invalid("需提供非空查询和非负整数 top_k")
    rules = (rag or FibaRuleRag()).search(query, top_k)
    return _result("命中条款：" + "、".join(r["rule_id"] for r in rules) if rules else "未命中条款",
                   rules=rules)
