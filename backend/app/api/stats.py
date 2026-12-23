from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.schemas.match import MatchFormat
from app.schemas.stats import RefereeStatsOut, StatsOverviewOut
from app.services import stats_service


router = APIRouter(prefix="/stats", tags=["stats"])
Db = Annotated[Session, Depends(get_db, scope="function")]


def date_range(date_from: date | None = None, date_to: date | None = None):
    if date_from and date_to and date_from > date_to:
        raise HTTPException(422, "开始日期不能晚于结束日期")
    return date_from, date_to


DateRange = Annotated[tuple[date | None, date | None], Depends(date_range)]


@router.get("/overview", response_model=StatsOverviewOut)
def overview(db: Db, dates: DateRange, match_format: MatchFormat | None = None):
    return stats_service.overview(db, *dates, match_format)


@router.get("/referees/{referee_id}", response_model=RefereeStatsOut)
def referee_stats(referee_id: str, db: Db, dates: DateRange):
    return stats_service.referee_stats(db, referee_id, *dates)
