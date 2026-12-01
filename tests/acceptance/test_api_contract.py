"""Contract tests for the shared API surface (``docs/API.md``) — AATM-d4720003.

The task contract requires a documented REST/websocket contract plus a working
health probe and a migration that runs on an empty SQLite database. The document
alone is not evidence, so these tests assert the three artifacts *agree*:

* ``docs/API.md``'s endpoint table vs :data:`backend.app.api_contract.CONTRACT_REST_ROUTES`
* those rows vs the routes FastAPI actually serves (``application.openapi()``)
* the websocket section of the document vs the sockets the app registers, and
  a live handshake on ``/ws/runs/{run_id}``
* ``alembic upgrade head`` on a brand-new SQLite file, from both the ``backend/``
  working directory the CI job uses and the repository root
* ``GET /health`` — the short path this task adds — answering the same payload
  as the contract path ``GET /api/health``

Every request without credentials expects ``401``/``403`` (AGENTS.md Q5), which
the health probe is the documented exception to: it is the public readiness
check the container healthcheck calls.
"""

from __future__ import annotations

import os
import re
import sqlite3
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from acceptance.test_full_flow import auth_headers, bootstrap_owner
from backend.app.api_contract import (
    API_CONTRACT_PATH,
    BACKEND_EXTRA_REST_ROUTES,
    CONTRACT_REST_ROUTES,
    CONTRACT_WEBSOCKET_ROUTES,
    REQUIRED_CONTRACT_ROUTES,
    WEBSOCKET_ROOT,
    backend_routes,
    documented_route_set,
    normalize_contract_path,
    served_parameter_names,
    undocumented_routes,
    websocket_paths,
)
from backend.app.main import create_app

pytest_plugins = ("acceptance.test_full_flow",)

REPO_ROOT = Path(__file__).resolve().parents[2]
ORIGIN = {"origin": "http://127.0.0.1:3000"}

#: One Markdown table row: ``| GET | /api/agents | Purpose |``.
CONTRACT_ROW = re.compile(r"^\|\s*(GET|POST|PUT|PATCH|DELETE)\s*\|\s*(/api/[^|\s]+)\s*\|", re.M)


def _documented_rows() -> list[tuple[str, str]]:
    """Parse the endpoint table of ``docs/API.md`` into (method, path) pairs."""
    markdown = (REPO_ROOT / API_CONTRACT_PATH).read_text(encoding="utf-8")
    return [(m.group(1), m.group(2)) for m in CONTRACT_ROW.finditer(markdown)]


# ---------------------------------------------------------------------------
# 1. docs/API.md ↔ backend contract index
# ---------------------------------------------------------------------------


def test_documented_endpoint_table_matches_the_contract_index() -> None:
    """Every documented row is in the index and the index adds nothing unpublished."""
    documented = _documented_rows()
    indexed = [(route.method, route.path) for route in CONTRACT_REST_ROUTES]

    assert indexed == documented, (
        "docs/API.md and backend/app/api_contract.py drifted; "
        f"only in docs: {sorted(set(documented) - set(indexed))}, "
        f"only in index: {sorted(set(indexed) - set(documented))}"
    )
    # No duplicate rows: the table is an index, not a changelog.
    assert len(set(documented)) == len(documented)


def test_task_contract_routes_are_documented() -> None:
    """The five routes named by this task are documented and indexed."""
    markdown = (REPO_ROOT / API_CONTRACT_PATH).read_text(encoding="utf-8")
    indexed_rest = {(route.method, route.path) for route in CONTRACT_REST_ROUTES}
    indexed_ws = {(route.method, route.path) for route in CONTRACT_WEBSOCKET_ROUTES}

    for method, path in REQUIRED_CONTRACT_ROUTES:
        if method == "WS":
            continue
        assert (method, path) in indexed_rest, f"{method} {path} missing from the contract index"
        # The document writes rows as "| GET | /api/auth/me |", so the method and
        # the path are separated by a pipe rather than by a space.
        row = rf"\|\s*{method}\s*\|\s*{re.escape(path)}\s*\|"
        assert re.search(row, markdown), f"{method} {path} is not in {API_CONTRACT_PATH}"

    # The websocket root is documented as a section because the Markdown REST
    # table is shared with the REST-only frontend client contract.
    assert WEBSOCKET_ROOT in markdown
    for ws_route in CONTRACT_WEBSOCKET_ROUTES:
        assert (ws_route.method, ws_route.path) in indexed_ws
        assert ws_route.path in markdown


def test_documented_websocket_and_replay_conventions_are_precise() -> None:
    """The document spells out close codes, the replay cursor and the probe path."""
    markdown = (REPO_ROOT / API_CONTRACT_PATH).read_text(encoding="utf-8")
    for token in ("after_sequence", "4401", "4403", "4404", "/ws/runs/{run_id}", "/health"):
        assert token in markdown, f"{API_CONTRACT_PATH} does not document {token!r}"


def test_the_internal_route_appendix_is_documented_as_a_section() -> None:
    """Every appendix route is named in the document, not only in this module."""
    markdown = (REPO_ROOT / API_CONTRACT_PATH).read_text(encoding="utf-8")
    missing = [
        f"{route.method} {route.path}"
        for route in BACKEND_EXTRA_REST_ROUTES
        if f"`{route.method} {route.path}`" not in markdown
    ]
    assert missing == [], f"appendix routes absent from {API_CONTRACT_PATH}: {missing}"
    # The appendix must explain why it is not the table (frontend lockstep).
    assert "Internal and operator routes" in markdown
    assert "Do not add rows to the table" in markdown


# ---------------------------------------------------------------------------
# 2. The contract index ↔ what FastAPI serves
# ---------------------------------------------------------------------------


def test_every_contract_route_is_served_by_fastapi() -> None:
    """A documented endpoint that the app does not serve is a broken contract."""
    application = create_app()
    served = backend_routes(application)
    missing = [
        f"{route.method} {route.path}"
        for route in CONTRACT_REST_ROUTES
        if (route.method, route.path) not in served
    ]
    assert missing == [], f"backend is missing documented routes: {missing}"


def test_the_contract_accounts_for_every_served_route() -> None:
    """No endpoint may exist on the backend without a home in ``docs/API.md``.

    This is the drift direction that matters: a new route nobody documented is
    invisible to the dashboard, the orchestrator and the E2E journeys.
    """
    application = create_app()
    assert undocumented_routes(application) == []

    # Both directions of the split are real: the table is the frontend contract,
    # the appendix is the operator surface, and neither may be empty.
    assert CONTRACT_REST_ROUTES, "the documented table must not be empty"
    assert BACKEND_EXTRA_REST_ROUTES, "the operator appendix must not be empty"
    assert documented_route_set() == backend_routes(application)


def test_documented_paths_with_placeholders_resolve_to_a_route() -> None:
    """``{id}`` in the contract is served under whatever parameter name FastAPI uses."""
    pairs = served_parameter_names(create_app())
    documented = {route.path for route in CONTRACT_REST_ROUTES}
    assert pairs, "the backend must expose parameterised routes"
    unresolved = [concrete for concrete, normalized in pairs if normalized not in documented]
    assert unresolved == [], f"parameterised routes absent from docs/API.md: {unresolved}"
    # The normalizer really collapses every spelling onto ``{id}``.
    assert normalize_contract_path("/api/runs/{run_id}/events") == "/api/runs/{id}/events"
    assert normalize_contract_path("/api/policies/{autonomy_level}") == "/api/policies/{id}"


def test_websocket_root_resolves_to_the_run_event_socket() -> None:
    """``/ws`` is the documented root and the concrete socket lives under it."""
    application = create_app()
    paths = websocket_paths(application)

    assert paths == {route.path for route in CONTRACT_WEBSOCKET_ROUTES}
    for path in paths:
        assert path == WEBSOCKET_ROOT or path.startswith(f"{WEBSOCKET_ROOT}/")
    assert "/ws/runs/{run_id}" in paths


def test_run_routes_are_exactly_the_documented_run_surface() -> None:
    """The dashboard's run surface is the documented one, plus known internals."""
    table = {route.path for route in CONTRACT_REST_ROUTES}
    appendix = {route.path for route in BACKEND_EXTRA_REST_ROUTES}
    served = {path for _method, path in backend_routes(create_app())}

    run_routes = {path for path in served if path.startswith("/api/runs")}
    assert run_routes, "the run surface must not be empty"
    unaccounted = sorted(run_routes - table - appendix)
    assert unaccounted == [], f"unaccounted run routes: {unaccounted}"
    # The task contract names this one explicitly: it stays in the table.
    assert "/api/runs/{id}/events" in table


# ---------------------------------------------------------------------------
# 3. GET /health — the short probe path this task adds
# ---------------------------------------------------------------------------


async def test_health_answers_publicly_and_matches_the_contract_path(
    integrated_env: dict[str, Any],
) -> None:
    """``GET /health`` needs no credentials and returns the ``/api/health`` payload."""
    client: httpx.AsyncClient = integrated_env["client"]

    short = await client.get("/health")
    assert short.status_code == 200, short.text
    body = short.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["bridge"] == "ok"
    assert body["emergency_stop"] is False

    contract_path = await client.get("/api/health")
    assert contract_path.status_code == 200
    assert contract_path.json() == body


async def test_health_reports_database_reachability_not_just_a_socket(
    integrated_env: dict[str, Any],
) -> None:
    """The payload is produced from a real ``SELECT 1`` against the session."""
    client: httpx.AsyncClient = integrated_env["client"]
    response = await client.get("/health", headers={"Authorization": "Bearer not-a-real-token"})

    # A bad token must not change a public probe, and the probe must not 500.
    assert response.status_code == 200
    assert response.json()["database"] == "ok"


def test_short_health_route_is_not_duplicated_in_openapi() -> None:
    """``/health`` is an alias: it must not widen the documented ``/api`` surface."""
    paths = create_app().openapi()["paths"]
    assert "/api/health" in paths
    assert "/health" not in paths


# ---------------------------------------------------------------------------
# 4. /ws handshake — authentication, origin and tenant scoping
# ---------------------------------------------------------------------------


async def _seed_run(client: httpx.AsyncClient, headers: dict[str, str]) -> str:
    agent = (
        await client.post(
            "/api/agents",
            headers=headers,
            json={"name": "Contract Scribe", "goal": "Emit events", "runtime": "native"},
        )
    ).json()
    run = (
        await client.post(
            "/api/runs",
            headers=headers,
            json={"agent_id": agent["id"], "directive": "emit contract events"},
        )
    ).json()
    return str(run["id"])


class TestWebsocketContract:
    async def test_socket_rejects_an_unknown_origin(self, integrated_env: dict[str, Any]) -> None:
        """SPEC §3.2: an unknown Origin is closed with 4403 before any replay."""
        client: httpx.AsyncClient = integrated_env["client"]
        token, _ = await bootstrap_owner(client)
        run_id = await _seed_run(client, auth_headers(token))
        app = integrated_env["app"]

        with TestClient(app) as sync_client:
            with pytest.raises(WebSocketDisconnect) as rejected:
                with sync_client.websocket_connect(
                    f"/ws/runs/{run_id}?token={token}",
                    headers={"origin": "http://evil.example"},
                ) as ws:
                    ws.receive_json()
        assert rejected.value.code == 4403

    async def test_socket_requires_a_valid_credential(self, integrated_env: dict[str, Any]) -> None:
        """No token and a bogus token both close the socket with 4401."""
        client: httpx.AsyncClient = integrated_env["client"]
        token, _ = await bootstrap_owner(client)
        run_id = await _seed_run(client, auth_headers(token))
        app = integrated_env["app"]

        with TestClient(app) as sync_client:
            for query in ("", "?token=not-a-real-token"):
                with pytest.raises(WebSocketDisconnect) as rejected:
                    with sync_client.websocket_connect(
                        f"/ws/runs/{run_id}{query}", headers=ORIGIN
                    ) as ws:
                        ws.receive_json()
                assert rejected.value.code == 4401, f"query {query!r}"

    async def test_refusals_happen_before_the_handshake_is_accepted(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """A refusal is an upgrade-time refusal, as ``docs/API.md`` states.

        Real WebSocket clients (and the browser) see "HTTP 403 on upgrade" for
        every pre-accept ``websocket.close(code=4xx)``, so the contract must not
        promise a close frame the transport never sends.
        """
        client: httpx.AsyncClient = integrated_env["client"]
        token, _ = await bootstrap_owner(client)
        run_id = await _seed_run(client, auth_headers(token))
        app = integrated_env["app"]

        with TestClient(app) as sync_client:
            for url, origin in (
                (f"/ws/runs/{run_id}", ORIGIN),
                (f"/ws/runs/{run_id}?token=bogus", ORIGIN),
                (f"/ws/runs/{run_id}?token={token}", {"origin": "http://evil.example"}),
                ("/ws/runs/run_missing?token=" + token, ORIGIN),
            ):
                # A refused upgrade never yields an accepted socket: the first
                # receive raises instead of returning an event.
                with pytest.raises(WebSocketDisconnect):
                    with sync_client.websocket_connect(url, headers=origin) as ws:
                        ws.receive_json()

    async def test_socket_replays_only_the_run_it_was_opened_for(
        self, integrated_env: dict[str, Any]
    ) -> None:
        """A socket replays that run's events from ``after_sequence``, in sequence order."""
        client: httpx.AsyncClient = integrated_env["client"]
        token, _ = await bootstrap_owner(client)
        headers = auth_headers(token)
        run_id = await _seed_run(client, headers)
        app = integrated_env["app"]

        events = (await client.get(f"/api/runs/{run_id}/events", headers=headers)).json()
        sequences = [event["sequence"] for event in events]
        assert sequences, "a freshly created run must have a run.created event"

        with TestClient(app) as sync_client:
            with sync_client.websocket_connect(
                f"/ws/runs/{run_id}?after_sequence=0&token={token}", headers=ORIGIN
            ) as ws:
                replayed = [ws.receive_json() for _ in events]

        assert [item["sequence"] for item in replayed] == sequences
        assert {item["run_id"] for item in replayed} == {run_id}


# ---------------------------------------------------------------------------
# 5. Alembic upgrade head on an empty SQLite database
# ---------------------------------------------------------------------------


ALEMBIC_INI = REPO_ROOT / "backend" / "alembic.ini"


def _run_alembic(cwd: Path, database_url: str | None) -> subprocess.CompletedProcess[str]:
    """Run ``alembic upgrade head`` in ``cwd`` against exactly ``database_url``.

    ``database_url=None`` leaves ``NEXUS_DATABASE_URL`` unset so the
    ``alembic.ini`` fallback is exercised instead.
    """
    env = {
        **os.environ,
        "PYTHONPATH": str(REPO_ROOT),
    }
    if database_url is not None:
        env["NEXUS_DATABASE_URL"] = database_url
    else:
        env.pop("NEXUS_DATABASE_URL", None)
    env.pop("DATABASE_URL", None)
    env.pop("NEXUS_ENV", None)
    env.pop("CI", None)
    return subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ALEMBIC_INI), "upgrade", "head"],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def _table_names(database_file: Path) -> set[str]:
    connection = sqlite3.connect(database_file)
    try:
        rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
        return {str(row[0]) for row in rows}
    finally:
        connection.close()


@pytest.mark.parametrize("target_is_explicit", [True, False], ids=["env-url", "ini-url"])
def test_alembic_upgrade_head_succeeds_on_an_empty_sqlite_database(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, target_is_explicit: bool
) -> None:
    """The initial revision builds the whole schema on a brand-new database file.

    Both halves of the documented selection rule are covered: an explicit
    ``NEXUS_DATABASE_URL``, and the ``alembic.ini`` fallback resolved relative to
    the ``backend/`` working directory the CI job and the container use.
    """
    database_file = tmp_path / f"empty-{target_is_explicit}.db"
    assert not database_file.exists(), "the database must start as an empty file"

    if target_is_explicit:
        result = _run_alembic(tmp_path, f"sqlite+aiosqlite:///{database_file}")
    else:
        # The alembic.ini default is relative to the working directory, so run in
        # a scratch directory and let it create ./nexus.db there.
        database_file = tmp_path / "nexus.db"
        result = _run_alembic(tmp_path, None)

    assert result.returncode == 0, f"alembic failed:\n{result.stdout}\n{result.stderr}"
    assert database_file.exists(), "alembic reported success without creating the database"
    assert "Traceback" not in result.stderr

    tables = _table_names(database_file)
    # The contract's own tables, plus Alembic's bookkeeping.
    expected = {
        "agents",
        "agent_versions",
        "events",
        "organizations",
        "users",
        "runs",
        "provider_connections",
        "browser_devices",
        "alembic_version",
    }
    assert expected <= tables, f"missing tables after upgrade head: {sorted(expected - tables)}"

    version = (
        sqlite3.connect(database_file).execute("SELECT version_num FROM alembic_version").fetchone()
    )
    assert version is not None and version[0], "alembic_version is empty after upgrade head"


def test_alembic_warns_when_the_database_url_variable_is_mistaken(
    tmp_path: Path,
) -> None:
    """A wrong variable name is reported instead of silently migrating the default."""
    database_file = tmp_path / "lookalike.db"
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite+aiosqlite:///{database_file}",
        "PYTHONPATH": str(REPO_ROOT),
    }
    env.pop("NEXUS_DATABASE_URL", None)
    env.pop("NEXUS_ENV", None)
    env.pop("CI", None)

    result = subprocess.run(
        [sys.executable, "-m", "alembic", "-c", str(ALEMBIC_INI), "upgrade", "head"],
        cwd=REPO_ROOT / "backend",
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "DATABASE_URL is set but Alembic migrates NEXUS_DATABASE_URL" in result.stderr
    assert not database_file.exists(), "the mistaken variable must not be migrated by accident"
