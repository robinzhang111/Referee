from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints, field_validator, model_validator


MatchFormat = Literal["5v5", "3v3"]
OfficialRole = Literal["CC", "U1", "U2"]
NonBlank = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class MatchFields(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match_format: MatchFormat
    match_date: date
    match_time: str = ""
    event_name: str = ""
    group_name: str = ""
    game_number: str = ""
    home_team: NonBlank
    away_team: NonBlank
    score: str = ""
    winner: str = ""
    foul_counts: str = ""
    tdu_notes: str = ""
    special_incidents: str = ""
    notes: str = ""


class MatchCreate(MatchFields):
    officials: dict[OfficialRole, str] = {}

    @model_validator(mode="after")
    def validate_officials(self):
        if self.match_format == "3v3" and self.officials.get("U2", "").strip():
            raise ValueError("3v3 比赛不能安排 U2")
        return self


class MatchPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match_format: MatchFormat | None = None
    match_date: date | None = None
    match_time: str | None = None
    event_name: str | None = None
    group_name: str | None = None
    game_number: str | None = None
    home_team: NonBlank | None = None
    away_team: NonBlank | None = None
    score: str | None = None
    winner: str | None = None
    foul_counts: str | None = None
    tdu_notes: str | None = None
    special_incidents: str | None = None
    notes: str | None = None
    officials: dict[OfficialRole, str] | None = None

    @field_validator("*", mode="before")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("更新字段不能为 null")
        return value


class OfficialOut(BaseModel):
    referee_id: str
    name: str


class MatchSummary(MatchFields):
    id: str
    storage_folder: str | None
    storage_path: str | None
    officials: dict[OfficialRole, OfficialOut]
    media_count: int
    clip_count: int
    reviewed_clip_count: int
    created_at: datetime
    updated_at: datetime


class MatchList(BaseModel):
    items: list[MatchSummary]
    total: int
