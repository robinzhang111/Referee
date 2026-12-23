import csv
import io
import json
from pathlib import PurePosixPath
import shutil
from zipfile import ZipFile

from fastapi import HTTPException
from sqlalchemy import delete, func, or_, select

from app.db.base import new_id, utc_now
from app.db.models import Clip, ClipTag, Match, MatchReferee, Referee, Review, ReviewRevision, Tag, WhistleEvent
from app.media import sanitize_filename_part
from app.media.storage import _atomic_destination
from app.schemas.review import ClipSearchItem, ReviewInput, ReviewOut, ReviewRevisionOut
from app.schemas.tag import TagOut
from app.services import clip_service
from app.services.maintenance_service import guard_clip_artifacts
from app.services.media_service import file_path


def outputs_for_clips(db, clip_ids):
    if not clip_ids:
        return {}
    tags = {}
    for clip_id, tag in db.execute(
        select(ClipTag.clip_id, Tag).join(Tag, Tag.id == ClipTag.tag_id)
        .where(ClipTag.clip_id.in_(clip_ids))
        .order_by(Tag.group_name, Tag.sort_order, Tag.name, Tag.id)
    ):
        tags.setdefault(clip_id, []).append(TagOut.model_validate(tag))
    counts = dict(db.execute(
        select(ReviewRevision.review_id, func.count()).join(Review, Review.id == ReviewRevision.review_id)
        .where(Review.clip_id.in_(clip_ids)).group_by(ReviewRevision.review_id)
    ).all())
    return {
        review.clip_id: ReviewOut(
            **{name: getattr(review, name) for name in (
                "id", "clip_id", "review_status", "call_result", "whistle_referee_id",
                "summary", "notes", "updated_at",
            )},
            whistle_referee_name=referee_name, tags=tags.get(review.clip_id, []),
            tag_ids=[tag.id for tag in tags.get(review.clip_id, [])],
            revision_count=counts.get(review.id, 0),
        )
        for review, referee_name in db.execute(
            select(Review, Referee.name).outerjoin(Referee, Referee.id == Review.whistle_referee_id)
            .where(Review.clip_id.in_(clip_ids))
        )
    }


def get_review(db, clip_id):
    clip = clip_service.get_clip(db, clip_id)
    return outputs_for_clips(db, [clip_id]).get(clip_id) or ReviewOut(
        id="", clip_id=clip_id, whistle_referee_name=None, tags=[], revision_count=0,
        updated_at=clip.created_at,
    )


def save_review(db, clip_id, payload):
    clip_service.get_clip(db, clip_id)
    if payload.whistle_referee_id is not None and db.get(Referee, payload.whistle_referee_id) is None:
        raise HTTPException(422, "吹哨裁判不存在")
    tag_ids = list(dict.fromkeys(payload.tag_ids))
    existing_ids = set(db.scalars(select(Tag.id).where(Tag.id.in_(tag_ids))))
    if existing_ids != set(tag_ids):
        raise HTTPException(422, "标签不存在")
    review = db.scalar(select(Review).where(Review.clip_id == clip_id))
    if review is None:
        review = Review(clip_id=clip_id)
        db.add(review)
    for name, value in payload.model_dump(exclude={"tag_ids"}).items():
        setattr(review, name, value)
    review.updated_at = utc_now()
    db.flush()
    db.execute(delete(ClipTag).where(ClipTag.clip_id == clip_id))
    db.add_all([ClipTag(clip_id=clip_id, tag_id=tag_id) for tag_id in tag_ids])
    db.flush()
    latest = db.scalar(select(func.max(ReviewRevision.version)).where(ReviewRevision.review_id == review.id)) or 0
    result = outputs_for_clips(db, [clip_id])[clip_id]
    snapshot = result.model_dump(include={
        "review_status", "call_result", "whistle_referee_id", "summary", "notes", "tag_ids",
    })
    snapshot["tag_names"] = [tag.name for tag in result.tags]
    db.add(ReviewRevision(review_id=review.id, version=latest + 1,
                          snapshot_json=json.dumps(snapshot, ensure_ascii=False)))
    db.flush()
    result.revision_count += 1
    return result


def list_revisions(db, clip_id):
    clip_service.get_clip(db, clip_id)
    return {"items": [ReviewRevisionOut(
        version=revision.version, snapshot=json.loads(revision.snapshot_json), created_at=revision.created_at,
    ) for revision in db.scalars(
        select(ReviewRevision).join(Review, Review.id == ReviewRevision.review_id)
        .where(Review.clip_id == clip_id).order_by(ReviewRevision.version)
    )]}


def save_batch(db, payload):
    ids = list(dict.fromkeys(payload.clip_ids))
    if set(db.scalars(select(Clip.id).where(Clip.id.in_(ids)))) != set(ids):
        raise HTTPException(422, "部分片段不存在")
    added, removed = set(payload.add_tag_ids), set(payload.remove_tag_ids)
    requested = added | removed
    if set(db.scalars(select(Tag.id).where(Tag.id.in_(requested)))) != requested:
        raise HTTPException(422, "部分标签不存在")
    current = outputs_for_clips(db, ids)
    changes = payload.model_dump(include={"review_status", "call_result"}, exclude_none=True)
    for clip_id in ids:
        previous = current.get(clip_id)
        fields = previous.model_dump(include=set(ReviewInput.model_fields)) if previous else {}
        tags = (set(fields.pop("tag_ids", [])) | added) - removed
        save_review(db, clip_id, ReviewInput(**(fields | changes), tag_ids=sorted(tags)))
    return {"updated_count": len(ids), "clip_ids": ids}


def search_statement(q=None, match_id=None, referee_id=None, tag_id=None, group_name=None,
                     review_status=None, call_result=None, start_source=None):
    statement = (select(Clip, Match, WhistleEvent)
                 .join(Match, Match.id == Clip.match_id)
                 .outerjoin(Review, Review.clip_id == Clip.id)
                 .outerjoin(WhistleEvent, WhistleEvent.id == Clip.whistle_event_id))
    if q:
        statement = statement.where(or_(*(
            field.contains(q, autoescape=True) for field in (
                Clip.title, Review.summary, Review.notes, Match.event_name, Match.home_team, Match.away_team,
            )
        )))
    if match_id:
        statement = statement.where(Clip.match_id == match_id)
    if referee_id:
        statement = statement.where(or_(
            Clip.match_id.in_(select(MatchReferee.match_id).where(MatchReferee.referee_id == referee_id)),
            Review.whistle_referee_id == referee_id,
        ))
    if tag_id:
        statement = statement.where(Clip.id.in_(select(ClipTag.clip_id).where(ClipTag.tag_id == tag_id)))
    if group_name == "unclassified":
        statement = statement.where(~Clip.id.in_(select(ClipTag.clip_id)))
    elif group_name:
        statement = statement.where(Clip.id.in_(
            select(ClipTag.clip_id).join(Tag, Tag.id == ClipTag.tag_id).where(Tag.group_name == group_name)
        ))
    if review_status:
        statement = statement.where(func.coalesce(Review.review_status, "unreviewed") == review_status)
    if call_result:
        statement = statement.where(Review.call_result == call_result)
    if start_source:
        statement = statement.where(func.coalesce(WhistleEvent.start_source, "manual") == start_source)
    return statement


def search_items(db, statement):
    rows = db.execute(statement.order_by(Clip.created_at.desc(), Clip.id.desc())).all()
    return search_outputs(db, rows)


def search_outputs(db, rows):
    reviews = outputs_for_clips(db, [clip.id for clip, _, _ in rows])
    return [ClipSearchItem(
        clip=clip_service.output(clip),
        match_brief={name: getattr(match, name) for name in (
            "id", "match_date", "event_name", "home_team", "away_team",
        )},
        whistle_event_brief={"whistle_time_sec": event.whistle_time_sec, "start_source": event.start_source}
        if event is not None else None,
        review=reviews.get(clip.id),
    ) for clip, match, event in rows]


def search_clips(db, *, page=1, page_size=20, **filters):
    statement = search_statement(**filters)
    total = db.scalar(select(func.count()).select_from(statement.subquery()))
    items = search_items(db, statement.offset((page - 1) * page_size).limit(page_size))
    return {"items": items, "total": total, "page": page, "page_size": page_size}


def export_reviews(db, format, **filters):
    items = search_items(db, search_statement(**filters))
    if format == "json":
        return json.dumps([item.model_dump(mode="json") for item in items], ensure_ascii=False, indent=2)
    return review_csv(items)


def review_csv(items, filenames=None, keyframe_filenames=None):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream)
    headers = ["比赛日期", "赛事", "对阵", "片段标题", "开始秒数", "结束秒数", "起点来源",
               "复盘状态", "判罚结论", "吹哨裁判", "标签列表", "摘要", "笔记"]
    writer.writerow(headers + (["clip_filename"] if filenames is not None else [])
                    + (["keyframe_filenames"] if keyframe_filenames is not None else []))
    for item in items:
        review = item.review
        writer.writerow([
            item.match_brief.match_date, item.match_brief.event_name,
            f"{item.match_brief.home_team} vs {item.match_brief.away_team}", item.clip.title,
            item.clip.start_sec, item.clip.end_sec,
            item.whistle_event_brief.start_source if item.whistle_event_brief else "manual",
            review.review_status if review else "unreviewed", review.call_result if review else "",
            review.whistle_referee_name or "" if review else "",
            "、".join(tag.name for tag in review.tags) if review else "",
            review.summary if review else "", review.notes if review else "",
        ] + ([filenames.get(item.clip.id, "")] if filenames is not None else [])
          + ([";".join(keyframe_filenames.get(item.clip.id, []))] if keyframe_filenames is not None else []))
    return "\ufeff" + stream.getvalue()


@guard_clip_artifacts
def export_package(db, settings, **filters):
    statement = search_statement(**filters).order_by(Clip.created_at.desc(), Clip.id.desc())
    rows = db.execute(statement).all()
    items = search_outputs(db, rows)
    candidates = [(clip.id, clip.status, clip.relative_path) for clip, _, _ in rows]
    keyframes = {}
    for row in clip_service.keyframe_rows(db, [clip_id for clip_id, _, _ in candidates]):
        keyframes.setdefault(row.clip_id, []).append(row.relative_path)
    db.rollback()
    destination = file_path(settings, f"导出文件/复盘教学包_{new_id()}.zip")
    filenames = {}
    keyframe_filenames = {}
    missing = []
    with _atomic_destination(destination) as staging:
        with ZipFile(staging, "w") as archive:
            for index, ((clip_id, status, relative), item) in enumerate(zip(candidates, items), 1):
                match = item.match_brief
                date, teams, title = map(sanitize_filename_part, (
                    match.match_date, f"{match.home_team}VS{match.away_team}", item.clip.title or "未命名片段",
                ))
                for number, image in enumerate(keyframes.get(clip_id, []), 1):
                    suffix = PurePosixPath(image).suffix
                    if suffix not in clip_service.KEYFRAME_IMAGE_TYPES:
                        continue
                    image_name = f"keyframes/{index:04d}_{title}_kf{number}{suffix}"
                    try:
                        source = file_path(settings, image).open("rb")
                    except (OSError, HTTPException):
                        missing.append(f"{index}. {clip_id}（关键帧 {number} 缺失或不可读取）")
                        continue
                    with source, archive.open(image_name, "w") as target:
                        shutil.copyfileobj(source, target)
                    keyframe_filenames.setdefault(clip_id, []).append(image_name)
                if status != "ready":
                    missing.append(f"{index}. {clip_id}（状态：{status}）")
                    continue
                name = f"clips/{index:04d}_{date}_{teams}_{title}.mp4"
                try:
                    if not relative:
                        raise FileNotFoundError
                    source = file_path(settings, relative).open("rb")
                except (OSError, HTTPException):
                    missing.append(f"{index}. {clip_id}（文件缺失或不可读取）")
                    continue
                with source, archive.open(name, "w", force_zip64=True) as target:
                    shutil.copyfileobj(source, target, length=1024 * 1024)
                filenames[clip_id] = name
            archive.writestr("reviews.csv", review_csv(items, filenames, keyframe_filenames))
            archive.writestr("reviews.json", json.dumps([
                {**item.model_dump(mode="json"), "clip_filename": filenames.get(item.clip.id),
                 "keyframes": keyframe_filenames.get(item.clip.id, [])}
                for item in items
            ], ensure_ascii=False, indent=2))
            conditions = json.dumps({key: value for key, value in filters.items() if value is not None},
                                    ensure_ascii=False)
            readme = [
                "裁判复盘教学包", f"导出时间：{utc_now().isoformat()}", f"筛选条件：{conditions}",
                f"匹配片段总数：{len(items)}", f"打包 MP4 数：{len(filenames)}",
                "通过 reviews.csv 或 reviews.json 的 clip_filename 定位包内视频。",
                "标注图路径见 reviews.csv 的 keyframe_filenames 或 reviews.json 的 keyframes。",
            ]
            if missing:
                readme += [f"缺失或未就绪文件：{len(missing)}", *missing]
            archive.writestr("README.txt", "\n".join(readme) + "\n")
    return destination.open("rb"), destination.stat().st_size
