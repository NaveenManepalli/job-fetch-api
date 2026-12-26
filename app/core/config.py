"""Settings, read from the environment or a .env file. Nothing else in the app reads the environment."""

from datetime import time
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]
DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="JOBFETCH_", env_file=ROOT / ".env", extra="ignore", env_ignore_empty=True)

    database_url: SecretStr = SecretStr(f"sqlite:///{(ROOT / 'data' / 'jobfetch.db').as_posix()}")
    host: str = "127.0.0.1"
    port: int = Field(8001, ge=1, le=65535)
    api_key: SecretStr | None = None
    allowed_hosts: Annotated[list[str], NoDecode] = ["localhost", "127.0.0.1"]
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    contact: str | None = Field(None, max_length=200, pattern=r"^[\x21-\x27\x2a-\x7e]+$")  # an email or web address; Wikidata wants to know who is asking
    update_days: Annotated[list[str], NoDecode] = ["mon", "thu"]  # empty: never by itself
    update_time: time = time(6, 0)

    @field_validator("allowed_hosts", mode="before")
    @classmethod
    def _split(cls, value: object) -> object:
        return [v.strip() for v in value.split(",") if v.strip()] if isinstance(value, str) else value

    @field_validator("update_days", mode="before")
    @classmethod
    def _days(cls, value: object) -> object:
        days = [v.strip().lower()[:3] for v in value.split(",") if v.strip()] if isinstance(value, str) else value
        if days in (["off"], ["dai"]):
            return [] if days == ["off"] else DAYS
        if not isinstance(days, list) or any(d not in DAYS for d in days):
            raise ValueError("JOBFETCH_UPDATE_DAYS must be days such as mon,thu, or daily, or off")
        return days

    @model_validator(mode="after")
    def _protect(self) -> "Settings":
        if self.api_key and len(self.api_key.get_secret_value()) < 16:
            raise ValueError("JOBFETCH_API_KEY must have at least 16 characters")
        if self.host not in LOCAL_HOSTS and not self.api_key:
            raise ValueError("set JOBFETCH_API_KEY before listening on anything but this computer")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
