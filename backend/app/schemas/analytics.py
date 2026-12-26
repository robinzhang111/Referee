from pydantic import BaseModel, ConfigDict

from app.schemas.analysis import Seconds, WhistleEventOut
from app.schemas.clip import ClipOut
from app.schemas.review import ReviewOut
from app.schemas.stats import CallBreakdown


class NoCallCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    time_sec: Seconds
    pre_roll_sec: Seconds = 10.0
    post_roll_sec: Seconds = 4.0
    title: str | None = None


class NoCallCreateOut(BaseModel):
    event: WhistleEventOut
    clip: ClipOut
    review: ReviewOut


class PeriodWhistleStats(BaseModel):
    period: str
    total: int = 0
    short: int = 0
    long: int = 0
    double: int = 0
    no_call: int = 0


class WhistleTypeBreakdown(BaseModel):
    short: int
    long: int
    double: int
    short_ratio: float
    long_ratio: float
    double_ratio: float


class RefereePosition(BaseModel):
    role: str
    referee_id: str | None
    referee_name: str | None
    count: int


class NoCallItemOut(BaseModel):
    event_id: str
    clip_id: str | None
    media_id: str
    media_name: str
    period: str
    time_sec: float
    title: str
    summary: str


class MatchWhistleAnalyticsOut(BaseModel):
    match_id: str
    total_whistles: int
    no_call_count: int
    by_period: list[PeriodWhistleStats]
    by_whistle_type: WhistleTypeBreakdown
    by_call_result: CallBreakdown
    by_referee_position: list[RefereePosition]
    no_call_items: list[NoCallItemOut]
