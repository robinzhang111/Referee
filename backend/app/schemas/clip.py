from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.analysis import Seconds


class ClipInterval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_sec: Seconds
    end_sec: Seconds

    @model_validator(mode="after")
    def validate_interval(self):
        if self.start_sec >= self.end_sec:
            raise ValueError("必须满足 start_sec < end_sec")
        return self


class ClipCreateIn(ClipInterval):
    match_id: str
    media_id: str
    whistle_event_id: str | None = None
    title: str = ""


class ClipRecutIn(ClipInterval):
    title: str = ""


class ClipMergeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: str
    event_ids: list[str] = Field(min_length=2)
    title: str | None = None


class ClipBatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    media_id: str
    event_ids: list[str] = Field(default_factory=list)
    skip_existing: bool = True


class ClipBatchOut(BaseModel):
    job_id: str
    queued_count: int


class ClipSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    clip_ids: list[str] = Field(min_length=1)


class ClipBatchDeleteOut(BaseModel):
    deleted_count: int
    deleted_ids: list[str]
    missing_ids: list[str]


class ClipOut(BaseModel):
    id: str
    match_id: str
    media_id: str
    whistle_event_id: str | None
    title: str
    start_sec: float
    end_sec: float
    status: Literal["pending", "ready", "failed"]
    created_at: datetime
    filename: str
    download_url: str
    stream_url: str
    thumbnail_url: str


class ClipWithReviewOut(ClipOut):
    review: dict | None = None


class ClipRecutOut(ClipOut):
    sha256: str


class ClipList(BaseModel):
    items: list[ClipWithReviewOut]


class ClipKeyframeOut(BaseModel):
    id: str
    clip_id: str
    frame_sec: float
    caption: str
    image_url: str
    created_at: datetime


class ClipKeyframeList(BaseModel):
    items: list[ClipKeyframeOut]
