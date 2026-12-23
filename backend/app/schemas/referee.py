from datetime import datetime

from pydantic import BaseModel, ConfigDict, field_validator

from app.schemas.match import NonBlank


class RefereeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: NonBlank
    level: str = ""
    notes: str = ""


class RefereePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: NonBlank | None = None
    level: str | None = None
    notes: str | None = None

    @field_validator("*", mode="before")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("更新字段不能为 null")
        return value


class RefereeOut(RefereeCreate):
    id: str
    match_count: int
    created_at: datetime


class RefereeList(BaseModel):
    items: list[RefereeOut]
