from typing import Annotated

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.referee import RefereeCreate, RefereeList, RefereeOut, RefereePatch
from app.services import referee_service


router = APIRouter(prefix="/referees", tags=["referees"])
Db = Annotated[Session, Depends(get_db, scope="function")]


@router.get("", response_model=RefereeList)
def list_referees(db: Db, q: str | None = None):
    return referee_service.list_referees(db, q)


@router.post("", response_model=RefereeOut, status_code=201)
def create_referee(payload: RefereeCreate, db: Db):
    return referee_service.create_referee(db, payload)


@router.patch("/{referee_id}", response_model=RefereeOut)
def patch_referee(referee_id: str, payload: RefereePatch, db: Db):
    return referee_service.patch_referee(db, referee_id, payload)


@router.delete("/{referee_id}", status_code=204)
def delete_referee(referee_id: str, db: Db):
    referee_service.delete_referee(db, referee_id)
    return Response(status_code=204)
