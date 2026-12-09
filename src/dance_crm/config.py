from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parent.parent.parent / ".env", extra="ignore"
    )

    database_url: str = "sqlite+aiosqlite:///./dance.db"
    app_timezone: str = "Europe/Minsk"
    currency: str = "BYN"
    session_ttl_days: int = 14
    cookie_secure: bool = False
    web_dist: str = "web/dist"


@lru_cache
def get_settings() -> Settings:
    return Settings()
