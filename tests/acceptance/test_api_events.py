"""Contract tests for the canonical event surface (``backend/app/api/events.py``).

The event contract in ``docs/API.md`` is served by exactly one module. These
tests pin that ownership down and check the documented behaviour of
``stream_events``:

* the registered event routes *are* the handlers of the canonical module, and
  the legacy ``routes/events`` module only re-exports them;
* authentication (Q5) and tenant scoping;
* the documented event object and the `sequence` ordering;
* the exclusive ``after_sequence`` replay cursor (no repeats, no gaps);
* the WebSocket stream: authentication, origin check, and cursor replay.
"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from acceptance.api_surface_support import (
    auth_headers,
    bootstrap_owner,
    bootstrap_second_org,
)
from backend.app.api import events as events_api
from backend.app.core.db import dispose_engine

EVENT_KEYS = {
    "event_id",
    "run_id",
    "sequence",
    "event_type",
    "payload",
    "created_at",
}


def _iter_routes(app: Any) -> Any:
    """Yield every registered route, descending into included routers."""
    for route in app.routes:
        original = getattr(route, "original_router", None)
        if original is not None:
            yield from _iter_routes(original)
        else:
            yield route


def _route_endpoint(app: Any, path: str, method: str) -> Any:
    """Return the endpoint function registered for one method/path pair."""
    for route in _iter_routes(app):
        if getattr(route, "path", None) != path:
            continue
        methods = getattr(route, "methods", None) or set()
        if method in methods:
            return route.endpoint
    raise AssertionError(f"no route registered for {method} {path}")


async def _seed_run(client: httpx.AsyncClient, token: str) -> str:
    """Start a run that emits events; return its id."""
    agent = (
        await client.post(
            "/api/agents",
            headers=auth_headers(token),
            json={"name": "Event Agent", "goal": "Emit events", "runtime": "native"},
        )
    ).json()
    run = (
        await client.post(
            "/api/runs",
            headers=auth_headers(token),
            json={"agent_id": agent["id"], "prompt": "stream something"},
        )
    ).json()
    return str(run["id"])


class TestEventsSurfaceOwnership:
    def test_event_routes_are_served_by_the_canonical_module(self, api_surface_env: Any) -> None:
        """`GET /api/runs/{id}/events` is handled by `backend.app.api.events.stream_events`."""
        app = api_surface_env["app"]

        assert _route_endpoint(app, "/api/runs/{run_id}/events", "GET") is events_api.stream_events
        assert events_api.stream_events.__module__ == "backend.app.api.events"
        assert _route_endpoint(app, "/api/events", "GET") is events_api.list_organization_events
        assert events_api.events_router is events_api.router

    def test_legacy_module_only_re_exports_the_canonical_surface(self) -> None:
        """`routes.events` stays import-compatible without a second implementation."""
        from backend.app.api.routes import events as legacy_events

        assert legacy_events.stream_events is events_api.stream_events
        assert legacy_events.get_run_events is events_api.stream_events
        assert legacy_events.router is events_api.router
        assert legacy_events.events_router is events_api.router


class TestStreamEventsContract:
    async def test_stream_events_requires_authentication(self, api_surface_env: Any) -> None:
        """Q5: the event timeline is protected — an anonymous caller gets 401."""
        client: httpx.AsyncClient = api_surface_env["client"]
        client.cookies.clear()

        resp = await client.get("/api/runs/run_unknown/events")
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "unauthenticated"

    async def test_stream_events_returns_the_documented_event_shape(
        self, api_surface_env: Any
    ) -> None:
        """Every event carries the documented fields and the sequence ascends."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token, _ = await bootstrap_owner(client)
        run_id = await _seed_run(client, token)

        resp = await client.get(f"/api/runs/{run_id}/events", headers=auth_headers(token))
        assert resp.status_code == 200
        events = resp.json()
        assert events, "the run must have emitted events"
        sequences = [event["sequence"] for event in events]
        assert sequences == sorted(sequences)
        assert len(set(sequences)) == len(sequences)
        for event in events:
            assert EVENT_KEYS.issubset(event.keys())
            assert event["run_id"] == run_id
            assert isinstance(event["payload"], dict)

    async def test_stream_events_honours_the_exclusive_after_sequence_cursor(
        self, api_surface_env: Any
    ) -> None:
        """`after_sequence` is exclusive: no repeats and no gaps."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token, _ = await bootstrap_owner(client)
        run_id = await _seed_run(client, token)

        events = (
            await client.get(f"/api/runs/{run_id}/events", headers=auth_headers(token))
        ).json()
        assert len(events) >= 2

        after_first = (
            await client.get(
                f"/api/runs/{run_id}/events?after_sequence={events[0]['sequence']}",
                headers=auth_headers(token),
            )
        ).json()
        assert [event["sequence"] for event in after_first] == [
            event["sequence"] for event in events[1:]
        ]

        after_last = (
            await client.get(
                f"/api/runs/{run_id}/events?after_sequence={events[-1]['sequence']}",
                headers=auth_headers(token),
            )
        ).json()
        assert after_last == []

    async def test_stream_events_is_tenant_scoped(self, api_surface_env: Any) -> None:
        """A run of another organization is reported as 404."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token_a, _ = await bootstrap_owner(client)
        run_id = await _seed_run(client, token_a)

        token_b = await bootstrap_second_org(client)
        resp = await client.get(f"/api/runs/{run_id}/events", headers=auth_headers(token_b))
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "not_found"

    async def test_organization_event_stream_is_tenant_scoped_and_filterable(
        self, api_surface_env: Any
    ) -> None:
        """The organization stream is scoped to the tenant and filters by type."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token_a, _ = await bootstrap_owner(client)
        run_id = await _seed_run(client, token_a)

        stream = (await client.get("/api/events", headers=auth_headers(token_a))).json()
        assert run_id in {event["run_id"] for event in stream}

        started = (
            await client.get(
                "/api/events?event_type=run.started",
                headers=auth_headers(token_a),
            )
        ).json()
        assert started, "the run must have emitted a run.started event"
        assert {event["event_type"] for event in started} == {"run.started"}

        token_b = await bootstrap_second_org(client)
        stream_b = (await client.get("/api/events", headers=auth_headers(token_b))).json()
        assert all(event["run_id"] != run_id for event in stream_b)


class TestEventWebSocketContract:
    async def test_websocket_requires_authentication_and_replays_from_the_cursor(
        self, api_surface_env: Any
    ) -> None:
        """The socket rejects anonymous clients and replays after the cursor."""
        client: httpx.AsyncClient = api_surface_env["client"]
        app = api_surface_env["app"]
        token, _ = await bootstrap_owner(client)
        run_id = await _seed_run(client, token)

        events = (
            await client.get(f"/api/runs/{run_id}/events", headers=auth_headers(token))
        ).json()
        assert len(events) >= 2
        cursor = events[0]["sequence"]

        await dispose_engine()
        with TestClient(app) as sync_client:
            sync_client.cookies.clear()
            with pytest.raises(Exception):
                with sync_client.websocket_connect(f"/ws/runs/{run_id}") as ws_unauth:
                    ws_unauth.receive_json()

            with sync_client.websocket_connect(
                f"/ws/runs/{run_id}?after_sequence={cursor}&token={token}",
                headers={"origin": "http://127.0.0.1:3000"},
            ) as ws:
                replayed = [ws.receive_json() for _ in range(len(events) - 1)]
                assert [item["sequence"] for item in replayed] == [
                    event["sequence"] for event in events[1:]
                ]
        await dispose_engine()
