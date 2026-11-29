"""Pytest fixtures shared by the API-surface contract tests (AATM-90e02f15).

The agent, chat, and event surfaces are owned by ``backend/app/api/agents.py``,
``backend/app/api/chat.py``, and ``backend/app/api/events.py``. Their contract
tests share one isolated environment: a temporary SQLite database plus the real
FastAPI application.

Every credential used here is generated per run (``secrets`` / ``os.urandom``),
so no key, password, or token literal is committed to the repository.
"""

from __future__ import annotations

import base64
import os
import secrets
from pathlib import Path
from typing import Any

import httpx
import pytest

from backend.app.api.state import reset_services
from backend.app.core.db import dispose_engine, init_schema
from backend.app.main import create_app


@pytest.fixture()
async def api_surface_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    """Provision an isolated SQLite WAL database and the full FastAPI application."""
    db_file = tmp_path / "api_surface.db"
    monkeypatch.setenv("NEXUS_DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("NEXUS_JWT_SECRET", secrets.token_urlsafe(32))
    monkeypatch.setenv(
        "NEXUS_ENCRYPTION_KEY",
        base64.urlsafe_b64encode(os.urandom(32)).decode("ascii"),
    )
    await dispose_engine()
    reset_services()
    await init_schema()

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield {
            "app": app,
            "client": client,
            "db_file": db_file,
            "tmp_path": tmp_path,
        }

    await dispose_engine()
    reset_services()
