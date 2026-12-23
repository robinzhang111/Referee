from pydantic import BaseModel, ConfigDict

from app.schemas.match import NonBlank


class TagCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_name: NonBlank
    name: NonBlank


class TagOut(TagCreate):
    model_config = ConfigDict(from_attributes=True, extra="forbid")

    id: str
    sort_order: int
    is_builtin: bool


class TagGroup(BaseModel):
    group_name: str
    tags: list[TagOut]


class TagList(BaseModel):
    groups: list[TagGroup]
