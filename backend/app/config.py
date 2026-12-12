from functools import lru_cache
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # Required
    database_url: str

    # Optional with safe defaults
    app_name: str = "RuleCoach"
    ntfy_base_url: str = "https://ntfy.sh"
    ntfy_timeout_seconds: float = 5.0
    ntfy_topic: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )


@lru_cache # rather than opening env on disk on every call on api it stored settings object in ram
def get_settings() -> Settings:
    return Settings()  # type: ignore


settings = get_settings()

