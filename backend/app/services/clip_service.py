from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
from pathlib import PurePosixPath
import re

from fastapi import HTTPException
from sqlalchemy import delete, select

from app.db.base import new_id
from app.db.models import Clip, ClipKeyframe
from app.media import MediaError, cut_clip, extract_thumbnail, write_stream_atomic
from app.schemas.clip import ClipCreateIn, ClipKeyframeOut, ClipOut, ClipRecutOut, ClipWithReviewOut
from app.services.analysis_service import get_event, media_context, validate_window
from app.services.maintenance_service import guard_clip_artifacts
from app.media.storage import directory_names, next_sequence
from app.services.match_service import ensure_storage_folder, get_match, match_prefix
from app.services.media_service import file_path


logger = logging.getLogger(__name__)
KEYFRAME_MAX_BYTES = 10 * 1024 * 1024
KEYFRAME_IMAGE_TYPES = {".png": "image/png", ".jpg": "image/jpeg"}
RECUT_SUFFIX = re.compile(r"_r[0-9a-f]{12}$")


def _encode_files(source, video, thumbnail, start, end):
    artifact = cut_clip(source, video, start, end)
    extract_thumbnail(source, thumbnail, (start + end) / 2)
    return artifact.sha256


def clip_filename(relative):
    path = PurePosixPath(relative)
    return RECUT_SUFFIX.sub("", path.stem) + path.suffix


def _clip_paths(db, settings, match, clip_id, reserved=()):
    folder = ensure_storage_folder(db, settings, match)
    directory = f"{folder}/片段"
    prefix = match_prefix(match) + "_片段"
    names = directory_names(file_path(settings, directory))
    names.extend(PurePosixPath(relative).name for relative in db.scalars(
        select(Clip.relative_path).where(Clip.match_id == match.id),
    ))
    names.extend(PurePosixPath(relative).name for relative in reserved)
    index = next_sequence((clip_filename(name).rsplit("_片段", 1)[-1] for name in names if "_片段" in name),
                          "", file_extensions=True)
    return f"{directory}/{prefix}{index:03d}.mp4", f"{folder}/.cache/{clip_id}.jpg"


def _save_clip(db, payload, event, clip_id, relatives, digest):
    clip = Clip(id=clip_id, **payload.model_dump(), relative_path=relatives[0],
                thumbnail_path=relatives[1], sha256=digest, status="ready")
    db.add(clip)
    if event is not None:
        event.status = "clipped"
    db.flush()
    result = output(clip)
    db.commit()
    return result


def get_clip(db, clip_id):
    clip = db.get(Clip, clip_id)
    if clip is None:
        raise HTTPException(404, "片段不存在")
    return clip


def output(clip, *, with_review=False, review=None):
    fields = {name: getattr(clip, name) for name in (
        "id", "match_id", "media_id", "whistle_event_id", "title", "start_sec", "end_sec",
        "status", "created_at",
    )}
    fields["filename"] = clip_filename(clip.relative_path)
    fields["download_url"] = f"/api/clips/{clip.id}/download"
    query = f"?v={clip.sha256}"
    fields["stream_url"] = f"/api/clips/{clip.id}/stream{query}"
    fields["thumbnail_url"] = f"/api/clips/{clip.id}/thumbnail{query}"
    return ClipWithReviewOut(**fields, review=review.model_dump() if review else None) if with_review else ClipOut(**fields)


def list_clips(db, match_id):
    from app.services.review_service import outputs_for_clips

    get_match(db, match_id)
    clips = db.scalars(select(Clip).where(Clip.match_id == match_id)
                       .order_by(Clip.created_at, Clip.id)).all()
    reviews = outputs_for_clips(db, [clip.id for clip in clips])
    return {"items": [output(clip, with_review=True, review=reviews.get(clip.id)) for clip in clips]}


def keyframe_rows(db, clip_ids):
    return db.scalars(select(ClipKeyframe).where(ClipKeyframe.clip_id.in_(clip_ids))
                      .order_by(ClipKeyframe.frame_sec, ClipKeyframe.created_at, ClipKeyframe.id))


def _keyframe_output(row):
    return ClipKeyframeOut(id=row.id, clip_id=row.clip_id, frame_sec=row.frame_sec,
                           caption=row.caption, created_at=row.created_at,
                           image_url=f"/api/clips/{row.clip_id}/keyframes/{row.id}/image")


def list_keyframes(db, clip_id):
    get_clip(db, clip_id)
    return {"items": [_keyframe_output(row) for row in keyframe_rows(db, [clip_id])]}


@guard_clip_artifacts
def create_keyframe(db, settings, clip_id, frame_sec, caption, image):
    clip = get_clip(db, clip_id)
    data = image.read(KEYFRAME_MAX_BYTES + 1)
    if len(data) > KEYFRAME_MAX_BYTES:
        raise HTTPException(422, "关键帧图片不能超过 10 MiB")
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        suffix = ".png"
    elif data.startswith(b"\xff\xd8\xff"):
        suffix = ".jpg"
    else:
        raise HTTPException(422, "关键帧须为非空 PNG 或 JPEG 图片")
    keyframe_id = new_id()
    folder = ensure_storage_folder(db, settings, get_match(db, clip.match_id))
    directory = f"{folder}/关键帧"
    prefix = f"{PurePosixPath(clip_filename(clip.relative_path)).stem}_关键帧"
    names = directory_names(file_path(settings, directory))
    names.extend(PurePosixPath(row.relative_path).name for row in keyframe_rows(db, [clip_id]))
    index = next_sequence(names, prefix, file_extensions=True)
    relative = f"{directory}/{prefix}{index:02d}{suffix}"
    path = file_path(settings, relative)
    row = ClipKeyframe(id=keyframe_id, clip_id=clip_id, frame_sec=frame_sec,
                       caption=caption, relative_path=relative)
    db.add(row)
    # Reserve the row under SQLite's write lock while publishing its image.
    db.flush()
    result = _keyframe_output(row)
    try:
        write_stream_atomic((data,), path)
        db.commit()
    except Exception:
        db.rollback()
        _discard_artifacts((path,))
        raise
    return result


def _get_keyframe(db, clip_id, keyframe_id):
    row = db.get(ClipKeyframe, keyframe_id)
    if row is None or row.clip_id != clip_id:
        raise HTTPException(404, "关键帧不存在")
    return row


def keyframe_image(db, settings, clip_id, keyframe_id):
    path = file_path(settings, _get_keyframe(db, clip_id, keyframe_id).relative_path)
    media_type = KEYFRAME_IMAGE_TYPES.get(path.suffix)
    if media_type is None or not path.is_file():
        raise HTTPException(404, "关键帧图片不存在")
    return path, media_type


@guard_clip_artifacts
def delete_keyframe(db, settings, clip_id, keyframe_id):
    row = _get_keyframe(db, clip_id, keyframe_id)
    path = file_path(settings, row.relative_path)
    db.delete(row)
    db.commit()
    path.unlink(missing_ok=True)


@guard_clip_artifacts
def create_clip(db, settings, payload):
    match = get_match(db, payload.match_id)
    media, ctx = media_context(db, settings, payload.media_id)
    if media.match_id != payload.match_id:
        raise HTTPException(422, "素材不属于该比赛")
    validate_window(payload.start_sec, payload.end_sec, ctx.duration_sec)
    event = get_event(db, payload.whistle_event_id, refresh=True) if payload.whistle_event_id else None
    if event is not None and event.media_id != media.id:
        raise HTTPException(422, "哨声事件不属于该素材")
    if event is not None and event.status == "dismissed":
        raise HTTPException(422, "已标记为误报的哨声不能截片")
    clip_id = new_id()
    relatives = _clip_paths(db, settings, match, clip_id)
    video, thumbnail = (file_path(settings, relative) for relative in relatives)
    try:
        result = _save_clip(db, payload, event, clip_id, relatives,
                            _encode_files(ctx.media_path, video, thumbnail, payload.start_sec, payload.end_sec))
    except Exception as error:
        db.rollback()
        video.unlink(missing_ok=True)
        thumbnail.unlink(missing_ok=True)
        if isinstance(error, (MediaError, ValueError)):
            raise HTTPException(422, f"截片或缩略图生成失败: {error}") from error
        if isinstance(error, OSError):
            raise HTTPException(500, "无法写入片段文件") from error
        raise
    return result


def _discard_artifacts(paths):
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.warning("Could not remove obsolete clip artifact %s", path, exc_info=True)


def _versioned_artifact(settings, relative, old_path):
    original = PurePosixPath(relative)
    stem = RECUT_SUFFIX.sub("", original.stem)
    while True:
        versioned = original.with_name(f"{stem}_r{new_id()[:12]}{original.suffix}")
        physical = old_path.with_name(versioned.name)
        if not physical.exists() and not file_path(settings, versioned.as_posix()).exists():
            return versioned.as_posix(), physical


@guard_clip_artifacts
def recut_clip(db, settings, clip_id, payload):
    clip = get_clip(db, clip_id)
    media, ctx = media_context(db, settings, clip.media_id)
    validate_window(payload.start_sec, payload.end_sec, ctx.duration_sec)
    old_video = file_path(settings, clip.relative_path)
    if clip.thumbnail_path:
        thumb_base = clip.thumbnail_path
    else:
        folder = ensure_storage_folder(db, settings, get_match(db, media.match_id))
        thumb_base = f"{folder}/.cache/{clip.id}.jpg"
    old_thumbnail = file_path(settings, thumb_base)
    video_relative, video = _versioned_artifact(settings, clip.relative_path, old_video)
    thumbnail_relative, thumbnail = _versioned_artifact(settings, thumb_base, old_thumbnail)
    try:
        digest = _encode_files(ctx.media_path, video, thumbnail, payload.start_sec, payload.end_sec)
        for name, value in payload.model_dump(exclude_unset=True).items():
            setattr(clip, name, value)
        clip.relative_path, clip.thumbnail_path = video_relative, thumbnail_relative
        clip.sha256 = digest
        clip.status = "ready"
        db.flush()
        result = ClipRecutOut(**output(clip).model_dump(), sha256=digest)
        db.commit()
    except Exception as error:
        db.rollback()
        _discard_artifacts((video, thumbnail))
        if isinstance(error, (MediaError, ValueError)):
            raise HTTPException(422, f"重切或缩略图生成失败: {error}") from error
        if isinstance(error, OSError):
            raise HTTPException(500, "无法写入片段文件") from error
        raise
    _discard_artifacts((old_video, old_thumbnail))
    return result


def _artifact_paths(db, settings, clip):
    relatives = [clip.relative_path, clip.thumbnail_path]
    relatives.extend(row.relative_path for row in keyframe_rows(db, [clip.id]))
    return [file_path(settings, relative) for relative in relatives if relative]


def remove_event_clips(db, settings, event_ids):
    clips = db.scalars(select(Clip).where(Clip.whistle_event_id.in_(event_ids))).all()
    paths = []
    for clip in clips:
        paths.extend(_artifact_paths(db, settings, clip))
        db.delete(clip)
    return len(clips), paths


@guard_clip_artifacts
def merge_clips(db, settings, payload):
    ids = list(dict.fromkeys(payload.event_ids))
    if len(ids) < 2:
        raise HTTPException(422, "至少选择两条不同的哨声")
    media, ctx = media_context(db, settings, payload.media_id)
    events = sorted((get_event(db, event_id) for event_id in ids),
                    key=lambda event: event.whistle_time_sec)
    if any(event.media_id != media.id for event in events):
        raise HTTPException(422, "所选哨声必须属于当前素材")
    primary, *secondary = events
    start = min(event.suggested_start_sec for event in events)
    end = max(event.suggested_end_sec for event in events)
    validate_window(start, end, ctx.duration_sec)
    minutes, seconds = divmod(int(primary.whistle_time_sec), 60)
    merged = ClipCreateIn(match_id=media.match_id, media_id=media.id, whistle_event_id=primary.id,
                          start_sec=start, end_sec=end, title=payload.title or f"合并哨声 {minutes:02d}:{seconds:02d}")
    clip_id = new_id()
    relatives = _clip_paths(db, settings, get_match(db, media.match_id), clip_id)
    paths = tuple(file_path(settings, relative) for relative in relatives)
    try:
        digest = _encode_files(ctx.media_path, *paths, start, end)
        _, obsolete_paths = remove_event_clips(db, settings, ids)
        evidence = json.loads(primary.evidence_json)
        if "merged_into_clip_id" in evidence:
            evidence.pop("merged_into_clip_id")
            primary.evidence_json = json.dumps(evidence, ensure_ascii=False, allow_nan=False)
        for event in secondary:
            evidence = json.loads(event.evidence_json)
            evidence["merged_into_clip_id"] = clip_id
            event.evidence_json = json.dumps(evidence, ensure_ascii=False, allow_nan=False)
            event.status = "confirmed"
        result = _save_clip(db, merged, primary, clip_id, relatives, digest)
    except Exception as error:
        db.rollback()
        _discard_artifacts(paths)
        if isinstance(error, (MediaError, ValueError)):
            raise HTTPException(422, f"截片或缩略图生成失败: {error}") from error
        if isinstance(error, OSError):
            raise HTTPException(500, "无法写入片段文件") from error
        raise
    _discard_artifacts(obsolete_paths)
    return result


@guard_clip_artifacts
def delete_clip(db, settings, clip_id):
    clip = get_clip(db, clip_id)
    paths = _artifact_paths(db, settings, clip)
    if clip.whistle_event_id:
        remaining = db.scalar(select(Clip.id).where(
            Clip.whistle_event_id == clip.whistle_event_id, Clip.id != clip.id,
        ).limit(1))
        if remaining is None:
            event = get_event(db, clip.whistle_event_id)
            if event.status != "dismissed":
                event.status = "confirmed"
    removed = db.execute(delete(Clip).where(Clip.id == clip_id, Clip.relative_path == clip.relative_path))
    if not removed.rowcount:
        db.rollback()
        raise HTTPException(409, "片段已修改或删除，请重新加载")
    db.commit()
    _discard_artifacts(paths)


def has_ready_clip(db, event_id):
    return db.scalar(select(Clip.id).where(Clip.whistle_event_id == event_id,
                                         Clip.status == "ready").limit(1)) is not None


def delete_batch(db, settings, clip_ids):
    deleted, missing = [], []
    for clip_id in dict.fromkeys(clip_ids):
        try:
            delete_clip(db, settings, clip_id)
        except HTTPException as error:
            if error.status_code != 404:
                raise
            missing.append(clip_id)
        else:
            deleted.append(clip_id)
    return {"deleted_count": len(deleted), "deleted_ids": deleted, "missing_ids": missing}


def submit_batch(db, settings, runner, session_factory, payload):
    media, ctx = media_context(db, settings, payload.media_id)
    event_ids = []
    for event_id in dict.fromkeys(payload.event_ids):
        event = get_event(db, event_id)
        if event.media_id != media.id:
            raise HTTPException(422, "哨声事件不属于该素材")
        validate_window(event.suggested_start_sec, event.suggested_end_sec, ctx.duration_sec)
        if event.status != "dismissed" and (not payload.skip_existing or not has_ready_clip(db, event_id)):
            event_ids.append(event_id)
    job_id = new_id()
    try:
        runner.submit(job_id, execute_batch, session_factory, settings, runner, job_id,
                      media.id, event_ids, payload.skip_existing)
    except RuntimeError as error:
        raise HTTPException(503, "后台执行器正在关闭") from error
    return {"job_id": job_id, "queued_count": len(event_ids)}


def _prepare_batch_clip(settings, source, payload, clip_id, relatives):
    paths = tuple(file_path(settings, relative) for relative in relatives)
    try:
        digest = _encode_files(source, *paths, payload.start_sec, payload.end_sec)
    except Exception:
        _discard_artifacts(paths)
        raise
    return clip_id, relatives, paths, digest


@guard_clip_artifacts
def execute_batch(session_factory, settings, runner, job_id, media_id, event_ids, skip_existing):
    completed = 0
    errors = []
    max_workers = min(2, max(1, os.cpu_count() or 1))
    with ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="clip-encode") as pool:
        for batch_start in range(0, len(event_ids), max_workers):
            group = event_ids[batch_start:batch_start + max_workers]
            jobs = {}
            reserved = []
            for event_id in group:
                try:
                    with session_factory() as db:
                        event = get_event(db, event_id)
                        if event.media_id != media_id:
                            raise ValueError("Event media changed")
                        if event.status == "dismissed":
                            continue
                        if skip_existing and has_ready_clip(db, event_id):
                            continue
                        media, ctx = media_context(db, settings, media_id)
                        validate_window(event.suggested_start_sec, event.suggested_end_sec, ctx.duration_sec)
                        payload = ClipCreateIn(
                            match_id=media.match_id, media_id=media_id, whistle_event_id=event_id,
                            title="", start_sec=event.suggested_start_sec, end_sec=event.suggested_end_sec,
                        )
                        clip_id = new_id()
                        relatives = _clip_paths(db, settings, get_match(db, media.match_id), clip_id, reserved)
                        db.commit()
                        reserved.append(relatives[0])
                    jobs[event_id] = (payload, pool.submit(
                        _prepare_batch_clip, settings, ctx.media_path, payload, clip_id, relatives,
                    ))
                except Exception as error:
                    errors.append(f"{event_id}: {error}")
            for index, event_id in enumerate(group, batch_start + 1):
                paths = ()
                try:
                    if event_id in jobs:
                        payload, job = jobs[event_id]
                        clip_id, relatives, paths, digest = job.result()
                        with session_factory() as db:
                            event = get_event(db, event_id)
                            if (event.media_id != media_id or
                                    (event.suggested_start_sec, event.suggested_end_sec)
                                    != (payload.start_sec, payload.end_sec)):
                                raise ValueError("Event boundaries changed")
                            _save_clip(db, payload, event, clip_id, relatives, digest)
                        completed += 1
                except Exception as error:
                    _discard_artifacts(paths)
                    logger.exception("Batch clip %s failed for event %s", job_id, event_id)
                    errors.append(f"{event_id}: {error}")
                runner.publish(job_id, {"status": "running", "progress": index / len(event_ids),
                                        "message": f"Processed {index}/{len(event_ids)}",
                                        "events_count": completed})
    runner.publish(job_id, {"status": "failed" if errors else "completed", "progress": 1.0,
                            "message": "; ".join(errors) if errors else "Batch complete",
                            "events_count": completed})
