from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """App settings, read from environment variables or the .env file."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "dev"
    database_url: str = "sqlite:///./dev.db"
    redis_url: str = "redis://localhost:6379/0"
    # Directory of dated tariff JSON files (ADR 0004).
    tariffs_dir: Path = REPO_ROOT / "fixtures" / "tariffs"
    # Time zone used for the default quote date.
    business_timezone: str = "Europe/Paris"


settings = Settings()
