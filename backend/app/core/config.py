"""Runtime settings loaded from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    """Immutable configuration snapshot for a backend instance."""

    database_url: str
    jwt_secret: str
    encryption_key: str
    allowed_origins: tuple[str, ...]
    default_autonomy_level: int
    min_userscript_version: str
    ollama_base_url: str


def get_settings() -> Settings:
    """Build settings from current environment variables with local-first defaults."""
    raw_origins = os.environ.get(
        "NEXUS_ALLOWED_ORIGINS",
        "http://127.0.0.1:3000,http://localhost:3000,http://127.0.0.1:8000,http://localhost:8000,http://mock.local",
    )
    origins = tuple(item.strip() for item in raw_origins.split(",") if item.strip())
    level_raw = os.environ.get("NEXUS_DEFAULT_AUTONOMY_LEVEL", "3")
    try:
        autonomy_level = max(0, min(3, int(level_raw)))
    except ValueError:
        autonomy_level = 3

    return Settings(
        database_url=os.environ.get("NEXUS_DATABASE_URL", "sqlite+aiosqlite:///./nexus.db"),
        jwt_secret=os.environ.get("NEXUS_JWT_SECRET", "nexus-local-dev-ephemeral-jwt-key"),
        encryption_key=os.environ.get(
            "NEXUS_ENCRYPTION_KEY",
            "nexus-local-dev-ephemeral-encryption-seed",
        ),
        allowed_origins=origins,
        default_autonomy_level=autonomy_level,
        min_userscript_version=os.environ.get("NEXUS_MIN_USERSCRIPT_VERSION", "1.0.0"),
        ollama_base_url=os.environ.get("NEXUS_OLLAMA_URL", "http://127.0.0.1:11434"),
    )
