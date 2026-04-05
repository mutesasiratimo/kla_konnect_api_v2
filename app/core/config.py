from functools import lru_cache
from pathlib import Path

from pydantic import EmailStr, field_validator
from pydantic_settings import BaseSettings

# Repo root (app/core/config.py → …/app/core → …/app → project root)
_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class Settings(BaseSettings):
    """Application configuration."""

    # Core metadata
    ENVIRONMENT: str | None = None
    PROJECT_NAME: str = "Digital Mobility Management Platform API v2"
    PROJECT_DESCRIPTION: str = (
        "A revised FastAPI implementation for registering automobiles operating in "
        "the city, their riders and owners, and for managing trips and subscriptions."
    )
    API_PREFIX: str = "/api/v2"

    # CORS: set in env as comma-separated string (e.g. http://localhost:5173,http://127.0.0.1:5173)
    # or leave unset to use default list (explicit origins required when allow_credentials=True)
    BACKEND_CORS_ORIGINS: str | list[str] = [
        "http://localhost:5173",
        "http://localhost:3000",
        "http://127.0.0.1:5173",
        "http://127.0.0.1:3000",
        "http://109.123.241.160",
        "http://109.123.241.160:80",
    ]

    # Database
    DATABASE_URL: str | None = None

    # Mail (aligned with legacy app, but optional for now)
    MAIL_USERNAME: str | None = None
    MAIL_PASSWORD: str | None = None
    MAIL_FROM: EmailStr | None = None
    MAIL_PORT: int | None = None
    MAIL_SERVER: str | None = None
    MAIL_FROM_NAME: str | None = "Kla Konnect"

    # Auth / security (to be wired when we port JWT and roles)
    JWT_SECRET_KEY: str | None = None
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60 * 24  # 1 day

    # SMS / DMark-style gateway
    SMS_USERNAME: str | None = None
    SMS_PASSWORD: str | None = None
    SMS_SENDER: str | None = None

    # FCM (Firebase Cloud Messaging)
    FCM_CREDENTIALS_PATH: str | None = None  # Service account JSON → HTTP v1 (device + topic)
    FCM_SERVER_KEY: str | None = None  # Legacy HTTP API key (device tokens only, if v1 path unset)

    # Web app base URL for email CTAs (e.g. https://app.example.com — no trailing slash)
    FRONTEND_APP_URL: str | None = None

    # Zabure Pay (mobile money collect/send; see app/services/zabure_pay.py)
    ZABURE_BASE_URL: str = "https://pay.zabure.com"
    ZABURE_API_KEY: str = ""
    # Optional: require this value in X-Zabure-Webhook-Secret or Authorization: Bearer … on POST …/zabure/webhook
    ZABURE_WEBHOOK_SECRET: str = ""

    # Social cross-posting (news → external channels; see app/services/socials.py)
    SOCIALS_AUTO_PUBLISH_ON_NEWS: bool = False
    """When True, publishing a news article also posts to channels with auto_publish_on_news."""

    # Incidents module
    INCIDENTS_REQUIRE_AUTH_FOR_READ: bool = False
    """If True, GET incident/category list/detail requires Bearer token."""
    INCIDENTS_REGISTER_RATE_LIMIT_PER_MINUTE: int = 30
    """Per-IP and per-user sliding window for POST /incidents/register."""

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

    @field_validator("BACKEND_CORS_ORIGINS", mode="before")
    @classmethod
    def _cors_origins_not_empty(cls, v):
        # Empty env var would block all browser origins; fall back to dev defaults.
        if v is None or (isinstance(v, str) and not v.strip()):
            return [
                "*"
                # "http://localhost:5173",
                # "http://localhost:3000",
                # "http://127.0.0.1:5173",
                # "http://127.0.0.1:3000",
            ]
        return v

    @field_validator("FCM_CREDENTIALS_PATH", mode="after")
    @classmethod
    def _resolve_fcm_credentials_path(cls, v: str | None) -> str | None:
        if v is None or not str(v).strip():
            return None
        p = Path(str(v).strip())
        if not p.is_absolute():
            p = _PROJECT_ROOT / p
        return str(p.resolve())


@lru_cache
def get_settings() -> Settings:
    return Settings()

