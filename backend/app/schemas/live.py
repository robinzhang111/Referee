from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.live.contracts import CaptureConfig, CaptureSourceMode, LiveSessionState, VideoEncoderKind
from app.schemas.clip import ClipWithReviewOut


Sensitivity = Literal["conservative", "balanced", "sensitive"]
RollSeconds = Annotated[float, Field(ge=0, le=CaptureConfig.ring_buffer_sec, allow_inf_nan=False)]


class LiveStartIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    match_id: str | None = None
    source_mode: CaptureSourceMode = CaptureConfig.source_mode
    video_device: str = ""
    audio_device: str = ""
    encoder: VideoEncoderKind = CaptureConfig.encoder
    record_full_match: bool = False
    pre_roll_sec: RollSeconds = CaptureConfig.pre_roll_sec
    post_roll_sec: RollSeconds = CaptureConfig.post_roll_sec
    sensitivity: Sensitivity = "balanced"
    cooldown_sec: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 3.5

    @model_validator(mode="after")
    def check_window(self):
        if not 0 < self.pre_roll_sec + self.post_roll_sec <= CaptureConfig.ring_buffer_sec:
            raise ValueError("实时片段窗口必须大于 0 且不超过环形缓存时长")
        return self


class LiveTriggerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = ""
    pre_roll_sec: RollSeconds | None = None
    post_roll_sec: RollSeconds | None = None


class LiveStatusOut(BaseModel):
    state: LiveSessionState
    session_id: str | None = None
    match_id: str | None = None
    media_id: str | None = None
    source_mode: CaptureSourceMode | None = None
    encoder: VideoEncoderKind | None = None
    record_full_match: bool = False
    buffered_sec: float = 0
    uptime_sec: float = 0
    clips_count: int = 0
    last_whistle_at: datetime | None = None
    error_message: str | None = None


class LiveDevice(BaseModel):
    id: str
    label: str
    backend: str


class LiveDevicesOut(BaseModel):
    video_devices: list[LiveDevice]
    audio_devices: list[LiveDevice]
    supports_rkmpp: bool


class LiveClipOut(ClipWithReviewOut):
    whistle_time_sec: float | None = None
    confidence: float | None = None
    is_manual_trigger: bool = False


class LiveClipList(BaseModel):
    match_id: str | None
    items: list[LiveClipOut]


class LiveDismissOut(BaseModel):
    clip_id: str
    whistle_event_id: str | None
    hard_negative_saved: bool
    hard_negative_path: str | None

