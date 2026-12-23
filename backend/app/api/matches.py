from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.match import MatchCreate, MatchFormat, MatchList, MatchPatch, MatchSummary
from app.services import match_service


router = APIRouter(prefix="/matches", tags=["matches"])
Db = Annotated[Session, Depends(get_db, scope="function")]


@router.post("", response_model=MatchSummary, status_code=201)
def create_match(payload: MatchCreate, request: Request, db: Db):
    return match_service.create_match(db, request.app.state.settings, payload)


@router.get("", response_model=MatchList)
def list_matches(
    request: Request, db: Db, q: str | None = None, match_format: MatchFormat | None = None,
    match_date: date | None = None, referee_id: str | None = None,
):
    return match_service.list_matches(db, request.app.state.settings, q, match_format, match_date, referee_id)


@router.get("/{match_id}", response_model=MatchSummary)
def get_match(match_id: str, request: Request, db: Db):
    return match_service.summary(db, request.app.state.settings, match_service.get_match(db, match_id))


@router.patch("/{match_id}", response_model=MatchSummary)
def patch_match(match_id: str, payload: MatchPatch, request: Request, db: Db):
    return match_service.patch_match(db, request.app.state.settings, match_id, payload)


@router.delete("/{match_id}", status_code=204)
def delete_match(match_id: str, request: Request, db: Db):
    match_service.delete_match(db, request.app.state.settings, match_id)
    return Response(status_code=204)
