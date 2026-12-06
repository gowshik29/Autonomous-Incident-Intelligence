"""Application configuration management using Pydantic Settings.

Enforces fail-closed secret validation outside of unit-test mode so weak or
placeholder secrets cannot accidentally be used in local or deployed services.
"""

from __future__ import annotations

import secrets
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_FORBIDDEN_SECRET_PREFIXES = (
    "CHANGE_ME",
    "replace_with",
    "secret",
    "password",
    "default",
)


class Settings(BaseSettings):
    """Typed, environment-driven application settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Application
    APP_NAME: str = "OpsPilot AI"
    APP_VERSION: str = "0.2.0"
    APP_ENV: Literal["development", "test", "production"] = "development"
    DEMO_MODE: bool = False
    LOG_LEVEL: str = "INFO"

    # Database (PostgreSQL 16 default; SQLite supported for lightweight dev/tests)
    DATABASE_URL: str = Field(
        default="sqlite+aiosqlite:///./opspilot_dev.db",
        description="SQLAlchemy async database URL.",
    )
    DB_ECHO: bool = False
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20

    # Authentication & Cryptography
    JWT_SECRET_KEY: str = Field(
        default="",
        description="HS256 signing secret for access and refresh JWTs (>= 32 chars).",
    )
    APPROVAL_HMAC_SECRET: str = Field(
        default="",
        description="Dedicated HMAC-SHA256 secret for human approval tokens (>= 32 chars).",
    )
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_MINUTES: int = 1440

    # Network & CORS
    CORS_ALLOW_ORIGINS: str = "http://localhost:5173,http://localhost:3000"
    TRUSTED_HOSTS: str = "localhost,127.0.0.1,backend,testserver"

    # Valkey (BSD-3-Clause Redis-compatible cache) & Rate Limiting
    VALKEY_URL: str = "redis://localhost:6379/0"
    RATE_LIMIT_REQUESTS_PER_MINUTE: int = 120
    RATE_LIMIT_ENABLED: bool = True

    # Local Open-Weight AI Infrastructure (used in Phase 3+)
    OLLAMA_BASE_URL: str = "http://localhost:11434"
    DEFAULT_LLM_MODEL: str = "qwen2.5:7b-instruct"
    FALLBACK_LLM_MODEL: str = "qwen2.5:3b-instruct"
    EMBEDDING_MODEL: str = "BAAI/bge-small-en-v1.5"
    RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"
    LLM_TIMEOUT_SECONDS: int = 60

    # Qdrant (Apache 2.0)
    QDRANT_URL: str = "http://localhost:6333"
    QDRANT_COLLECTION: str = "opspilot_runbooks"

    @field_validator("LOG_LEVEL")
    @classmethod
    def _normalize_log_level(cls, value: str) -> str:
        return value.upper()

    @model_validator(mode="after")
    def _validate_security_posture(self) -> Settings:
        if self.APP_ENV == "production":
            for field_name in ("JWT_SECRET_KEY", "APPROVAL_HMAC_SECRET"):
                secret = getattr(self, field_name)
                if len(secret) < 32 or any(
                    secret.lower().startswith(prefix.lower()) for prefix in _FORBIDDEN_SECRET_PREFIXES
                ):
                    raise ValueError(
                        f"{field_name} must be a non-placeholder secret of at least 32 characters in production mode."
                    )
            if self.JWT_SECRET_KEY == self.APPROVAL_HMAC_SECRET:
                raise ValueError("APPROVAL_HMAC_SECRET must be distinct from JWT_SECRET_KEY in production mode.")
        else:
            # Generate ephemeral runtime secrets in local dev/test when omitted from env
            if not self.JWT_SECRET_KEY:
                self.JWT_SECRET_KEY = secrets.token_urlsafe(48)
            if not self.APPROVAL_HMAC_SECRET:
                self.APPROVAL_HMAC_SECRET = secrets.token_urlsafe(48)
        return self

    @property
    def cors_origins_list(self) -> list[str]:
        origins = [o.strip() for o in self.CORS_ALLOW_ORIGINS.split(",") if o.strip()]
        if "*" in origins:
            raise ValueError("Wildcard '*' CORS origin is disallowed when allow_credentials=True.")
        return origins

    @property
    def trusted_hosts_list(self) -> list[str]:
        return [h.strip() for h in self.TRUSTED_HOSTS.split(",") if h.strip()]

    @property
    def is_sqlite(self) -> bool:
        return self.DATABASE_URL.startswith("sqlite")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
