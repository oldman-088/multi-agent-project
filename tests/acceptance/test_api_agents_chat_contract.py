"""Contract tests for the public agent-list and chat-message endpoints."""

from __future__ import annotations

from typing import Any

import httpx
from sqlalchemy import func, select

from acceptance.test_full_flow import auth_headers, bootstrap_owner
from backend.app.core.db import get_session_factory
from backend.app.models import Message, Run

pytest_plugins = ("acceptance.test_full_flow",)


async def test_list_agents_is_authenticated_and_returns_the_documented_array(
    integrated_env: dict[str, Any],
) -> None:
    client: httpx.AsyncClient = integrated_env["client"]

    anonymous = await client.get("/api/agents")
    assert anonymous.status_code == 401

    token, _ = await bootstrap_owner(client)
    headers = auth_headers(token)
    created = await client.post(
        "/api/agents",
        headers=headers,
        json={"name": "Contract agent", "goal": "Exercise agent listing"},
    )
    assert created.status_code == 201, created.text

    response = await client.get("/api/agents", headers=headers)
    assert response.status_code == 200, response.text
    agents = response.json()
    assert isinstance(agents, list)

    listed = next(agent for agent in agents if agent["id"] == created.json()["id"])
    assert {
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
    } <= listed.keys()
    assert listed["name"] == "Contract agent"


async def test_send_chat_message_returns_run_metadata_and_persists_the_run_link(
    integrated_env: dict[str, Any],
) -> None:
    client: httpx.AsyncClient = integrated_env["client"]
    token, _ = await bootstrap_owner(client)
    headers = auth_headers(token)
    agent = await client.post(
        "/api/agents",
        headers=headers,
        json={"name": "Chat contract agent", "goal": "Respond to a message"},
    )
    assert agent.status_code == 201, agent.text
    conversation = await client.post(
        "/api/conversations",
        headers=headers,
        json={"agent_id": agent.json()["id"], "title": "Contract chat"},
    )
    assert conversation.status_code == 201, conversation.text

    client.cookies.clear()
    anonymous = await client.post(
        f"/api/conversations/{conversation.json()['id']}/messages",
        json={"content": "A message without a session"},
    )
    assert anonymous.status_code == 401

    sent = await client.post(
        f"/api/conversations/{conversation.json()['id']}/messages",
        headers=headers,
        json={"content": "  Keep this message in history.  ", "autonomy_level": 1},
    )
    assert sent.status_code == 201, sent.text
    sent_message = sent.json()
    assert sent_message["conversation_id"] == conversation.json()["id"]
    assert sent_message["role"] == "user"
    assert sent_message["content"] == "Keep this message in history."
    assert sent_message["run_id"]
    assert sent_message["run_status"]
    assert "pending_approval_id" in sent_message

    history = await client.get(
        f"/api/conversations/{conversation.json()['id']}/messages",
        headers=headers,
    )
    assert history.status_code == 200, history.text
    persisted = next(row for row in history.json() if row["id"] == sent_message["id"])
    assert persisted["run_id"] == sent_message["run_id"]


async def test_blank_chat_message_is_rejected_without_creating_a_run_or_message(
    integrated_env: dict[str, Any],
) -> None:
    client: httpx.AsyncClient = integrated_env["client"]
    token, _ = await bootstrap_owner(client)
    headers = auth_headers(token)
    agent = await client.post(
        "/api/agents",
        headers=headers,
        json={"name": "Validation agent", "goal": "Reject blank messages"},
    )
    assert agent.status_code == 201, agent.text
    conversation = await client.post(
        "/api/conversations",
        headers=headers,
        json={"agent_id": agent.json()["id"], "title": "Validation chat"},
    )
    assert conversation.status_code == 201, conversation.text

    async with get_session_factory()() as session:
        before = [
            (await session.execute(select(func.count()).select_from(model))).scalar_one()
            for model in (Message, Run)
        ]

    response = await client.post(
        f"/api/conversations/{conversation.json()['id']}/messages",
        headers=headers,
        json={"content": "  \n\t  "},
    )
    assert response.status_code == 422, response.text

    async with get_session_factory()() as session:
        after = [
            (await session.execute(select(func.count()).select_from(model))).scalar_one()
            for model in (Message, Run)
        ]
    assert after == before
