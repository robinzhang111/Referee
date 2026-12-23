from pathlib import Path

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(case_sensitive=False)

    data_dir: Path = ROOT / "data"
    files_dir: Path = ROOT / "比赛数据"
    db_path: Path | None = None
    server_port: int = Field(default=8000, ge=0, le=65535,
                             validation_alias=AliasChoices("REVIEW_PORT", "UVICORN_PORT", "server_port"))
    default_pre_roll_sec: float = Field(default=12.0, ge=0)
    default_post_roll_sec: float = Field(default=8.0, ge=0)

    def __init__(self, **values):
        super().__init__(**values)
        if "data_dir" in values and "files_dir" not in self.model_fields_set:
            self.files_dir = self.data_dir / "files"
        self.files_dir = self.files_dir.resolve()

    @property
    def log_path(self) -> Path:
        return self.data_dir / "logs" / "app.log"

    @model_validator(mode="after")
    def resolve_paths(self):
        self.data_dir = self.data_dir.resolve()
        self.db_path = (
            self.db_path.resolve() if self.db_path is not None
            else self.data_dir / "app.sqlite3"
        )
        return self
