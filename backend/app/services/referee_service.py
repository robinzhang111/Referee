from fastapi import HTTPException
from sqlalchemy import distinct, func, select
from sqlalchemy.orm import Session

from app.db.models import MatchReferee, Referee
from app.schemas.referee import RefereeCreate, RefereeOut, RefereePatch


def get_referee(db: Session, referee_id: str) -> Referee:
    referee = db.get(Referee, referee_id)
    if referee is None:
        raise HTTPException(404, "裁判员不存在")
    return referee


def match_count(db: Session, referee_id: str) -> int:
    return db.scalar(select(func.count(distinct(MatchReferee.match_id))).where(MatchReferee.referee_id == referee_id))


def referee_out(db: Session, referee: Referee) -> RefereeOut:
    return RefereeOut(
        id=referee.id, name=referee.name, level=referee.level, notes=referee.notes,
        created_at=referee.created_at, match_count=match_count(db, referee.id),
    )


def ensure_unique_name(db: Session, name: str, referee_id: str | None = None):
    existing = db.scalar(select(Referee).where(Referee.name == name))
    if existing is not None and existing.id != referee_id:
        raise HTTPException(409, "裁判员姓名已存在")


def create_referee(db: Session, payload: RefereeCreate) -> RefereeOut:
    ensure_unique_name(db, payload.name)
    referee = Referee(**payload.model_dump())
    db.add(referee)
    db.flush()
    return referee_out(db, referee)


def patch_referee(db: Session, referee_id: str, payload: RefereePatch) -> RefereeOut:
    referee = get_referee(db, referee_id)
    fields = payload.model_dump(exclude_unset=True)
    if "name" in fields:
        ensure_unique_name(db, fields["name"], referee_id)
    for field, value in fields.items():
        setattr(referee, field, value)
    db.flush()
    return referee_out(db, referee)


def delete_referee(db: Session, referee_id: str):
    referee = get_referee(db, referee_id)
    if match_count(db, referee_id):
        raise HTTPException(409, "裁判员已关联比赛，不能删除")
    db.delete(referee)
    db.flush()


def list_referees(db: Session, q: str | None = None):
    statement = select(Referee).order_by(Referee.name, Referee.id)
    if q:
        statement = statement.where(Referee.name.contains(q, autoescape=True))
    return {"items": [referee_out(db, referee) for referee in db.scalars(statement)]}
