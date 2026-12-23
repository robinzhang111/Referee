import shutil

from fastapi import HTTPException
from sqlalchemy import func, or_, select, text
from sqlalchemy.orm import Session

from app.db.base import utc_now
from app.config import Settings
from app.db.models import Clip, Match, MatchReferee, MediaFile, Referee, Review
from app.schemas.match import MatchCreate, MatchPatch, MatchSummary
from app.media import safe_resolve
from app.media.storage import build_match_prefix, directory_names, next_sequence
from app.services.maintenance_service import guard_clip_artifacts


def match_prefix(match: Match) -> str:
    return build_match_prefix(match.match_date, match.event_name, match.home_team, match.away_team)


def allocate_storage_folder(db: Session, settings: Settings, match: Match, reserved=()) -> str:
    prefix = match_prefix(match)
    names = list(db.scalars(select(Match.storage_folder).where(Match.storage_folder.is_not(None))))
    names.extend(directory_names(settings.files_dir))
    names.extend(reserved)
    return f"{prefix}_{next_sequence(names, prefix + '_'):02d}"


def ensure_storage_folder(db: Session, settings: Settings, match: Match) -> str:
    if match.storage_folder is None:
        match.storage_folder = allocate_storage_folder(db, settings, match)
        db.flush()
    return match.storage_folder


def get_match(db: Session, match_id: str) -> Match:
    match = db.get(Match, match_id)
    if match is None:
        raise HTTPException(404, "比赛不存在")
    return match


@guard_clip_artifacts
def delete_match(db: Session, settings: Settings, match_id: str):
    match = get_match(db, match_id)
    try:
        directories = {safe_resolve(root, f"{kind}/{match.id}")
                       for kind in ("matches", "clips")
                       for root in (settings.files_dir, settings.data_dir / "files")}
        if match.storage_folder:
            directories.add(safe_resolve(settings.files_dir, match.storage_folder))
    except ValueError as error:
        raise HTTPException(400, "比赛文件路径不安全") from error
    db.delete(match)
    db.commit()
    for directory in directories:
        if directory.exists():
            shutil.rmtree(directory)


def summary(db: Session, settings: Settings, match: Match) -> MatchSummary:
    officials = db.execute(
        select(MatchReferee.role, Referee.id, Referee.name)
        .join(Referee, Referee.id == MatchReferee.referee_id)
        .where(MatchReferee.match_id == match.id)
    ).all()
    fields = {column.name: getattr(match, column.name) for column in Match.__table__.columns}
    return MatchSummary(
        **fields,
        storage_path=str(settings.files_dir / match.storage_folder) if match.storage_folder else None,
        officials={role: {"referee_id": referee_id, "name": name} for role, referee_id, name in officials},
        media_count=db.scalar(select(func.count()).select_from(MediaFile).where(MediaFile.match_id == match.id)),
        clip_count=db.scalar(select(func.count()).select_from(Clip).where(Clip.match_id == match.id)),
        reviewed_clip_count=db.scalar(
            select(func.count()).select_from(Review).join(Clip, Clip.id == Review.clip_id)
            .where(Clip.match_id == match.id, Review.review_status == "reviewed")
        ),
    )


def update_officials(db: Session, match: Match, officials: dict[str, str]):
    for role, name in officials.items():
        name = name.strip()
        assignment = db.get(MatchReferee, (match.id, role))
        if not name:
            if assignment is not None:
                db.delete(assignment)
            continue
        referee = db.scalar(select(Referee).where(Referee.name == name))
        if referee is None:
            referee = Referee(name=name)
            db.add(referee)
            db.flush()
        if assignment is None:
            db.add(MatchReferee(match_id=match.id, role=role, referee_id=referee.id))
        else:
            assignment.referee_id = referee.id
    db.flush()


@guard_clip_artifacts
def create_match(db: Session, settings: Settings, payload: MatchCreate) -> MatchSummary:
    db.execute(text("BEGIN IMMEDIATE"))
    fields = payload.model_dump(mode="json", exclude={"officials"})
    match = Match(**fields)
    match.storage_folder = allocate_storage_folder(db, settings, match)
    db.add(match)
    db.flush()
    update_officials(db, match, payload.officials)
    result = summary(db, settings, match)
    db.commit()
    return result


@guard_clip_artifacts
def patch_match(db: Session, settings: Settings, match_id: str, payload: MatchPatch) -> MatchSummary:
    db.execute(text("BEGIN IMMEDIATE"))
    match = get_match(db, match_id)
    previous_prefix = match_prefix(match)
    fields = payload.model_dump(mode="json", exclude_unset=True)
    officials = fields.pop("officials", {})
    u2 = db.get(MatchReferee, (match.id, "U2"))
    has_u2 = bool(officials["U2"].strip()) if "U2" in officials else u2 is not None
    if fields.get("match_format", match.match_format) == "3v3" and has_u2:
        raise HTTPException(422, "3v3 比赛不能保留或安排 U2，请同时清空 U2")
    for field, value in fields.items():
        setattr(match, field, value)
    if match_prefix(match) != previous_prefix:
        has_assets = any(db.scalar(select(model.id).where(model.match_id == match.id).limit(1))
                         for model in (MediaFile, Clip))
        folder = settings.files_dir / match.storage_folder if match.storage_folder else None
        if not has_assets and not (folder and any(path.is_file() for path in folder.rglob("*"))):
            match.storage_folder = allocate_storage_folder(db, settings, match)
    match.updated_at = utc_now()
    update_officials(db, match, officials)
    result = summary(db, settings, match)
    db.commit()
    return result


def list_matches(db: Session, settings: Settings, q=None, match_format=None, match_date=None, referee_id=None):
    statement = select(Match)
    if q:
        statement = statement.where(or_(*(
            field.contains(q, autoescape=True)
            for field in (Match.event_name, Match.home_team, Match.away_team, Match.group_name)
        )))
    if match_format:
        statement = statement.where(Match.match_format == match_format)
    if match_date:
        statement = statement.where(Match.match_date == match_date.isoformat())
    if referee_id:
        statement = statement.where(Match.id.in_(
            select(MatchReferee.match_id).where(MatchReferee.referee_id == referee_id)
        ))
    matches = db.scalars(statement.order_by(Match.match_date.desc(), Match.created_at.desc())).all()
    return {"items": [summary(db, settings, match) for match in matches], "total": len(matches)}
