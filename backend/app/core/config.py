"""Runtime settings loaded from environment variables or explicit test configuration."""

from __future__ import annotations

import os
from collections.abc import Sequence
from dataclasses import dataclass, field


def _default_origins() -> tuple[str, ...]:
    raw = os.environ.get(
        "NEXUS_ALLOWED_ORIGINS",
        "http://127.0.0.1:3000,http://localhost:3000,http://127.0.0.1:8000,http://localhost:8000,http://127.0.0.1:5173,http://mock.local",
    )
    return tuple(item.strip() for item in raw.split(",") if item.strip())


@dataclass(frozen=True)
class Settings:
    """Immutable configuration snapshot for a backend instance."""

    database_url: str = "sqlite+aiosqlite:///./nexus.db"
    jwt_secret: str = "nexus-local-dev-ephemeral-jwt-key"
    encryption_key: str | None = "nexus-local-dev-ephemeral-encryption-seed"
    allowed_origins: tuple[str, ...] = field(default_factory=_default_origins)
    bridge_allowed_origins: Sequence[str] = field(default_factory=tuple)
    default_autonomy_level: int = 3
    min_userscript_version: str = "1.0.0"
    ollama_base_url: str = "http://127.0.0.1:11434"
    env: str = "development"
    access_token_ttl_seconds: int = 86_400
    refresh_token_ttl_seconds: int = 604_800


def get_settings() -> Settings:
    """Build settings from current environment variables with local-first defaults."""
    origins = _default_origins()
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
        bridge_allowed_origins=origins,
        default_autonomy_level=autonomy_level,
        min_userscript_version=os.environ.get("NEXUS_MIN_USERSCRIPT_VERSION", "1.0.0"),
        ollama_base_url=os.environ.get("NEXUS_OLLAMA_URL", "http://127.0.0.1:11434"),
        env=os.environ.get("NEXUS_ENV", "development"),
    )
