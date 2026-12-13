import os
from decimal import Decimal
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

# In containers the repository layout differs; the Dockerfile sets REPO_ROOT=/app.
_ENV_REPO_ROOT = os.environ.get("REPO_ROOT")
REPO_ROOT = (
    Path(_ENV_REPO_ROOT).resolve()
    if _ENV_REPO_ROOT
    else Path(__file__).resolve().parents[2]
)

DEFAULT_JWT_SECRET = "dev-only-change-me"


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

    # Sender (warehouse) address printed on shipping labels.
    warehouse_name: str = "Entrepot Demo"
    warehouse_company: str = "ENTREPOT DEMO"
    warehouse_line1: str = "12 rue des Docks"
    warehouse_postcode: str = "93200"
    warehouse_city: str = "Saint-Denis"
    warehouse_phone: str = "0102030405"

    # Carriers (ADR 0003). In v1 label creation goes to the local mock services.
    colissimo_base_url: str = "http://localhost:8081"
    colissimo_contract_number: str = ""
    colissimo_password: str = ""
    mondial_relay_base_url: str = "http://localhost:8082/Web_Services.asmx"
    mondial_relay_enseigne: str = ""
    mondial_relay_private_key: str = ""

    # La Poste Suivi v2 tracking API (module 4); the local mock listens on 8083.
    laposte_suivi_base_url: str = "http://localhost:8083"
    laposte_okapi_key: str = ""
    # One process-wide token bucket shared by the poller and manual refreshes.
    laposte_rate_per_second: float = 2.0
    laposte_rate_burst: int = 4

    # Carrier protection (ADR 0003). One token bucket per carrier, in-process.
    carrier_rate_per_second: float = 2.0
    carrier_rate_burst: int = 4
    # Per-carrier rate overrides keyed by carrier code; set as JSON in the env.
    carrier_rate_overrides: dict[str, float] = Field(default_factory=dict)
    # Pickup-point search cache lifetime (24 h).
    pickup_cache_ttl_seconds: int = 86400
    # Fallback (ADR 0003): switch automatically when the extra cost is within the
    # absolute EUR amount or the ratio of the failed price; otherwise ask the user.
    fallback_max_extra_eur: Decimal = Decimal("1.00")
    fallback_max_extra_ratio: Decimal = Decimal("0.10")

    # Background tracking poll. Off by default so tests and the API stay quiet.
    enable_scheduler: bool = False
    # Business days without a new event before the "stale" alert opens.
    tracking_stale_business_days: int = 3

    # Structured logging. JSON is enabled in production (deploy/docker-compose.prod.yml).
    log_level: str = "INFO"
    log_json: bool = False

    # Demo data reset: when enabled, truncate and reseed every day at this hour
    # (Europe/Paris). Off by default; the production demo stack turns it on.
    demo_daily_reset: bool = False
    demo_reset_hour: int = Field(default=4, ge=0, le=23)

    # Authentication (ADR 0005): admin JWT login and merchant API keys.
    # Change the secret (long random string) in production.
    jwt_secret: str = DEFAULT_JWT_SECRET
    jwt_ttl_minutes: int = 480
    # Demo accounts, "username:password:role" separated by commas. Inserted at startup
    # when missing; the same list still backs the login fallback.
    demo_users: str = "viewer:demo:viewer,operator:demo:operator"
    # Bootstrap administrator, "username:password"; empty skips creating it.
    # Change the default password in production.
    bootstrap_admin: str = "admin:demo"
    # Merchant API keys, "key:merchant_code" separated by commas; empty disables it.
    # Keys created through POST /merchants live in the database and take precedence.
    merchant_api_keys: str = ""
    # Allowed CORS origins separated by commas; empty disables the middleware.
    cors_origins: str = ""
    # Failed and successful login attempts allowed per client IP and minute.
    login_rate_per_minute: int = 10


settings = Settings()


def check_production_secret(settings: Settings) -> None:
    """Refuse to start in production with the demo JWT secret."""
    if settings.app_env == "production" and settings.jwt_secret == DEFAULT_JWT_SECRET:
        raise RuntimeError(
            "JWT_SECRET must be changed to a long random string when APP_ENV=production"
        )
