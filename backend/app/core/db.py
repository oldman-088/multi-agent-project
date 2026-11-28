"""Async SQLAlchemy 2.0 database engine and session management (SQLite WAL + PostgreSQL)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import event
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase
from sqlalchemy.pool import NullPool
from starlette.requests import HTTPConnection

from backend.app.core.config import get_settings


class Base(DeclarativeBase):
    """Shared declarative base for all ORM models."""


_engine: AsyncEngine | None = None
_session_factory: async_sessionmaker[AsyncSession] | None = None
_configured_url: str | None = None


def normalize_async_database_url(url: str) -> str:
    """Ensure SQLite and PostgreSQL URLs use their async SQLAlchemy driver."""
    if url.startswith("sqlite:///") and not url.startswith("sqlite+aiosqlite:///"):
        return url.replace("sqlite:///", "sqlite+aiosqlite:///", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


def _attach_sqlite_pragmas(engine: AsyncEngine, database_url: str) -> None:
    if not database_url.startswith("sqlite"):
        return

    @event.listens_for(engine.sync_engine, "connect")
    def _set_sqlite_pragma(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


def get_engine(database_url: str | None = None) -> AsyncEngine:
    """Return (or initialize) the async SQLAlchemy engine for the active database URL."""
    global _engine, _session_factory, _configured_url
    target_url = normalize_async_database_url(
        database_url if database_url is not None else get_settings().database_url
    )
    if _engine is None or _configured_url != target_url:
        engine_kwargs: dict[str, Any] = {"future": True}
        if target_url.startswith("sqlite"):
            engine_kwargs["connect_args"] = {"timeout": 30}
            engine_kwargs["poolclass"] = NullPool
        _engine = create_async_engine(target_url, **engine_kwargs)
        _attach_sqlite_pragmas(_engine, target_url)
        _session_factory = async_sessionmaker(
            _engine,
            expire_on_commit=False,
            class_=AsyncSession,
        )
        _configured_url = target_url
    return _engine


def get_session_factory(database_url: str | None = None) -> async_sessionmaker[AsyncSession]:
    """Return the async session maker bound to the active engine."""
    get_engine(database_url)
    assert _session_factory is not None
    return _session_factory


async def dispose_engine() -> None:
    """Dispose the active engine (used between isolated acceptance tests)."""
    global _engine, _session_factory, _configured_url
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _session_factory = None
    _configured_url = None


async def init_schema(database_url: str | None = None) -> None:
    """Ensure all ORM tables exist (idempotent helper alongside Alembic migrations)."""
    import backend.app.models  # noqa: F401

    engine = get_engine(database_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def get_db_session(conn: HTTPConnection) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding an async database session (honoring app.state overrides)."""
    override_factory = getattr(conn.app.state, "session_factory", None)
    factory = override_factory if override_factory is not None else get_session_factory()
    async with factory() as session:
        yield session
