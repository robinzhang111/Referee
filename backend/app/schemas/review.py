from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.clip import ClipOut, ClipSelection
from app.schemas.tag import TagOut


ReviewStatus = Literal["unreviewed", "reviewed", "flagged"]
CallResult = Literal["", "correct", "missed", "incorrect", "discuss"]
StartSource = Literal["ai_possession", "fallback", "manual"]


class ReviewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_status: ReviewStatus = "unreviewed"
    call_result: CallResult = ""
    whistle_referee_id: str | None = None
    summary: str = ""
    notes: str = ""
    tag_ids: list[str] = Field(default_factory=list)


class ReviewOut(ReviewInput):
    id: str
    clip_id: str
    whistle_referee_name: str | None
    tags: list[TagOut]
    revision_count: int
    updated_at: datetime


class ReviewBatchIn(ClipSelection):
    review_status: ReviewStatus | None = None
    call_result: CallResult | None = None
    add_tag_ids: list[str] = Field(default_factory=list)
    remove_tag_ids: list[str] = Field(default_factory=list)


class ReviewBatchOut(BaseModel):
    updated_count: int
    clip_ids: list[str]


class ReviewRevisionOut(BaseModel):
    version: int
    snapshot: dict
    created_at: datetime


class ReviewRevisionList(BaseModel):
    items: list[ReviewRevisionOut]


class MatchBrief(BaseModel):
    id: str
    match_date: str
    event_name: str
    home_team: str
    away_team: str


class WhistleEventBrief(BaseModel):
    whistle_time_sec: float
    start_source: StartSource


class ClipSearchItem(BaseModel):
    clip: ClipOut
    match_brief: MatchBrief
    whistle_event_brief: WhistleEventBrief | None
    review: ReviewOut | None


class SearchResultOut(BaseModel):
    items: list[ClipSearchItem]
    total: int
    page: int
    page_size: int
