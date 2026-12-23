from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Tag
from app.schemas.tag import TagCreate


def list_tags(db: Session):
    groups = {}
    for tag in db.scalars(select(Tag).order_by(Tag.group_name, Tag.sort_order, Tag.name)):
        groups.setdefault(tag.group_name, []).append(tag)
    return {"groups": [{"group_name": name, "tags": tags} for name, tags in groups.items()]}


def create_tag(db: Session, payload: TagCreate) -> Tag:
    existing = db.scalar(select(Tag).where(Tag.group_name == payload.group_name, Tag.name == payload.name))
    if existing is not None:
        raise HTTPException(409, "同组标签已存在")
    tag = Tag(**payload.model_dump(), is_builtin=False)
    db.add(tag)
    db.flush()
    return tag


def delete_tag(db: Session, tag_id: str):
    tag = db.get(Tag, tag_id)
    if tag is None:
        raise HTTPException(404, "标签不存在")
    if tag.is_builtin:
        raise HTTPException(400, "不能删除内置标签")
    db.delete(tag)
    db.flush()
