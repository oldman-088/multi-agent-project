"""Executed test of the documented deployment upgrade/rollback path.

Task: AATM-890f4833-6eb4-49de-9593-6236c134bf07 — the production deployment
section of ``docs/DEPLOYMENT.md`` §5 (and ``docs/RUNBOOK.md`` §7) documents an
upgrade path (``alembic upgrade head``, applied by the backend entrypoint before
uvicorn starts) and a rollback path (``alembic downgrade -1`` / ``downgrade
base``, preceded by a backup). A documented procedure that is never executed is
an unverified claim (``AGENTS.md`` §2), so this module runs the exact commands
the documents prescribe — on the default local database (SQLite), which is the
configuration ``scripts/check.sh`` and the CI ``check`` job exercise — and
asserts the schema state at every stage:

* ``upgrade head`` leaves the database at the head revision with every ORM
  table (plus the Alembic bookkeeping table);
* ``downgrade base`` removes every application table and keeps only
  ``alembic_version``, so the migration chain stays addressable;
* ``upgrade head`` again restores the full schema (the second half of the
  cycle ``tests/test_postgres_parity.py`` runs against PostgreSQL 16);
* the single-step form ``downgrade -1`` (the command the documents actually
  prescribe for a one-migration rollback) also returns the database to head
  after a re-upgrade.

The cycle runs against a throwaway SQLite file in ``tmp_path`` — it never
touches ``./nexus.db`` or any other database. Each stage is executed with the
same ``alembic -c backend/alembic.ini`` invocation the entrypoint and the
documents use, with ``NEXUS_DATABASE_URL`` pointing at the scratch database.

What this module does NOT prove (recorded, not hidden): the PostgreSQL half of
the cycle is executed by ``tests/test_postgres_parity.py`` when
``NEXUS_TEST_POSTGRES_URL`` is set (CI ``check`` job), and the image-tag
rollback (``NEXUS_IMAGE_TAG`` re-tag + ``docker compose up``) plus an actual
backup/restore need a Docker host, which this delivery environment does not
have; both remain documented procedures in ``docs/DEPLOYMENT.md`` §5.5.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import sqlalchemy as sa

import backend.app.models  # noqa: F401  (registers every table on Base.metadata)
from backend.app.core.db import Base

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
ALEMBIC_INI = BACKEND_DIR / "alembic.ini"

#: The tables the migration itself creates; `alembic_version` is bookkeeping.
APPLICATION_TABLES = frozenset(Base.metadata.tables)
BOOKKEEPING_TABLE = "alembic_version"


def _run_alembic(arguments: list[str], database_url: str) -> subprocess.CompletedProcess[str]:
    """Run ``python -m alembic <arguments>`` with ``NEXUS_DATABASE_URL`` set.

    Same interpreter, same ini, same environment variable the backend
    entrypoint (``infrastructure/docker/backend-entrypoint.sh``) and the
    deployment documents use — only the database URL differs.
    """
    environment = os.environ.copy()
    environment["NEXUS_DATABASE_URL"] = database_url
    return subprocess.run(
        [sys.executable, "-m", "alembic", *arguments],
        cwd=BACKEND_DIR,
        env=environment,
        capture_output=True,
        text=True,
        check=False,
    )


def _assert_alembic_ok(result: subprocess.CompletedProcess[str], arguments: list[str]) -> None:
    assert result.returncode == 0, (
        f"alembic {' '.join(arguments)} failed with exit code {result.returncode}\n"
        f"--- stderr ---\n{result.stderr}\n--- stdout ---\n{result.stdout}"
    )


def _tables(database_url: str) -> set[str]:
    """Application + bookkeeping tables currently present in the database."""
    # `NEXUS_DATABASE_URL` uses the async `aiosqlite` dialect; the reflection
    # engine here is a plain sync one, so map the URL onto the sync driver.
    sync_url = database_url.replace("sqlite+aiosqlite:///", "sqlite:///")
    engine = sa.create_engine(sync_url)
    try:
        with engine.connect() as connection:
            return set(
                connection.exec_driver_sql(
                    "SELECT name FROM sqlite_master WHERE type = 'table'"
                ).scalars()
            )
    finally:
        engine.dispose()


def _assert_upgraded(database_url: str) -> None:
    """``upgrade head`` must leave the head revision and every ORM table."""
    current = _run_alembic(["current"], database_url)
    _assert_alembic_ok(current, ["current"])
    assert "(head)" in current.stdout, current.stdout
    assert _tables(database_url) == set(APPLICATION_TABLES) | {BOOKKEEPING_TABLE}


@pytest.fixture()
def scratch_database(tmp_path: Path) -> str:
    return f"sqlite+aiosqlite:///{tmp_path / 'nexus_rollback_check.db'}"


def test_documented_upgrade_rollback_upgrade_cycle_on_sqlite(
    scratch_database: str,
) -> None:
    """The exact cycle the deployment documents prescribe, executed end to end."""
    # 1. Upgrade: the entrypoint applies `alembic upgrade head` before uvicorn.
    upgrade = _run_alembic(["upgrade", "head"], scratch_database)
    _assert_alembic_ok(upgrade, ["upgrade", "head"])
    _assert_upgraded(scratch_database)

    # 2. Rollback to the very beginning: `alembic downgrade base`.
    downgrade = _run_alembic(["downgrade", "base"], scratch_database)
    _assert_alembic_ok(downgrade, ["downgrade", "base"])
    # Only the bookkeeping table survives, so the chain stays addressable.
    assert _tables(scratch_database) == {BOOKKEEPING_TABLE}

    # 3. Re-upgrade: the schema is fully restored.
    re_upgrade = _run_alembic(["upgrade", "head"], scratch_database)
    _assert_alembic_ok(re_upgrade, ["upgrade", "head"])
    _assert_upgraded(scratch_database)


def test_documented_single_step_downgrade_returns_to_head(scratch_database: str) -> None:
    """``alembic downgrade -1`` — the one-step rollback the documents prescribe."""
    _assert_alembic_ok(_run_alembic(["upgrade", "head"], scratch_database), ["upgrade", "head"])
    _assert_upgraded(scratch_database)

    downgrade_one = _run_alembic(["downgrade", "-1"], scratch_database)
    _assert_alembic_ok(downgrade_one, ["downgrade", "-1"])
    # One migration exists, so a single step lands back at the base revision.
    current = _run_alembic(["current"], scratch_database)
    _assert_alembic_ok(current, ["current"])
    assert BOOKKEEPING_TABLE in _tables(scratch_database)
    assert APPLICATION_TABLES.isdisjoint(_tables(scratch_database))

    # And the documented recovery command brings the schema back to head.
    _assert_alembic_ok(_run_alembic(["upgrade", "head"], scratch_database), ["upgrade", "head"])
    _assert_upgraded(scratch_database)
