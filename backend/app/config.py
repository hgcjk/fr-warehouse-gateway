from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """App settings, read from environment variables or the .env file."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "dev"
    database_url: str = "postgresql+psycopg://warehouse:warehouse@localhost:5432/warehouse"
    test_database_url: str = (
        "postgresql+psycopg://warehouse:warehouse@localhost:5432/warehouse_test"
    )
    redis_url: str = "redis://localhost:6379/0"
    # Directory of dated tariff JSON files (ADR 0004).
    tariffs_dir: Path = REPO_ROOT / "fixtures" / "tariffs"
    # Time zone used for the default quote date.
    business_timezone: str = "Europe/Paris"

    # Carriers (ADR 0003). In v1 label creation goes to the local mock services.
    colissimo_base_url: str = "http://localhost:8081"
    colissimo_contract_number: str = ""
    colissimo_password: str = ""
    mondial_relay_base_url: str = "http://localhost:8082/Web_Services.asmx"
    mondial_relay_enseigne: str = ""
    mondial_relay_private_key: str = ""


settings = Settings()
