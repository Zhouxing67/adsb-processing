"""Compose the settings used by the three CLI workflows."""

from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, NonNegativeInt, field_validator

from adsb_processing.airport_surface import DEFAULT_GRAPH_PATH
from adsb_processing.config import DatabaseSettings, TomlSettings, load_toml
from adsb_processing.match_pipeline.report import DEFAULT_OUTPUT_DIR
from adsb_processing.path_map import MatchConfig


class BatchSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    output_dir: Path = DEFAULT_OUTPUT_DIR
    limit: NonNegativeInt | None = None
    workers: int | None = Field(default=None, ge=1)
    progress_interval: NonNegativeInt = 100


class WorkbenchSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1, le=65535)
    open_browser: bool = True
    display_timezone: str = "Asia/Shanghai"
    match_workers: int | None = Field(default=None, ge=1)

    @field_validator("display_timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except (ValueError, ZoneInfoNotFoundError) as error:
            raise ValueError(f"Unknown display timezone: {value}") from error
        return value


class ApplicationSettings(TomlSettings):
    graph_path: Path = DEFAULT_GRAPH_PATH
    database: DatabaseSettings
    matching: MatchConfig = Field(default_factory=MatchConfig)
    batch: BatchSettings = Field(default_factory=BatchSettings)
    workbench: WorkbenchSettings = Field(default_factory=WorkbenchSettings)


def load_settings() -> ApplicationSettings:
    return load_toml(ApplicationSettings)
