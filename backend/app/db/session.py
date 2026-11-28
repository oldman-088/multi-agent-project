"""Engine factory helper accepting an explicit Settings instance."""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from backend.app.core.config import Settings
from backend.app.core.db import _attach_sqlite_pragmas, normalize_async_database_url


def create_engine(settings: Settings) -> AsyncEngine:
    """Create an isolated async SQLAlchemy engine configured for SQLite WAL or PostgreSQL."""
    url = normalize_async_database_url(settings.database_url)
    kwargs: dict[str, Any] = {"future": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"timeout": 30}
        kwargs["poolclass"] = NullPool
    engine = create_async_engine(url, **kwargs)
    _attach_sqlite_pragmas(engine, url)
    return engine
