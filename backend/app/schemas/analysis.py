from datetime import datetime
import math
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


Seconds = Annotated[float, Field(ge=0, allow_inf_nan=False)]
PositiveSeconds = Annotated[float, Field(gt=0, allow_inf_nan=False)]
EventStatus = Literal["pending", "confirmed", "clipped", "dismissed"]
EndSource = Literal["ai_reporting", "vlm_reporting", "fallback", "manual"]
WhistleSensitivity = Literal["conservative", "balanced", "sensitive"]


def _validate_merge_gap(values):
    if "merge_play_gap_sec" in values:
        gap = values["merge_play_gap_sec"]
        if isinstance(gap, bool) or not isinstance(gap, (int, float)) or not 0 <= gap < math.inf:
            raise ValueError("merge_play_gap_sec 必须是有限非负秒数")


class DetectorInfoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    version: str
    kind: Literal["whistle", "possession", "reporting_end"]
    description: str
    default_params: dict


class DetectorList(BaseModel):
    whistle: list[DetectorInfoOut]
    possession: list[DetectorInfoOut]
    reporting_end: list[DetectorInfoOut]


class TargetedWindow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    center_sec: Seconds
    radius_sec: PositiveSeconds | None = None
    label: str = ""


class TargetedSearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    windows: list[TargetedWindow] = Field(min_length=1, max_length=20)
    whistle_detector: str = "auto"
    sensitivity: WhistleSensitivity | None = None
    params: dict = Field(default_factory=dict)

    @field_validator("params")
    @classmethod
    def validate_options(cls, values):
        _validate_merge_gap(values)
        if "whistle_params" in values and not isinstance(values["whistle_params"], dict):
            raise ValueError("whistle_params 必须为对象")
        return values


class RefineBoundariesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_ids: list[str] = Field(min_length=1)
    possession_detector: str = "auto"
    reporting_end_detector: str = "auto"
    use_vlm: bool = False
    table_zone: list[Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]] | None = Field(
        default=None, min_length=4, max_length=4,
    )
    pre_roll_sec: Seconds | None = None
    post_roll_sec: Seconds | None = None
    auto_clip: bool = False

    @field_validator("table_zone")
    @classmethod
    def validate_zone(cls, zone):
        if zone is not None and not (zone[0] < zone[2] and zone[1] < zone[3]):
            raise ValueError("记录台区域必须有正面积")
        return zone


class AnalysisRunCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_type: Literal["whistle", "possession", "full"] = "full"
    whistle_detector: str = "baseline_narrowband"
    possession_detector: str | None = "fallback_window"
    auto_clip: bool = False
    params: dict = Field(default_factory=dict)
    sensitivity: WhistleSensitivity | None = None

    @field_validator("params")
    @classmethod
    def validate_options(cls, values):
        _validate_merge_gap(values)
        for name in ("pre_roll_sec", "post_roll_sec"):
            if name in values:
                value = values[name]
                if (isinstance(value, bool) or not isinstance(value, (int, float))
                        or not math.isfinite(value) or value < 0):
                    raise ValueError(f"{name} 必须是有限非负秒数")
        for name in ("whistle_params", "possession_params"):
            if name in values and not isinstance(values[name], dict):
                raise ValueError(f"{name} 必须为对象")
        return values


class AnalysisRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    media_id: str
    run_type: Literal["whistle", "possession", "full"]
    detector_name: str
    detector_version: str
    status: Literal["queued", "running", "completed", "failed"]
    progress: float
    error_message: str
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class AnalysisRunList(BaseModel):
    items: list[AnalysisRunOut]


class WhistleEventCreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    whistle_time_sec: Seconds
    suggested_start_sec: Seconds | None = None
    suggested_end_sec: Seconds | None = None
    end_offset_sec: Seconds | None = None

    @field_validator("*", mode="before")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("字段不能为 null")
        return value


class WhistleEventUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suggested_start_sec: Seconds | None = None
    suggested_end_sec: Seconds | None = None
    end_offset_sec: Seconds | None = None
    status: EventStatus | None = None

    @field_validator("*", mode="before")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("更新字段不能为 null")
        return value


class WhistleBatchDismissIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_ids: list[str] = Field(min_length=1)


class WhistleBatchDismissOut(BaseModel):
    dismissed_count: int
    deleted_clips_count: int
    event_ids: list[str]
    missing_ids: list[str]


class WhistleEventOut(BaseModel):
    id: str
    run_id: str | None
    media_id: str
    source: Literal["auto", "manual"]
    whistle_time_sec: float
    confidence: float | None
    suggested_start_sec: float
    start_source: Literal["ai_possession", "fallback", "manual"]
    suggested_end_sec: float
    end_source: EndSource = "fallback"
    end_offset_sec: float
    status: EventStatus
    evidence: dict
    clip_id: str | None
    created_at: datetime


class WhistleEventList(BaseModel):
    items: list[WhistleEventOut]


class TargetedSearchOut(WhistleEventList):
    run: AnalysisRunOut
    searched_windows: list[tuple[float, float]]
