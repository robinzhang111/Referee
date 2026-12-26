from collections import Counter, defaultdict
import math
from tempfile import TemporaryDirectory
from pathlib import Path
from typing import get_args

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlalchemy.orm.attributes import set_committed_value

from app.db.models import Clip, MatchReferee, MediaFile, Referee, Review, WhistleEvent
from app.media.ffmpeg_utils import MediaError, find_executable, run_media_command
from app.schemas.analytics import MatchWhistleAnalyticsOut, NoCallCreateOut, PeriodWhistleStats
from app.schemas.clip import ClipCreateIn
from app.schemas.match import OfficialRole
from app.schemas.media import PeriodLabel
from app.schemas.review import ReviewInput
from app.services import analysis_service, clip_service, match_service, media_service, review_service


PERIODS = get_args(PeriodLabel)
UNASSIGNED = "未分节"


def _create_clip(db, settings, interval):
    source = media_service.get_media(db, interval.media_id)
    if source.media_type != "audio":
        return clip_service.create_clip(db, settings, interval)

    # The clip encoder requires a video frame for the thumbnail. Render only this window.
    path = media_service.resolve_media_path(settings, source)
    length = interval.end_sec - interval.start_sec
    with TemporaryDirectory() as folder:
        preview = Path(folder) / "waveform.mkv"
        try:
            run_media_command([
                find_executable("ffmpeg"), "-v", "error", "-nostdin", "-ss", str(interval.start_sec),
                "-t", str(length), "-i", str(path), "-filter_complex",
                "[0:a]showwaves=s=480x160:mode=line:rate=25,format=yuv420p[v]",
                "-map", "[v]", "-map", "0:a:0", "-c:v", "libx264", "-c:a", "pcm_s16le", str(preview),
            ])
        except MediaError as error:
            raise HTTPException(422, "无法为音频片段生成波形画面") from error
        # Only the savepoint session sees the temporary source. Never update the media row.
        set_committed_value(source, "source_mode", "linked")
        set_committed_value(source, "external_path", str(preview))
        local = interval.model_copy(update={"start_sec": 0.0, "end_sec": length})
        return clip_service.create_clip(db, settings, local)


def create_no_call(db, settings, media_id, payload):
    media = media_service.get_media(db, media_id)
    duration = media.duration_sec
    time = payload.time_sec
    if (media.media_type not in ("video", "audio") or duration is None or not math.isfinite(duration)
            or time > duration):
        raise HTTPException(422, "素材时长无效或漏哨时间超出范围")
    start = max(0.0, time - payload.pre_roll_sec)
    end = min(duration, time + payload.post_roll_sec)
    analysis_service.validate_window(start, end, duration)
    minutes, seconds = divmod(int(time), 60)
    title = (payload.title or "").strip() or f"漏哨 {minutes:02d}:{seconds:02d}"
    event = WhistleEvent(
        media_id=media_id, source="manual", whistle_type="no_call", whistle_time_sec=time,
        suggested_start_sec=start, suggested_end_sec=end, start_source="manual", end_source="manual",
        end_offset_sec=end - time, evidence_json='{"no_call": true}',
    )
    db.add(event)
    db.flush()
    interval = ClipCreateIn(
        match_id=media.match_id, media_id=media_id, whistle_event_id=event.id,
        start_sec=start, end_sec=end, title=title,
    )
    # create_clip commits internally. Keep that commit inside the event transaction.
    paths = []
    try:
        with Session(bind=db.connection(), join_transaction_mode="create_savepoint") as nested:
            clip = _create_clip(nested, settings, interval)
        row = db.get(Clip, clip.id)
        paths = clip_service._artifact_paths(db, settings, row)
        if media.media_type == "audio":
            row.start_sec, row.end_sec = start, end
            clip = clip_service.output(row)
        review = review_service.save_review(db, clip.id, ReviewInput(
            review_status="unreviewed", call_result="missed", summary=title,
        ))
        db.refresh(event)
        result = NoCallCreateOut(event=analysis_service.event_output(db, event), clip=clip, review=review)
        db.commit()
        return result
    except Exception:
        db.rollback()
        clip_service._discard_artifacts(paths)
        raise


def resolve_period(media: MediaFile, time_sec: float, *, markers=None) -> str:
    if markers is None:
        markers = media_service.period_markers(media)
    if markers:
        return next((m.label for m in reversed(markers) if m.start_sec <= time_sec), UNASSIGNED)
    label = (media.period_label or "").strip().upper()
    return label if label in PERIODS else UNASSIGNED


def match_analytics(db, match_id):
    match_service.get_match(db, match_id)
    media = {m.id: m for m in db.scalars(select(MediaFile).where(MediaFile.match_id == match_id))}
    markers = {key: media_service.period_markers(source) for key, source in media.items()}
    calls = Counter()
    positions = Counter()
    latest = {}
    for clip, review in db.execute(
        select(Clip, Review).outerjoin(Review, Review.clip_id == Clip.id)
        .outerjoin(WhistleEvent, WhistleEvent.id == Clip.whistle_event_id)
        .where(Clip.match_id == match_id, WhistleEvent.status.is_distinct_from("dismissed"))
        .order_by(Clip.created_at.desc(), Clip.id.desc())
    ):
        calls[review.call_result if review and review.call_result else "unset"] += 1
        positions[review.whistle_referee_id if review else None] += 1
        if clip.whistle_event_id:
            latest.setdefault(clip.whistle_event_id, (clip, review))

    officials = dict(db.execute(
        select(MatchReferee.role, Referee).join(Referee, Referee.id == MatchReferee.referee_id)
        .where(MatchReferee.match_id == match_id)
    ).all())
    referees = []
    for role in get_args(OfficialRole):
        if role in officials:
            referee = officials[role]
            referees.append(dict(role=role, referee_id=referee.id, referee_name=referee.name,
                                 count=positions.pop(referee.id, 0)))
    if positions:
        referees.append(dict(role="未指派", referee_id=None, referee_name=None, count=sum(positions.values())))

    counts = Counter()
    periods = defaultdict(Counter)
    items = []
    for event in db.scalars(
        select(WhistleEvent).where(WhistleEvent.media_id.in_(media), WhistleEvent.status != "dismissed")
        .order_by(WhistleEvent.whistle_time_sec, WhistleEvent.id)
    ):
        source = media[event.media_id]
        period = resolve_period(source, event.whistle_time_sec, markers=markers[source.id])
        counts[event.whistle_type] += 1
        periods[period][event.whistle_type] += 1
        if event.whistle_type == "no_call":
            clip, review = latest.get(event.id, (None, None))
            items.append(dict(
                event_id=event.id, clip_id=clip.id if clip else None, media_id=source.id,
                media_name=source.display_name, period=period, time_sec=event.whistle_time_sec,
                title=clip.title if clip else "", summary=review.summary if review else "",
            ))

    if counts:
        for boundaries in markers.values():
            for marker in boundaries:
                periods.setdefault(marker.label, Counter())
    rows = [PeriodWhistleStats(period=label, total=sum(periods[label].values()) - periods[label]["no_call"],
                               **periods[label]) for label in (*PERIODS, UNASSIGNED) if label in periods]
    types = {key: counts[key] for key in ("short", "long", "double")}
    total = sum(types.values())
    ratios = {f"{key}_ratio": round(value / total, 4) if total else 0.0 for key, value in types.items()}
    return MatchWhistleAnalyticsOut(
        match_id=match_id, total_whistles=total, no_call_count=len(items), by_period=rows,
        by_whistle_type=types | ratios, by_call_result=calls,
        by_referee_position=referees, no_call_items=items,
    )
