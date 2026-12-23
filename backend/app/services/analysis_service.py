from dataclasses import asdict
import json
import logging

from fastapi import HTTPException
from sqlalchemy import func, select, text

import app.detectors as detector_plugins
from app.db.base import utc_now
from app.db.models import AnalysisRun, Clip, WhistleEvent
from app.detectors import MediaContext, build_manual_event, run_detection_pipeline
from app.schemas.analysis import AnalysisRunOut, WhistleEventOut
from app.services.maintenance_service import guard_clip_artifacts
from app.services.media_service import get_media, resolve_media_path
from app.services.pipeline_defaults_service import (
    load_defaults, resolve_detector, vlm_configured, vlm_options, weight_status,
)


logger = logging.getLogger(__name__)
DEFAULT_MERGE_PLAY_GAP_SEC = 3.5


def pipeline_phase(status, progress):
    if status != "running":
        return status
    if progress < 0.5:
        return "whistle"
    return "possession" if progress < 0.75 else "clipping"


def media_context(db, settings, media_id, *, require_file=True):
    media = get_media(db, media_id)
    path = resolve_media_path(settings, media, require_file=require_file)
    if media.media_type not in ("video", "audio") or not media.duration_sec or media.duration_sec <= 0:
        raise HTTPException(422, "素材必须有有效的音视频时长")
    return media, MediaContext(path, media.duration_sec, media.fps, media.has_audio)


def get_run(db, run_id):
    run = db.get(AnalysisRun, run_id)
    if run is None:
        raise HTTPException(404, "分析任务不存在")
    return run


def get_event(db, event_id, *, refresh=False):
    event = db.get(WhistleEvent, event_id, populate_existing=refresh)
    if event is None:
        raise HTTPException(404, "哨声事件不存在")
    return event


def event_output(db, event):
    fields = {column.name: getattr(event, column.name) for column in WhistleEvent.__table__.columns}
    fields["evidence"] = json.loads(fields.pop("evidence_json"))
    evidence = fields["evidence"]
    possession = evidence.get("possession_evidence") or evidence.get("raw_possession_evidence")
    if isinstance(possession, dict) and possession.get("team_timeline"):
        for key in ("team_timeline", "attacking_team", "boundary_reason"):
            if key in possession:
                evidence.setdefault(key, possession[key])
    fields["clip_id"] = db.scalar(select(Clip.id).where(Clip.whistle_event_id == event.id)
                                  .order_by(Clip.created_at.desc(), Clip.id.desc()).limit(1))
    return WhistleEventOut(**fields)


def list_runs(db, media_id):
    get_media(db, media_id)
    return {"items": db.scalars(select(AnalysisRun).where(AnalysisRun.media_id == media_id)
                               .order_by(AnalysisRun.created_at, AnalysisRun.id)).all()}


def list_events(db, media_id, run_id=None, status=None):
    get_media(db, media_id)
    query = select(WhistleEvent).where(WhistleEvent.media_id == media_id)
    if run_id is not None:
        run = get_run(db, run_id)
        if run.media_id != media_id:
            raise HTTPException(422, "分析任务不属于该素材")
        query = query.where(WhistleEvent.run_id == run_id)
    if status is not None:
        query = query.where(WhistleEvent.status == status)
    events = db.scalars(query.order_by(WhistleEvent.whistle_time_sec, WhistleEvent.created_at)).all()
    return {"items": [event_output(db, event) for event in events]}


def run_snapshot(db, run_id):
    run = get_run(db, run_id)
    options = json.loads(run.params_json)
    if options.get("operation") == "refine_boundaries":
        return refinement_snapshot(run, options)
    count = db.scalar(select(func.count()).select_from(WhistleEvent)
                      .where(WhistleEvent.run_id == run_id))
    result = {"status": run.status, "progress": run.progress,
              "message": run.error_message or run.status, "events_count": count}
    if options.get("auto_clip"):
        clips = db.scalar(select(func.count()).select_from(WhistleEvent)
                          .where(WhistleEvent.run_id == run_id, WhistleEvent.status == "clipped"))
        result.update(phase=pipeline_phase(run.status, run.progress), clips_count=clips)
    return result


BASELINE_SENSITIVITY = {
    "conservative": {"whistle_ratio_threshold": 0.68, "min_tonality": 0.52},
    "balanced": {"whistle_ratio_threshold": 0.55, "min_tonality": 0.42},
    "sensitive": {"whistle_ratio_threshold": 0.40, "min_tonality": 0.30},
}


def _whistle_options(options, name, sensitivity):
    reserved = {"pre_roll_sec", "post_roll_sec", "whistle_params", "possession_params", "merge_play_gap_sec"}
    explicit = options.get("whistle_params", {
        key: value for key, value in options.items() if key not in reserved
    })
    thresholds = {}
    if sensitivity and name in ("onnx_frame_mn10", "onnx_ced_tiny", "hybrid_whistle"):
        detector = detector_plugins.default_registry.get(name, "whistle")
        thresholds = detector.sensitivity_params(sensitivity, explicit)
    elif name == "baseline_narrowband":
        thresholds = BASELINE_SENSITIVITY.get(sensitivity, {})
    flat_overrides = {key: options[key] for key in thresholds if key in options}
    return thresholds | flat_overrides | explicit


def submit_analysis(db, settings, runner, session_factory, media_id, payload):
    _, ctx = media_context(db, settings, media_id)
    weights = weight_status()
    whistle = resolve_detector(payload.whistle_detector, "whistle", weights)
    possession = (resolve_detector(payload.possession_detector, "possession", weights)
                  if payload.possession_detector is not None else None)
    persisted = payload.model_copy(update={"whistle_detector": whistle.info.name,
                                           "possession_detector": possession.info.name if possession else None})
    run = AnalysisRun(media_id=media_id, run_type=payload.run_type,
                      detector_name=whistle.info.name, detector_version=whistle.info.version,
                      params_json=persisted.model_dump_json(
                          exclude={"sensitivity"} if payload.sensitivity is None else None,
                      ), status="queued", progress=0.0)
    return enqueue(db, runner, run, execute_analysis, session_factory, settings,
                   ctx, whistle, possession, dict(payload.params), payload.auto_clip, payload.sensitivity)


def enqueue(db, runner, run, worker, session_factory, settings, *args):
    db.add(run)
    db.commit()
    result = AnalysisRunOut.model_validate(run)
    try:
        runner.submit(run.id, worker, session_factory, settings, runner, run.id, *args)
    except RuntimeError as error:
        run.status = "failed"
        run.error_message = str(error)
        run.finished_at = utc_now()
        db.commit()
        raise HTTPException(503, "后台执行器正在关闭") from error
    return result


def event_fields(event):
    fields = asdict(event)
    fields["end_source"] = getattr(event, "end_source", "fallback")
    fields["evidence_json"] = json.dumps(fields.pop("evidence"), ensure_ascii=False, allow_nan=False)
    return fields


def _merge_whistles(events, gap):
    ordered = sorted(events, key=lambda event: event.whistle_time_sec)
    if not gap or not ordered:
        return ordered
    merged = [ordered[0]]
    previous = ordered[0].whistle_time_sec
    for event in ordered[1:]:
        time = event.whistle_time_sec
        if time - previous <= gap:
            first = merged[-1]
            first.evidence.setdefault("merged_whistles", [first.whistle_time_sec]).append(time)
            if event.suggested_start_sec < first.suggested_start_sec:
                first.suggested_start_sec, first.start_source = event.suggested_start_sec, event.start_source
            if event.suggested_end_sec > first.suggested_end_sec:
                first.suggested_end_sec, first.end_source = event.suggested_end_sec, event.end_source
                first.end_offset_sec = event.suggested_end_sec - first.whistle_time_sec
        else:
            merged.append(event)
        previous = time
    return merged


def execute_analysis(session_factory, settings, runner, run_id, ctx, whistle, possession, options,
                     auto_clip=False, sensitivity=None):
    events_count = clips_count = 0

    def publish(status, value, message):
        snapshot = {"status": status, "progress": value, "message": message, "events_count": events_count}
        if auto_clip:
            snapshot.update(phase=pipeline_phase(status, value), clips_count=clips_count)
        runner.publish(run_id, snapshot)

    try:
        with session_factory.begin() as db:
            run = get_run(db, run_id)
            run.status = "running"
            run.started_at = utc_now()

        def progress(value, message):
            with session_factory.begin() as db:
                run = get_run(db, run_id)
                run.progress = max(run.progress, min(1.0, max(0.0, value)))
                current = run.progress
            publish("running", current, message)

        def detection_progress(value, message):
            if auto_clip:
                # The detector pipeline assigns its first 70% to whistle detection.
                value = (0.5 * value / 0.7 if value < 0.7
                         else 0.5 + 0.24 * (value - 0.7) / 0.3)
            progress(value, message)

        whistle_params = _whistle_options(options, whistle.info.name, sensitivity)
        events = run_detection_pipeline(
            ctx, whistle, possession,
            pre_roll_sec=options.get("pre_roll_sec", settings.default_pre_roll_sec),
            post_roll_sec=options.get("post_roll_sec", settings.default_post_roll_sec),
            whistle_params=whistle_params, possession_params=options.get("possession_params"),
            on_progress=detection_progress,
        )
        events = _merge_whistles(events, options.get("merge_play_gap_sec", DEFAULT_MERGE_PLAY_GAP_SEC))
        with session_factory.begin() as db:
            run = get_run(db, run_id)
            media_id = run.media_id
            rows = []
            for event in events:
                rows.append(WhistleEvent(run_id=run_id, media_id=media_id,
                                         source="auto", status="pending", **event_fields(event)))
            db.add_all(rows)
            db.flush()
            event_ids = [row.id for row in rows]
        events_count = len(event_ids)
        if auto_clip:
            from app.schemas.clip import ClipCreateIn
            from app.services import clip_service

            progress(0.75, f"clipping 0/{events_count}")
            for index, event_id in enumerate(event_ids, 1):
                try:
                    with session_factory() as db:
                        event = get_event(db, event_id)
                        media = get_media(db, media_id)
                        clip_service.create_clip(db, settings, ClipCreateIn(
                            match_id=media.match_id, media_id=media_id, whistle_event_id=event_id,
                            title=f"自动复盘 {index}", start_sec=event.suggested_start_sec,
                            end_sec=event.suggested_end_sec,
                        ))
                    clips_count += 1
                except Exception:
                    logger.exception("Auto clip failed for analysis %s event %s", run_id, event_id)
                progress(0.75 + 0.24 * index / events_count, f"clipping {index}/{events_count}")
        with session_factory.begin() as db:
            run = get_run(db, run_id)
            run.status = "completed"
            run.progress = 1.0
            run.finished_at = utc_now()
        publish("completed", 1.0, "Auto clipping complete" if auto_clip else "Detection complete")
    except Exception as error:
        with session_factory.begin() as db:
            run = db.get(AnalysisRun, run_id)
            current = run.progress if run is not None else 0.0
            if run is not None:
                run.status = "failed"
                run.error_message = str(error)
                run.finished_at = utc_now()
        publish("failed", current, str(error))


def validate_window(start, end, duration):
    if not 0 <= start < end <= duration:
        raise HTTPException(422, "起止时间必须满足 0 <= start < end <= 素材时长")


def create_manual_event(db, settings, media_id, payload):
    _, ctx = media_context(db, settings, media_id, require_file=False)
    if payload.whistle_time_sec > ctx.duration_sec:
        raise HTTPException(422, "哨声时间超出素材时长")
    offset = (payload.end_offset_sec if payload.end_offset_sec is not None
              else settings.default_post_roll_sec)
    event = build_manual_event(payload.whistle_time_sec, ctx.duration_sec,
                               settings.default_pre_roll_sec, offset)
    if payload.suggested_start_sec is not None:
        event.suggested_start_sec = payload.suggested_start_sec
    if payload.suggested_end_sec is not None:
        event.suggested_end_sec = payload.suggested_end_sec
    validate_window(event.suggested_start_sec, event.suggested_end_sec, ctx.duration_sec)
    fields = event_fields(event)
    fields["start_source"] = "manual"
    if payload.suggested_end_sec is not None:
        fields["end_source"] = "manual"
    row = WhistleEvent(media_id=media_id, source="manual", run_id=None, status="pending", **fields)
    db.add(row)
    db.flush()
    return event_output(db, row)


@guard_clip_artifacts
def update_event(db, settings, event_id, payload):
    event = get_event(db, event_id)
    _, ctx = media_context(db, settings, event.media_id, require_file=False)
    updates = payload.model_dump(exclude_unset=True)
    validate_window(updates.get("suggested_start_sec", event.suggested_start_sec),
                    updates.get("suggested_end_sec", event.suggested_end_sec), ctx.duration_sec)
    if {"suggested_start_sec", "suggested_end_sec"} & updates.keys():
        evidence = json.loads(event.evidence_json)
        if "suggested_start_sec" in updates:
            evidence.setdefault("original_start", {"suggested_start_sec": event.suggested_start_sec,
                                                    "start_source": event.start_source})
            event.start_source = "manual"
        if "suggested_end_sec" in updates:
            evidence.setdefault("original_end", {"suggested_end_sec": event.suggested_end_sec,
                                                  "end_source": event.end_source})
            event.end_source = "manual"
        event.evidence_json = json.dumps(evidence, ensure_ascii=False, allow_nan=False)
    for name, value in updates.items():
        setattr(event, name, value)
    if updates.get("status") == "dismissed":
        _dismiss_events(db, settings, [event])
    db.flush()
    return event_output(db, event)


def _dismiss_events(db, settings, events):
    from app.services import clip_service

    clip_count, paths = clip_service.remove_event_clips(db, settings, [event.id for event in events])
    for event in events:
        event.status = "dismissed"
    db.commit()
    clip_service._discard_artifacts(paths)
    return clip_count


@guard_clip_artifacts
def batch_dismiss(db, settings, event_ids):
    ids = list(dict.fromkeys(event_ids))
    indexed = {event.id: event for event in db.scalars(select(WhistleEvent).where(WhistleEvent.id.in_(ids)))}
    found = [event_id for event_id in ids if event_id in indexed]
    count = _dismiss_events(db, settings, [indexed[event_id] for event_id in found])
    return {"dismissed_count": len(found), "deleted_clips_count": count,
            "event_ids": found, "missing_ids": [event_id for event_id in ids if event_id not in indexed]}


def targeted_search(db, settings, media_id, payload):
    _, ctx = media_context(db, settings, media_id)
    defaults = load_defaults(settings)
    whistle = resolve_detector(
        defaults.whistle_detector if payload.whistle_detector == "auto" else payload.whistle_detector,
        "whistle", weight_status(),
    )
    labeled = []
    for window in payload.windows:
        radius = window.radius_sec if window.radius_sec is not None else defaults.targeted_window_radius_sec
        start = max(0.0, window.center_sec - radius)
        end = min(ctx.duration_sec, window.center_sec + radius)
        if start < end:
            labeled.append((start, end, window.center_sec, window.label))
    if not labeled:
        raise HTTPException(422, "搜索窗口与素材时间范围没有交集")
    windows = []
    for start, end, _, _ in sorted(labeled):
        if windows and start <= windows[-1][1]:
            windows[-1] = (windows[-1][0], max(end, windows[-1][1]))
        else:
            windows.append((start, end))
    localized = "search_windows" in whistle.info.default_params
    options = _whistle_options(payload.params, whistle.info.name, payload.sensitivity)
    # The endpoint owns the search window, including for detectors that scan the full source.
    options.pop("search_windows", None)
    if localized:
        options["search_windows"] = windows
    now = utc_now()
    try:
        candidates = whistle.detect(ctx, options or None)
    except (OSError, RuntimeError, ValueError) as error:
        raise HTTPException(422, "定向哨声检测失败，请检查素材及检测器") from error
    metadata = {"operation": "targeted_whistle_search", "searched_windows": windows,
                "windows": [window.model_dump() for window in payload.windows], "localized": localized}
    if payload.sensitivity is not None:
        metadata["sensitivity"] = payload.sensitivity
    if payload.params:
        metadata["params"] = payload.params
    run = AnalysisRun(
        media_id=media_id, run_type="whistle", detector_name=whistle.info.name,
        detector_version=whistle.info.version, status="completed", progress=1,
        started_at=now, finished_at=utc_now(),
        params_json=json.dumps(metadata, ensure_ascii=False),
    )
    db.add(run)
    db.flush()
    events = []
    for candidate in sorted(candidates, key=lambda hit: hit.whistle_time_sec):
        time = candidate.whistle_time_sec
        matches = [item for item in labeled if item[0] <= time < item[1]]
        if not matches:
            continue
        event = build_manual_event(time, ctx.duration_sec, defaults.pre_roll_sec, defaults.post_roll_sec)
        event.confidence = candidate.confidence
        event.evidence.update(candidate.evidence, whistle_duration_sec=candidate.duration_sec,
                              peak_freq_hz=candidate.peak_freq_hz,
                              memory_label=min(matches, key=lambda item: abs(time - item[2]))[3])
        events.append(event)
    events = _merge_whistles(events, payload.params.get("merge_play_gap_sec", DEFAULT_MERGE_PLAY_GAP_SEC))
    rows = [WhistleEvent(run_id=run.id, media_id=media_id, source="auto",
                         status="pending", **event_fields(event)) for event in events]
    db.add_all(rows)
    db.flush()
    return {"run": run, "searched_windows": windows, "items": [event_output(db, row) for row in rows]}


def submit_refinement(db, settings, runner, session_factory, media_id, payload):
    _, ctx = media_context(db, settings, media_id)
    ids = list(dict.fromkeys(payload.event_ids))
    actual = set(db.scalars(select(WhistleEvent.id).where(
        WhistleEvent.id.in_(ids), WhistleEvent.media_id == media_id,
    )))
    if actual != set(ids):
        raise HTTPException(422, "所选哨声必须全部存在且属于当前素材")
    defaults = load_defaults(settings)
    weights = weight_status()
    possession_name = defaults.possession_detector if payload.possession_detector == "auto" else payload.possession_detector
    end_name = defaults.reporting_end_detector if payload.reporting_end_detector == "auto" else payload.reporting_end_detector
    if payload.use_vlm:
        possession_name, end_name = "vlm_possession_start", "vlm_reporting_end"
    needs_vlm = possession_name == "vlm_possession_start" or end_name == "vlm_reporting_end"
    if needs_vlm and not vlm_configured(defaults):
        raise HTTPException(422, "VLM 未配置，请设置环境密钥、端点和模型")
    possession = resolve_detector(possession_name, "possession", weights)
    reporting = resolve_detector(end_name, "reporting_end", weights)
    options = payload.model_dump()
    options.update(
        operation="refine_boundaries", event_ids=ids, possession_detector=possession.info.name,
        reporting_end_detector=reporting.info.name, processed_count=0, clips_count=0,
        failed_count=0, phase="queued",
        pre_roll_sec=defaults.pre_roll_sec if payload.pre_roll_sec is None else payload.pre_roll_sec,
        post_roll_sec=defaults.post_roll_sec if payload.post_roll_sec is None else payload.post_roll_sec,
    )
    run = AnalysisRun(
        media_id=media_id, run_type="full", detector_name=reporting.info.name,
        detector_version=reporting.info.version, status="queued", progress=0,
        params_json=json.dumps(options, ensure_ascii=False),
    )
    return enqueue(db, runner, run, execute_refinement, session_factory, settings,
                   ctx, possession, reporting, options, vlm_options(defaults) if needs_vlm else {})


def refinement_snapshot(run, options):
    return {"status": run.status, "progress": run.progress,
            "message": run.error_message or options.get("message", run.status),
            "events_count": options["processed_count"], "total_events": len(options["event_ids"]),
            "clips_count": options["clips_count"], "failed_count": options["failed_count"],
            "phase": options["phase"]}


def _attempt(detector, ctx, time, params):
    try:
        return detector.detect(ctx, time, params)
    except (OSError, RuntimeError, ValueError):
        return None


def _detect_boundaries(ctx, time, possession, reporting, options, vision):
    start_params = dict(vision) if possession.info.name == "vlm_possession_start" else {}
    end_params = dict(vision) if reporting.info.name == "vlm_reporting_end" else {}
    end_params["post_roll_sec"] = options["post_roll_sec"]
    if options["table_zone"] is not None:
        end_params["table_zone"] = options["table_zone"]
    combined = getattr(detector_plugins, "detect_boundaries_with_vlm", None)
    if vision and start_params and reporting.info.name == "vlm_reporting_end" and combined:
        try:
            return combined(ctx, time, end_params)
        except (OSError, RuntimeError, ValueError):
            return None, None
    return _attempt(possession, ctx, time, start_params), _attempt(reporting, ctx, time, end_params)


def _valid_time(value, minimum, maximum, *, start):
    return (type(value) in (int, float) and
            (minimum <= value < maximum if start else minimum < value <= maximum))


def _update_boundaries(event, ctx, options, start, end):
    time = event.whistle_time_sec
    evidence = json.loads(event.evidence_json)
    evidence.setdefault("original_start", {"suggested_start_sec": event.suggested_start_sec,
                                            "start_source": event.start_source})
    evidence.setdefault("original_end", {"suggested_end_sec": event.suggested_end_sec,
                                          "end_source": event.end_source})
    for key in ("team_timeline", "attacking_team", "boundary_reason", "raw_possession_evidence"):
        evidence.pop(key, None)
    good_start = (start and start.start_source == "ai_possession"
                  and _valid_time(start.suggested_start_sec, 0, time, start=True))
    good_end = (end and end.end_source in ("ai_reporting", "vlm_reporting")
                and _valid_time(end.suggested_end_sec, time, ctx.duration_sec, start=False))
    event.suggested_start_sec = start.suggested_start_sec if good_start else max(0., time - options["pre_roll_sec"])
    event.suggested_end_sec = end.suggested_end_sec if good_end else min(ctx.duration_sec, time + options["post_roll_sec"])
    event.start_source = "ai_possession" if good_start else "fallback"
    event.end_source = end.end_source if good_end else "fallback"
    event.end_offset_sec = event.suggested_end_sec - time
    start_evidence, end_evidence = (start.evidence if start else {}), (end.evidence if end else {})
    evidence.update(
        possession_evidence=start_evidence, reporting_end_evidence=end_evidence,
        possession_confidence=start.confidence if good_start else None,
        reporting_end_confidence=end.confidence if good_end else None,
        possession_reason=(start_evidence.get("possession_reason") or start_evidence.get("boundary_reason")
                           or start_evidence.get("selected_rule") or
                           ("检测到进攻起点" if good_start else "未取得明确进攻起点，使用前滚窗口")),
        reporting_end_reason=(end_evidence.get("reporting_end_reason") or end_evidence.get("selected_rule")
                              or ("检测到报号结束" if good_end else "未取得明确终点，使用后滚窗口")),
    )
    event.evidence_json = json.dumps(evidence, ensure_ascii=False, allow_nan=False)


def _boundary_state(event):
    return (event.suggested_start_sec, event.suggested_end_sec, event.start_source,
            event.end_source, event.evidence_json)


def execute_refinement(session_factory, settings, runner, run_id, ctx, possession, reporting, options, vision):
    from app.schemas.clip import ClipCreateIn
    from app.services import clip_service

    total = len(options["event_ids"])

    def publish(status, phase, progress, message):
        options.update(phase=phase, message=message)
        with session_factory.begin() as db:
            run = get_run(db, run_id)
            run.status, run.progress = status, max(run.progress, progress)
            run.started_at = run.started_at or utc_now()
            if status in ("completed", "failed"):
                run.finished_at = utc_now()
                if status == "failed":
                    run.error_message = message
            run.params_json = json.dumps(options, ensure_ascii=False)
            snapshot = refinement_snapshot(run, options)
        runner.publish(run_id, snapshot)

    try:
        for index, event_id in enumerate(options["event_ids"]):
            publish("running", "possession", index / total, f"双向定界 {index + 1}/{total}")
            with session_factory() as db:
                run = get_run(db, run_id)
                event = db.get(WhistleEvent, event_id)
                media_id = run.media_id
                if event is not None and event.media_id == media_id:
                    time, before = event.whistle_time_sec, _boundary_state(event)
                else:
                    time = None
            if time is None:
                options["failed_count"] += 1
                continue
            start, end = _detect_boundaries(ctx, time, possession, reporting, options, vision)
            with session_factory.begin() as db:
                # Recheck the captured boundary and write under the same SQLite reservation.
                db.execute(text("BEGIN IMMEDIATE"))
                event = db.get(WhistleEvent, event_id)
                if event is None or event.media_id != media_id or _boundary_state(event) != before:
                    options["failed_count"] += 1
                    continue
                _update_boundaries(event, ctx, options, start, end)
                updated = _boundary_state(event)
            options["processed_count"] += 1
            if options["auto_clip"]:
                publish("running", "clipping", (index + .5) / total, f"截取片段 {index + 1}/{total}")
                try:
                    with session_factory() as db:
                        media = get_media(db, media_id)
                        event = get_event(db, event_id)
                        if _boundary_state(event) != updated:
                            options["failed_count"] += 1
                            continue
                        clip_service.create_clip(db, settings, ClipCreateIn(
                            match_id=media.match_id, media_id=media_id, whistle_event_id=event.id,
                            title=f"定向复盘 {index + 1}", start_sec=event.suggested_start_sec,
                            end_sec=event.suggested_end_sec,
                        ))
                    options["clips_count"] += 1
                except Exception:
                    logger.exception("Refinement clip failed for %s", event_id)
                    options["failed_count"] += 1
        failures = options["failed_count"]
        publish("completed", "completed", 1., f"定界完成，{failures} 项未完成" if failures else "定界完成")
    except Exception:
        logger.error("Refinement failed for analysis %s", run_id)
        publish("failed", "failed", options["processed_count"] / total, "双向定界任务未能完成")
