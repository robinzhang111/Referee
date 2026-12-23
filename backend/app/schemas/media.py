from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator


MediaType = Literal["video", "audio", "scoresheet", "doc"]


class MediaFileOut(BaseModel):
    id: str
    match_id: str
    media_type: MediaType
    original_name: str
    display_name: str
    source_mode: Literal["managed", "linked"] = "managed"
    external_path: str | None = None
    file_size: int
    sha256: str
    duration_sec: float | None
    fps: float | None
    width: int | None
    height: int | None
    has_audio: bool
    has_waveform: bool
    camera_label: str
    period_label: str
    notes: str
    imported_at: datetime
    stream_url: str
    download_url: str
    waveform_url: str | None


class MediaList(BaseModel):
    items: list[MediaFileOut]


class MediaUploadResponse(BaseModel):
    auto_run_id: str | None = None
    duplicate: bool
    media: MediaFileOut


class MediaLinkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_path: str
    media_type: Literal["video", "audio"] | None = None
    camera_label: str = ""
    period_label: str = ""
    notes: str = ""
    auto_process: bool = False
    auto_clip: bool = False


class MediaUpdateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    display_name: str | None = None
    camera_label: str | None = None
    period_label: str | None = None
    notes: str | None = None

    @field_validator("*", mode="before")
    @classmethod
    def reject_null(cls, value):
        if value is None:
            raise ValueError("更新字段不能为 null")
        return value


class WaveformOut(BaseModel):
    media_id: str
    duration_sec: float
    sample_interval_sec: float
    peaks: list[float]
