"""Application configuration loaded from environment variables."""

from functools import lru_cache
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse
from zoneinfo import ZoneInfo

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def normalize_async_database_url(url: str) -> tuple[str, dict]:
    """Convert standard postgres URLs into asyncpg URLs and extract SSL args."""
    connect_args: dict = {}
    if url.startswith("postgres://"):
        url = "postgresql+asyncpg://" + url[len("postgres://") :]
    elif url.startswith("postgresql://") and "+asyncpg" not in url:
        url = "postgresql+asyncpg://" + url[len("postgresql://") :]

    if url.startswith("postgresql+asyncpg://"):
        parsed = urlparse(url)
        query = parse_qs(parsed.query)
        sslmode = query.pop("sslmode", [None])[0]
        query.pop("channel_binding", None)
        if sslmode in ("require", "verify-ca", "verify-full"):
            connect_args["ssl"] = "require"
        new_query = urlencode({k: v[0] for k, v in query.items()})
        url = urlunparse(parsed._replace(query=new_query))
    return url, connect_args


class Settings(BaseSettings):
    """Strongly typed runtime settings for LifeOS AI."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Telegram
    bot_token: str = Field(default="", alias="BOT_TOKEN")
    telegram_admin_id: int = Field(default=0, alias="TELEGRAM_ADMIN_ID")
    bot_mode: str = Field(default="polling", alias="BOT_MODE")  # polling | webhook
    webhook_base_url: str = Field(default="", alias="WEBHOOK_BASE_URL")
    webhook_secret: str = Field(default="lifeos-dev-secret", alias="WEBHOOK_SECRET")

    # AI
    openai_api_key: str = Field(default="", alias="OPENAI_API_KEY")
    openai_model: str = Field(default="gpt-4o-mini", alias="OPENAI_MODEL")

    # Database & Cache
    database_url: str = Field(
        default="sqlite+aiosqlite:///./lifeos.db", alias="DATABASE_URL"
    )
    redis_url: str = Field(default="", alias="REDIS_URL")

    # Optional Integrations
    github_token: str = Field(default="", alias="GITHUB_TOKEN")
    google_calendar_credentials_json: str = Field(
        default="", alias="GOOGLE_CALENDAR_CREDENTIALS_JSON"
    )
    weather_city: str = Field(default="New Delhi", alias="WEATHER_CITY")

    # Runtime
    timezone: str = Field(default="Asia/Kolkata", alias="TIMEZONE")
    environment: str = Field(default="development", alias="ENVIRONMENT")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    rate_limit_per_minute: int = Field(default=30, alias="RATE_LIMIT_PER_MINUTE")
    uptime_check_interval_seconds: int = Field(
        default=300, alias="UPTIME_CHECK_INTERVAL_SECONDS"
    )

    @property
    def default_tz(self) -> ZoneInfo:
        """Return validated ZoneInfo instance for default timezone."""
        return ZoneInfo(self.timezone)

    @property
    def async_database_url(self) -> str:
        """Return SQLAlchemy async-compatible database URL."""
        url, _ = normalize_async_database_url(self.database_url)
        return url

    @property
    def database_connect_args(self) -> dict:
        """Return driver-specific connect arguments."""
        _, args = normalize_async_database_url(self.database_url)
        return args

    @property
    def webhook_url(self) -> str:
        """Full Telegram webhook URL."""
        base = self.webhook_base_url.rstrip("/")
        return f"{base}/webhook/telegram" if base else ""


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
