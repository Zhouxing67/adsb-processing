"""Application configuration loaded from the local TOML file."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict, TomlConfigSettingsSource

CONFIG_FILE = Path("config.local.toml")


class DatabaseSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dsn: str

    @field_validator("dsn")
    @classmethod
    def validate_dsn(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("database.dsn must be a non-empty PostgreSQL connection string")
        return cleaned


class TomlSettings(BaseSettings):
    model_config = SettingsConfigDict(toml_file=CONFIG_FILE, extra="forbid")

    @classmethod
    def settings_customise_sources(
        cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings,
    ):
        return (TomlConfigSettingsSource(settings_cls),)


def load_toml[T: TomlSettings](model: type[T]) -> T:
    if not CONFIG_FILE.is_file():
        raise ValueError(
            "Missing config.local.toml. Copy config.example.toml and set [database].dsn."
        )
    return model()
