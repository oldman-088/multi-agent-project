"""Alembic async/sync migration runner supporting SQLite and PostgreSQL.

Database selection
------------------
The migration target is ``NEXUS_DATABASE_URL`` (the same variable ``backend/app/
core/config.py`` reads), so ``alembic upgrade head`` and the running API always
agree on which database they touch. When the variable is absent, the
``sqlalchemy.url`` from ``alembic.ini`` is used — resolved relative to the working
directory, so run Alembic from ``backend/`` (as the CI job does).

Setting the *wrong* variable used to be silent: Alembic migrated the default
``./nexus.db`` and reported success, leaving the database the caller named empty.
``_warn_if_unused_database_urls()`` now logs a visible warning for the common
look-alikes. The warning is promoted to an error when ``NEXUS_ENV`` is ``test``
or ``production`` (or under ``CI``), so a misconfigured migration cannot be
mistaken for a successful one where it matters.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

import backend.app.models  # noqa: E402, F401
from backend.app.core.db import Base, normalize_async_database_url  # noqa: E402

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

LOGGER = logging.getLogger("alembic.runtime.migration")

#: Variables that look like they select the database but are ignored here. They
#: belong to other tooling (``DATABASE_URL`` is the container/orchestrator
#: convention), so setting one without ``NEXUS_DATABASE_URL`` is a mistake.
_LOOKALIKE_DATABASE_URLS = ("DATABASE_URL", "ASYNC_DATABASE_URL")


def _strict_migration_context() -> bool:
    """True when a silent fallback to ``alembic.ini`` must fail instead of warn."""
    env = os.environ.get("NEXUS_ENV", "").strip().lower()
    return env in {"test", "production"} or bool(os.environ.get("CI"))


def _warn_if_unused_database_urls() -> None:
    """Tell the caller when a database URL was set under a variable Alembic ignores."""
    if os.environ.get("NEXUS_DATABASE_URL"):
        return
    lookalikes = [name for name in _LOOKALIKE_DATABASE_URLS if os.environ.get(name)]
    if not lookalikes:
        return
    message = (
        f"{', '.join(lookalikes)} is set but Alembic migrates NEXUS_DATABASE_URL; "
        f"falling back to {config.get_main_option('sqlalchemy.url')!r} "
        f"relative to {Path.cwd()}"
    )
    if _strict_migration_context():
        raise SystemExit(f"alembic: {message}")
    LOGGER.warning("alembic: %s", message)


def _get_url() -> str:
    env_url = os.environ.get("NEXUS_DATABASE_URL")
    if env_url:
        return normalize_async_database_url(env_url)
    configured = config.get_main_option("sqlalchemy.url") or "sqlite+aiosqlite:///./nexus.db"
    return normalize_async_database_url(configured)


def run_migrations_offline() -> None:
    url = _get_url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=url.startswith("sqlite"),
    )
    with context.begin_transaction():
        context.run_migrations()


def _do_run_migrations(connection: Connection) -> None:
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        render_as_batch=connection.dialect.name == "sqlite",
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    section = config.get_section(config.config_ini_section) or {}
    section["sqlalchemy.url"] = _get_url()
    connectable = async_engine_from_config(
        section,
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(_do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    _warn_if_unused_database_urls()
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
