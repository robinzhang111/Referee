from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.tag import TagCreate, TagList, TagOut
from app.services import tag_service


router = APIRouter(prefix="/tags", tags=["tags"])
Db = Annotated[Session, Depends(get_db, scope="function")]


@router.get("", response_model=TagList)
def list_tags(db: Db):
    return tag_service.list_tags(db)


@router.post("", response_model=TagOut, status_code=201)
def create_tag(payload: TagCreate, db: Db):
    return tag_service.create_tag(db, payload)


@router.delete("/{tag_id}", status_code=204)
def delete_tag(tag_id: str, db: Db):
    tag_service.delete_tag(db, tag_id)
    return Response(status_code=204)
