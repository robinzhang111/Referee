from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictBool, field_validator

from app.schemas.analysis import PositiveSeconds, Seconds
from app.schemas.backup import BackupRequest
from app.schemas.match import NonBlank


class PipelineDefaults(BaseModel):
    model_config = ConfigDict(extra="forbid")

    auto_process_on_upload: bool = False
    auto_clip_on_upload: bool = False
    whistle_detector: str = "auto"
    possession_detector: str = "auto"
    reporting_end_detector: str = "auto"
    pre_roll_sec: Seconds = 12.0
    post_roll_sec: Seconds = 8.0
    targeted_window_radius_sec: PositiveSeconds = 90.0
    vlm_base_url: str = ""
    vlm_model: str = ""


class ResolvedPipeline(BaseModel):
    whistle_detector: str
    possession_detector: str
    reporting_end_detector: str
    weights: dict[str, bool]
    vlm_configured: bool


class PipelineDefaultsOut(PipelineDefaults):
    resolved: ResolvedPipeline


class MatchStorageOut(BaseModel):
    match_id: str
    match_date: str
    event_name: str
    home_team: str
    away_team: str
    storage_folder: str | None
    media_bytes: int
    clip_bytes: int
    total_bytes: int


class StorageSummaryOut(BaseModel):
    data_dir: str
    files_dir: str
    db_size_bytes: int
    total_files_bytes: int
    categories: dict[str, int]
    matches: list[MatchStorageOut]


class BackupFullRequest(BackupRequest):
    include_files: bool = True


class OrphanCleanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: StrictBool
    relative_paths: list[str]

    @field_validator("confirm")
    @classmethod
    def require_confirmation(cls, value):
        if not value:
            raise ValueError("必须明确确认清理")
        return value


ModelSlot = Literal["frame_mn10.onnx", "ced_tiny.onnx", "possession_det.onnx", "wasb_ball.onnx"]


class LegacyImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    legacy_dir: NonBlank
    dry_run: StrictBool = True
