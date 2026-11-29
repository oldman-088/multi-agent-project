"""Shared fixtures for the workflow-slice test suite."""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

# ``apps/backend`` is the import root of the slice (``app.workflows``).  The
# suite must run from the repository root as well as from inside the slice, so
# the root is put on ``sys.path`` here instead of relying on the caller's
# working directory.
SLICE_ROOT = Path(__file__).resolve().parents[1]
if str(SLICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SLICE_ROOT))

from app.workflows.models import Base  # noqa: E402


@pytest.fixture()
def session_factory(tmp_path: Path) -> Iterator[Callable[[], Session]]:
    """Session factory bound to a fresh database.

    Uses PostgreSQL when ``NEXUS_TEST_POSTGRES_URL`` points at a disposable
    server (CI sets it against a postgres:16 service), otherwise a fresh
    on-disk SQLite file per test.
    """
    pg_url = os.environ.get("NEXUS_TEST_POSTGRES_URL")
    if pg_url:
        engine = create_engine(pg_url)
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        try:
            yield sessionmaker(bind=engine, expire_on_commit=False)
        finally:
            # Leave the table in place: dropping it here would leave the
            # alembic version table claiming the revision is applied, and the
            # migration round-trip gate would then fail on the reused server.
            engine.dispose()
        return
    engine = create_engine(f"sqlite:///{tmp_path / 'workflows.db'}", connect_args={"timeout": 30})
    Base.metadata.create_all(engine)
    try:
        yield sessionmaker(bind=engine, expire_on_commit=False)
    finally:
        engine.dispose()
