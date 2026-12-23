from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.db.models import Clip, ClipTag, Match, MatchReferee, Review, Tag, WhistleEvent
from app.schemas.stats import CallBreakdown, RefereeStatsOut, StatsOverviewOut
from app.services.referee_service import get_referee, referee_out


def match_filters(date_from, date_to):
    conditions = []
    if date_from is not None:
        conditions.append(Match.match_date >= date_from.isoformat())
    if date_to is not None:
        conditions.append(Match.match_date <= date_to.isoformat())
    return conditions


def top_tags(db, clip_ids):
    count = func.count(distinct(ClipTag.clip_id)).label("count")
    return db.execute(
        select(Tag.id.label("tag_id"), Tag.group_name, Tag.name, count)
        .join(ClipTag, ClipTag.tag_id == Tag.id)
        .where(ClipTag.clip_id.in_(clip_ids), Tag.group_name.in_(("犯规", "违例")))
        .group_by(Tag.id, Tag.group_name, Tag.name)
        .order_by(count.desc(), Tag.group_name, Tag.name, Tag.id)
        .limit(10)
    ).mappings().all()


def overview(db: Session, date_from, date_to, match_format) -> StatsOverviewOut:
    conditions = match_filters(date_from, date_to)
    if match_format is not None:
        conditions.append(Match.match_format == match_format)
    match_ids = select(Match.id).where(*conditions)
    clip_ids = select(Clip.id).where(Clip.match_id.in_(match_ids))

    formats = {"5v5": 0, "3v3": 0}
    formats.update(dict(db.execute(
        select(Match.match_format, func.count()).where(*conditions).group_by(Match.match_format)
    ).all()))

    # Reviews and whistle events are single rows per clip here. Count tags separately.
    status = func.coalesce(Review.review_status, "unreviewed")
    result = func.coalesce(func.nullif(Review.call_result, ""), "unset")
    source = func.coalesce(WhistleEvent.start_source, "manual")
    calls = dict.fromkeys(CallBreakdown.model_fields, 0)
    sources = {"ai_possession": 0, "fallback": 0, "manual": 0}
    total = reviewed = flagged = 0
    for review_status, call_result, start_source, count in db.execute(
        select(status, result, source, func.count())
        .select_from(Clip).outerjoin(Review, Review.clip_id == Clip.id)
        .outerjoin(WhistleEvent, WhistleEvent.id == Clip.whistle_event_id)
        .where(Clip.match_id.in_(match_ids)).group_by(status, result, source)
    ):
        calls[call_result] += count
        sources[start_source] += count
        total += count
        if review_status == "reviewed":
            reviewed += count
        elif review_status == "flagged":
            flagged += count

    month = func.substr(Match.match_date, 1, 7).label("month")
    monthly = db.execute(
        select(month, func.count(distinct(Match.id)).label("match_count"), func.count(Clip.id).label("clip_count"))
        .outerjoin(Clip, Clip.match_id == Match.id).where(*conditions).group_by(month).order_by(month)
    ).mappings().all()
    return StatsOverviewOut(
        match_count=sum(formats.values()), format_breakdown=formats, clip_count=total,
        reviewed_clip_count=reviewed, flagged_clip_count=flagged,
        review_completion_rate=round(reviewed / total, 4) if total else 0.0,
        call_result_breakdown=calls, start_source_breakdown=sources,
        top_tags=top_tags(db, clip_ids), monthly_activity=monthly,
    )


def referee_stats(db: Session, referee_id, date_from, date_to) -> RefereeStatsOut:
    referee = referee_out(db, get_referee(db, referee_id))
    dates = match_filters(date_from, date_to)
    assignments = (MatchReferee.referee_id == referee_id, *dates)
    roles = {"CC": 0, "U1": 0, "U2": 0}
    roles.update(dict(db.execute(
        select(MatchReferee.role, func.count()).join(Match, Match.id == MatchReferee.match_id)
        .where(*assignments).group_by(MatchReferee.role)
    ).all()))
    match_count = db.scalar(
        select(func.count(distinct(MatchReferee.match_id))).join(Match, Match.id == MatchReferee.match_id)
        .where(*assignments)
    )

    # A review's attributed referee can differ from the recorded match crew.
    whistle_clips = select(Clip.id).join(Review, Review.clip_id == Clip.id).join(Match, Match.id == Clip.match_id).where(
        Review.whistle_referee_id == referee_id, *dates
    )
    calls = dict.fromkeys(CallBreakdown.model_fields, 0)
    reviewed = 0
    for result, status, count in db.execute(
        select(Review.call_result, Review.review_status, func.count()).where(Review.clip_id.in_(whistle_clips))
        .group_by(Review.call_result, Review.review_status)
    ):
        calls[result or "unset"] += count
        if status == "reviewed":
            reviewed += count

    clip_count = select(func.count(Clip.id)).where(Clip.match_id == Match.id).correlate(Match).scalar_subquery()
    recent = db.execute(
        select(Match.id.label("match_id"), Match.match_date, Match.event_name, Match.home_team, Match.away_team,
               MatchReferee.role, clip_count.label("clip_count"))
        .join(MatchReferee, MatchReferee.match_id == Match.id).where(*assignments)
        .order_by(Match.match_date.desc(), Match.match_time.desc(), Match.created_at.desc(), Match.id,
                  MatchReferee.role)
        .limit(10)
    ).mappings().all()
    return RefereeStatsOut(
        referee=referee, match_count=match_count, role_breakdown=roles, whistle_clip_count=sum(calls.values()),
        reviewed_whistle_clip_count=reviewed, call_result_breakdown=calls,
        top_tags=top_tags(db, whistle_clips), recent_matches=recent,
    )
