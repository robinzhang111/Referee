import json
import math

from app.db.models import WhistleEvent

from .fiba_rag import FibaRuleRag


def _result(summary, **data):
    return dict(ok=True, data=data, summary=summary, error_code=None, error_message=None)


def _invalid(message):
    return dict(ok=False, data={}, summary=message, error_code="INVALID_ARGS", error_message=message)


def _number(value):
    return type(value) in (int, float) and 0 <= value < math.inf


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def sample_frames(media_id: str, start_sec: float, end_sec: float, fps: float = 1.0,
                  *, db=None, settings=None) -> dict:
    if not (_text(media_id) and _number(start_sec) and _number(end_sec) and start_sec < end_sec
            and _number(fps) and .1 <= fps <= 10):
        return _invalid("需提供媒体、有效非负时间区间和 0.1 至 10 fps 采样率")
    # Bound allocation for untrusted tool calls.
    if end_sec > 1e12 or (end_sec - start_sec) * fps > 10000:
        return _invalid("采样范围过大，单次最多 10000 帧")
    count = math.ceil(round((end_sec - start_sec) * fps, 9)) or 1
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
