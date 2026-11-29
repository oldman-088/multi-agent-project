"""Contract tests for the canonical agent surface (``backend/app/api/agents.py``).

The agent contract in ``docs/API.md`` is served by exactly one module. These
tests pin that ownership down and check the documented behaviour of
``list_agents``:

* the registered ``GET /api/agents`` handler *is* ``list_agents`` of the
  canonical module, and the legacy ``routes_agents`` module only re-exports it;
* authentication (Q5), tenant scoping, ordering, and the documented response
  shape;
* the conformance envelope, which is the only difference between the two
  response shapes of the same list.
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import httpx

from acceptance.api_surface_support import (
    add_member,
    auth_headers,
    bootstrap_owner,
    bootstrap_second_org,
)
from backend.app.api import agents as agents_api
from backend.app.api import routes_agents
from backend.app.api.agents import list_agents
from backend.app.api.deps import Principal
from backend.app.core.db import get_session_factory

AGENT_KEYS = {
    "id",
    "name",
    "goal",
    "runtime",
    "connection_id",
    "current_version",
    "autonomy_level",
    "enabled",
    "created_at",
    "updated_at",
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


async def _create_agent(
    client: httpx.AsyncClient,
    token: str,
    name: str,
    goal: str = "Assist the organization",
) -> dict[str, Any]:
    resp = await client.post(
        "/api/agents",
        headers=auth_headers(token),
        json={"name": name, "goal": goal, "runtime": "native"},
    )
    assert resp.status_code == 201, resp.text
    body: dict[str, Any] = resp.json()
    return body


class TestAgentsSurfaceOwnership:
    def test_agent_routes_are_served_by_the_canonical_module(self, api_surface_env: Any) -> None:
        """`GET /api/agents` is handled by `backend.app.api.agents.list_agents`."""
        app = api_surface_env["app"]

        assert _route_endpoint(app, "/api/agents", "GET") is list_agents
        assert list_agents.__module__ == "backend.app.api.agents"
        assert agents_api.agents_router is agents_api.router

    def test_legacy_module_only_re_exports_the_canonical_surface(self) -> None:
        """`routes_agents` stays import-compatible without a second implementation."""
        assert routes_agents.list_agents is list_agents
        assert routes_agents.router is agents_api.router
        assert routes_agents.agents_router is agents_api.router


class TestListAgentsContract:
    async def test_list_agents_requires_authentication(self, api_surface_env: Any) -> None:
        """Q5: the agent list is protected — an anonymous caller gets 401."""
        client: httpx.AsyncClient = api_surface_env["client"]
        client.cookies.clear()

        resp = await client.get("/api/agents")
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "unauthenticated"

    async def test_list_agents_returns_the_documented_shape_oldest_first(
        self, api_surface_env: Any
    ) -> None:
        """The list is a JSON array of `Agent` objects, ordered by creation."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token, _ = await bootstrap_owner(client)

        first = await _create_agent(client, token, "First Agent")
        second = await _create_agent(client, token, "Second Agent")

        resp = await client.get("/api/agents", headers=auth_headers(token))
        assert resp.status_code == 200
        body = resp.json()
        assert isinstance(body, list)
        # The organization is seeded with a default assistant agent on setup, so
        # the created agents are compared by their relative order.
        created_ids = [first["id"], second["id"]]
        listed_ids = [item["id"] for item in body]
        assert [agent_id for agent_id in listed_ids if agent_id in created_ids] == created_ids
        for item in body:
            assert AGENT_KEYS.issubset(item.keys())
            assert item["runtime"] == "native"
            assert item["current_version"] == 1

    async def test_list_agents_is_tenant_scoped(self, api_surface_env: Any) -> None:
        """An agent of another organization never appears in the list."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token_a, _ = await bootstrap_owner(client)
        agent_a = await _create_agent(client, token_a, "Org A Private Agent")

        token_b = await bootstrap_second_org(client)
        listed_b = await client.get("/api/agents", headers=auth_headers(token_b))
        assert listed_b.status_code == 200
        assert all(item["id"] != agent_a["id"] for item in listed_b.json())

    async def test_list_agents_wraps_the_list_in_conformance_mode(
        self, api_surface_env: Any
    ) -> None:
        """Conformance mode returns the same list inside an `items`/`total` envelope."""
        client: httpx.AsyncClient = api_surface_env["client"]
        app = api_surface_env["app"]
        token, _ = await bootstrap_owner(client)
        await _create_agent(client, token, "Conformance Agent")

        app.state.conformance_mode = True
        try:
            resp = await client.get("/api/agents", headers=auth_headers(token))
        finally:
            app.state.conformance_mode = False

        assert resp.status_code == 200
        body = resp.json()
        assert body["total"] == len(body["items"]) >= 1
        assert "Conformance Agent" in [item["name"] for item in body["items"]]

    async def test_list_agents_called_directly_returns_the_same_rows(
        self, api_surface_env: Any
    ) -> None:
        """The function itself is callable with an explicit principal and session."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token, user = await bootstrap_owner(client)
        agent = await _create_agent(client, token, "Direct Call Agent")

        principal = Principal(
            user_id="usr_direct",
            email="owner@nexus.local",
            organization_id=str(user["organization_id"]),
            role="owner",
            session_id="sess_direct",
        )
        request = SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(conformance_mode=False))
        )
        factory = get_session_factory()
        async with factory() as session:
            rows = await list_agents(request=request, principal=principal, session=session)

        assert agent["id"] in [row["id"] for row in rows]

    async def test_viewer_role_can_read_but_not_write(self, api_surface_env: Any) -> None:
        """A `viewer` may read the list; writing requires a write-capable role."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token, _ = await bootstrap_owner(client)
        await _create_agent(client, token, "Owner Agent")

        viewer_token = await add_member(client, token, email="viewer@nexus.local", role="viewer")

        listed = await client.get("/api/agents", headers=auth_headers(viewer_token))
        assert listed.status_code == 200
        assert "Owner Agent" in [item["name"] for item in listed.json()]

        created = await client.post(
            "/api/agents",
            headers=auth_headers(viewer_token),
            json={"name": "Viewer Agent", "goal": "nope", "runtime": "native"},
        )
        assert created.status_code == 403
        assert created.json()["error"]["code"] == "forbidden"
