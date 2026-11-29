"""Contract tests for the canonical chat surface (``backend/app/api/chat.py``).

The chat contract in ``docs/API.md`` is served by exactly one module. These
tests pin that ownership down and check the documented behaviour of
``send_chat_message``:

* the registered chat routes *are* the handlers of the canonical module;
* authentication (Q5) and role enforcement;
* the documented response shape (the stored message plus the run handle);
* the transcript is stored before the run starts, and the run is linked to the
  conversation;
* the `default` conversation alias and tenant scoping.
"""

from __future__ import annotations

from typing import Any

import httpx

from acceptance.api_surface_support import (
    add_member,
    auth_headers,
    bootstrap_owner,
    bootstrap_second_org,
)
from backend.app.api import chat as chat_api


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


async def _seed_conversation(client: httpx.AsyncClient, token: str) -> tuple[str, str]:
    """Create an agent and a conversation for it; return both ids."""
    agent = (
        await client.post(
            "/api/agents",
            headers=auth_headers(token),
            json={"name": "Chat Agent", "goal": "Answer questions", "runtime": "native"},
        )
    ).json()
    conversation = (
        await client.post(
            "/api/conversations",
            headers=auth_headers(token),
            json={"agent_id": agent["id"], "title": "Contract Chat"},
        )
    ).json()
    return str(agent["id"]), str(conversation["id"])


class TestChatSurfaceOwnership:
    def test_chat_routes_are_served_by_the_canonical_module(self, api_surface_env: Any) -> None:
        """The chat routes are handled by `backend.app.api.chat`."""
        app = api_surface_env["app"]

        send = _route_endpoint(app, "/api/conversations/{conversation_id}/messages", "POST")
        assert send is chat_api.send_chat_message
        assert send.__module__ == "backend.app.api.chat"
        assert chat_api.chat_router is chat_api.router

        listed = _route_endpoint(app, "/api/conversations", "GET")
        assert listed is chat_api.list_conversations

    def test_legacy_module_does_not_serve_the_chat_routes_anymore(self) -> None:
        """`routes_runs` keeps the run lifecycle only — the chat routes moved."""
        from backend.app.api import routes_runs

        assert not hasattr(routes_runs, "send_message")
        assert not hasattr(routes_runs, "list_conversations")


class TestSendChatMessageContract:
    async def test_send_chat_message_requires_authentication(self, api_surface_env: Any) -> None:
        """Q5: sending a chat message without credentials is rejected with 401."""
        client: httpx.AsyncClient = api_surface_env["client"]
        client.cookies.clear()

        resp = await client.post(
            "/api/conversations/default/messages",
            json={"content": "hello"},
        )
        assert resp.status_code == 401
        assert resp.json()["error"]["code"] == "unauthenticated"

    async def test_send_chat_message_returns_the_documented_shape(
        self, api_surface_env: Any
    ) -> None:
        """The response is the stored message plus the run handle."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token, _ = await bootstrap_owner(client)
        _agent_id, conversation_id = await _seed_conversation(client, token)

        resp = await client.post(
            f"/api/conversations/{conversation_id}/messages",
            headers=auth_headers(token),
            json={"content": "Summarize the release notes"},
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["conversation_id"] == conversation_id
        assert body["role"] == "user"
        assert body["content"] == "Summarize the release notes"
        assert body["id"].startswith("msg_")
        assert body["created_at"]
        assert body["run_id"].startswith("run_")
        assert body["run_status"]
        assert "pending_approval_id" in body

    async def test_send_chat_message_stores_the_message_and_links_the_run(
        self, api_surface_env: Any
    ) -> None:
        """The transcript keeps the message and the run points at the conversation."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token, _ = await bootstrap_owner(client)
        _agent_id, conversation_id = await _seed_conversation(client, token)

        sent = (
            await client.post(
                f"/api/conversations/{conversation_id}/messages",
                headers=auth_headers(token),
                json={"content": "Remember this"},
            )
        ).json()

        messages = (
            await client.get(
                f"/api/conversations/{conversation_id}/messages",
                headers=auth_headers(token),
            )
        ).json()
        # The user message is stored first; the agent answer follows it.
        assert messages[0]["id"] == sent["id"]
        assert messages[0]["role"] == "user"
        assert messages[0]["content"] == "Remember this"

        runs = (await client.get("/api/runs", headers=auth_headers(token))).json()
        run = next(item for item in runs if item["id"] == sent["run_id"])
        assert run["conversation_id"] == conversation_id

    async def test_send_chat_message_reports_a_pending_approval(self, api_surface_env: Any) -> None:
        """A gated tool call is reported through `pending_approval_id`."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token, _ = await bootstrap_owner(client)
        _agent_id, conversation_id = await _seed_conversation(client, token)

        resp = await client.post(
            f"/api/conversations/{conversation_id}/messages",
            headers=auth_headers(token),
            json={
                "content": "Record release note [CALL_APPROVAL_TOOL: acceptance verified]",
            },
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["pending_approval_id"]

        approvals = (await client.get("/api/approvals", headers=auth_headers(token))).json()
        assert any(item["id"] == body["pending_approval_id"] for item in approvals)

    async def test_default_alias_resolves_to_a_real_conversation(
        self, api_surface_env: Any
    ) -> None:
        """The `default` alias resolves to a concrete conversation id."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token, _ = await bootstrap_owner(client)

        resp = await client.post(
            "/api/conversations/default/messages",
            headers=auth_headers(token),
            json={"content": "hello there"},
        )
        assert resp.status_code == 201, resp.text
        conversation_id = resp.json()["conversation_id"]
        assert conversation_id.startswith("conv_")

        conversations = (await client.get("/api/conversations", headers=auth_headers(token))).json()
        assert conversation_id in [item["id"] for item in conversations]

    async def test_send_chat_message_is_tenant_scoped(self, api_surface_env: Any) -> None:
        """A conversation of another organization is reported as 404."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token_a, _ = await bootstrap_owner(client)
        _agent_id, conversation_id = await _seed_conversation(client, token_a)

        token_b = await bootstrap_second_org(client)
        resp = await client.post(
            f"/api/conversations/{conversation_id}/messages",
            headers=auth_headers(token_b),
            json={"content": "intruding"},
        )
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "not_found"

    async def test_viewer_role_cannot_send_a_chat_message(self, api_surface_env: Any) -> None:
        """Sending a message requires a write-capable role."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token, _ = await bootstrap_owner(client)
        _agent_id, conversation_id = await _seed_conversation(client, token)

        viewer_token = await add_member(
            client, token, email="chat-viewer@nexus.local", role="viewer"
        )
        resp = await client.post(
            f"/api/conversations/{conversation_id}/messages",
            headers=auth_headers(viewer_token),
            json={"content": "may I?"},
        )
        assert resp.status_code == 403
        assert resp.json()["error"]["code"] == "forbidden"

    async def test_send_chat_message_is_blocked_by_the_emergency_stop(
        self, api_surface_env: Any
    ) -> None:
        """The global kill switch rejects new chat messages with 423."""
        client: httpx.AsyncClient = api_surface_env["client"]
        token, _ = await bootstrap_owner(client)
        _agent_id, conversation_id = await _seed_conversation(client, token)

        engaged = await client.post(
            "/api/system/emergency-stop",
            headers=auth_headers(token),
            json={"reason": "contract drill"},
        )
        assert engaged.status_code == 200, engaged.text

        resp = await client.post(
            f"/api/conversations/{conversation_id}/messages",
            headers=auth_headers(token),
            json={"content": "after the stop"},
        )
        assert resp.status_code == 423
        assert resp.json()["error"]["code"] == "emergency_stop_engaged"
