from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.match import NonBlank


class BackupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_dir: NonBlank


class BackupOut(BaseModel):
    backup_db_path: str
    integrity: Literal["ok"]
    foreign_keys: Literal["ok"]
    sha256: str


class HealthOut(BaseModel):
    status: Literal["ok"]
    db_ready: bool
    version: str
