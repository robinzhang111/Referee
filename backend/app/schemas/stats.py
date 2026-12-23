from datetime import date

from pydantic import BaseModel

from app.schemas.match import MatchFormat, OfficialRole
from app.schemas.referee import RefereeOut
from app.schemas.review import StartSource


class CallBreakdown(BaseModel):
    correct: int = 0
    missed: int = 0
    incorrect: int = 0
    discuss: int = 0
    unset: int = 0


class TagCount(BaseModel):
    tag_id: str
    group_name: str
    name: str
    count: int


class MonthlyActivity(BaseModel):
    month: str
    match_count: int
    clip_count: int


class StatsOverviewOut(BaseModel):
    match_count: int
    format_breakdown: dict[MatchFormat, int]
    clip_count: int
    reviewed_clip_count: int
    flagged_clip_count: int
    review_completion_rate: float
    call_result_breakdown: CallBreakdown
    start_source_breakdown: dict[StartSource, int]
    top_tags: list[TagCount]
    monthly_activity: list[MonthlyActivity]


class RecentMatch(BaseModel):
    match_id: str
    match_date: date
    event_name: str
    home_team: str
    away_team: str
    role: OfficialRole
    clip_count: int


class RefereeStatsOut(BaseModel):
    referee: RefereeOut
    match_count: int
    role_breakdown: dict[OfficialRole, int]
    whistle_clip_count: int
    reviewed_whistle_clip_count: int
    call_result_breakdown: CallBreakdown
    top_tags: list[TagCount]
    recent_matches: list[RecentMatch]
