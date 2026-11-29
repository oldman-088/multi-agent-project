"""Agent, chat, run and approval tenant and role isolation."""

from __future__ import annotations

import secrets
from typing import Any

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from starlette.websockets import WebSocketDisconnect

from acceptance.test_full_flow import auth_headers, bootstrap_owner
from backend.app.api.deps import Principal
from backend.app.core.db import dispose_engine, get_session_factory
from backend.app.models import Approval, Message, Run
from backend.app.services import resource_access

pytest_plugins = ("acceptance.test_full_flow",)


async def test_tenant_isolation_and_viewer_denials(integrated_env: dict[str, Any]) -> None:
    client: httpx.AsyncClient = integrated_env["client"]
    owner, _ = await bootstrap_owner(client)
    owner_headers = auth_headers(owner)
    viewer_login = secrets.token_urlsafe(18)
    agent_response = await client.post(
        "/api/agents", headers=owner_headers, json={"name": "Private", "goal": "Test"}
    )
    assert agent_response.status_code == 201
    agent_id = agent_response.json()["id"]
    conv_response = await client.post(
        "/api/conversations", headers=owner_headers, json={"agent_id": agent_id, "title": "Private"}
    )
    assert conv_response.status_code == 201
    conv_id = conv_response.json()["id"]
    message = await client.post(
        f"/api/conversations/{conv_id}/messages",
        headers=owner_headers,
        json={"content": "private [CALL_APPROVAL_TOOL: private note]"},
    )
    assert message.status_code == 201, message.text
    approval_id = message.json()["pending_approval_id"]
    run_id = message.json()["run_id"]
    assert approval_id

    invite = await client.post(
        "/api/organizations/members",
        headers=owner_headers,
        json={
            "email": "viewer@example.invalid",
            "password": viewer_login,
            "role": "viewer",
        },
    )
    assert invite.status_code == 201
    client.cookies.clear()
    login = await client.post(
        "/api/auth/login",
        json={"email": "viewer@example.invalid", "password": viewer_login},
    )
    assert login.status_code == 200
    viewer = auth_headers(login.json()["token"])
    client.cookies.clear()
    registered = await client.post(
        "/api/auth/register-org",
        json={
            "organization_name": "Other",
            "email": "other@example.invalid",
            "password": secrets.token_urlsafe(18),
        },
    )
    assert registered.status_code == 201
    other = auth_headers(registered.json()["token"])
    client.cookies.clear()

    for path, object_id in [
        ("/api/agents", agent_id),
        ("/api/conversations", conv_id),
        ("/api/runs", run_id),
        ("/api/approvals", approval_id),
    ]:
        response = await client.get(path, headers=other)
        assert response.status_code == 200
        assert object_id not in [item["id"] for item in response.json()]
    for path in [
        f"/api/agents/{agent_id}",
        f"/api/agents/{agent_id}/versions",
        f"/api/conversations/{conv_id}/messages",
        f"/api/runs/{run_id}",
        f"/api/runs/{run_id}/events",
        f"/api/approvals/{approval_id}",
    ]:
        assert (await client.get(path, headers=other)).status_code == 404
        assert (await client.get(path)).status_code == 401

    async with get_session_factory()() as session:
        before = [
            (await session.execute(select(func.count()).select_from(model))).scalar_one()
            for model in (Run, Message, Approval)
        ]
    denied = [
        ("POST", "/api/agents", {"name": "Denied", "goal": "Denied"}),
        ("PATCH", f"/api/agents/{agent_id}", {"goal": "Denied"}),
        ("DELETE", f"/api/agents/{agent_id}", None),
        ("POST", "/api/conversations", {"agent_id": agent_id, "title": "Denied"}),
        ("POST", f"/api/conversations/{conv_id}/messages", {"content": "Denied"}),
        ("POST", "/api/conversations/default/messages", {"content": "Denied"}),
        ("POST", "/api/runs", {"agent_id": agent_id, "prompt": "Denied"}),
        ("POST", f"/api/approvals/{approval_id}/decide", {"decision": "approved"}),
    ]
    for method, path, payload in denied:
        response = await client.request(method, path, headers=viewer, json=payload)
        assert response.status_code == 403, (path, response.text)
        assert (await client.request(method, path, json=payload)).status_code == 401
    for method, path, payload in [
        ("POST", f"/api/conversations/{conv_id}/messages", {"content": "Denied"}),
        ("POST", f"/api/approvals/{approval_id}/decide", {"decision": "approved"}),
        ("PATCH", f"/api/agents/{agent_id}", {"goal": "Denied"}),
    ]:
        assert (await client.request(method, path, headers=other, json=payload)).status_code == 404
    async with get_session_factory()() as session:
        after = [
            (await session.execute(select(func.count()).select_from(model))).scalar_one()
            for model in (Run, Message, Approval)
        ]
        approval = await session.get(Approval, approval_id)
        assert approval is not None and approval.status == "pending"
    assert after == before
    assert (
        await client.get(f"/api/conversations/{conv_id}/messages", headers=viewer)
    ).status_code == 200
    assert (await client.get(f"/api/approvals/{approval_id}", headers=viewer)).status_code == 200

    # Live replay uses the same tenant guard as REST.
    await dispose_engine()
    with TestClient(integrated_env["app"]) as sync_client:
        with pytest.raises(WebSocketDisconnect) as exc:
            with sync_client.websocket_connect(
                f"/ws/runs/{run_id}?token={registered.json()['token']}"
            ):
                pass
        assert exc.value.code == 4404
    await dispose_engine()


async def test_default_alias_rejected_for_direct_run(integrated_env: dict[str, Any]) -> None:
    client: httpx.AsyncClient = integrated_env["client"]
    token, _ = await bootstrap_owner(client)
    agent = await client.post("/api/agents", headers=auth_headers(token), json={"name": "A"})
    assert agent.status_code == 201
    for content in ({"prompt": "hello"}, {"directive": "hello"}):
        response = await client.post(
            "/api/runs",
            headers=auth_headers(token),
            json={"agent_id": agent.json()["id"], "conversation_id": "default", **content},
        )
        assert response.status_code == 422
        assert "concrete conversation ID" in response.json()["detail"]
    async with get_session_factory()() as session:
        assert (await session.execute(select(func.count()).select_from(Run))).scalar_one() == 0
        assert (await session.execute(select(func.count()).select_from(Message))).scalar_one() == 0


async def test_service_layer_checks_roles(integrated_env: dict[str, Any]) -> None:
    invalid = Principal(
        user_id="u", email="u@example.invalid", organization_id="o", role="unknown", session_id="s"
    )
    viewer = Principal(
        user_id="v", email="v@example.invalid", organization_id="o", role="viewer", session_id="s"
    )
    async with get_session_factory()() as session:
        for operation in (
            resource_access.list_agents(session, invalid),
            resource_access.list_versions(session, invalid, "missing"),
            resource_access.list_conversations(session, invalid),
            resource_access.list_messages(session, invalid, "missing"),
            resource_access.list_runs(session, invalid),
            resource_access.get_run(session, invalid, "missing"),
            resource_access.list_approvals(session, invalid),
            resource_access.get_approval(session, viewer, "missing", decide=True),
            resource_access.get_agent(session, viewer, "missing", write=True),
            resource_access.resolve_or_create_conversation(session, viewer, "default", write=True),
            resource_access.resolve_or_create_conversation(session, viewer, "default"),
        ):
            with pytest.raises(HTTPException) as exc:
                await operation
            assert exc.value.status_code == 403
