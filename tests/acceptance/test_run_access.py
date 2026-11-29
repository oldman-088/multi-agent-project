"""Regression coverage for tenant-scoped run references and event replay."""

from __future__ import annotations

import secrets
from typing import Any

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import func, select

from acceptance.test_full_flow import auth_headers, bootstrap_owner
from backend.app.api.deps import Principal
from backend.app.core.db import get_session_factory
from backend.app.models import Message, Run
from backend.app.services.run_access import authorize_run_creation

pytest_plugins = ("acceptance.test_full_flow",)


async def test_run_creation_cannot_attach_another_tenants_conversation(
    integrated_env: dict[str, Any],
) -> None:
    client: httpx.AsyncClient = integrated_env["client"]
    token_a, _ = await bootstrap_owner(client)
    agent_a = (
        await client.post(
            "/api/agents",
            headers=auth_headers(token_a),
            json={"name": "A", "goal": "A", "runtime": "native"},
        )
    ).json()["id"]
    conversation_a = (
        await client.post(
            "/api/conversations",
            headers=auth_headers(token_a),
            json={"agent_id": agent_a, "title": "Private"},
        )
    ).json()["id"]
    client.cookies.clear()
    registration = await client.post(
        "/api/auth/register-org",
        json={
            "organization_name": "Tenant B",
            "email": "owner-b@example.invalid",
            "password": secrets.token_urlsafe(18),
        },
    )
    assert registration.status_code == 201
    token_b = registration.json()["token"]
    client.cookies.clear()
    agent_b = (
        await client.post(
            "/api/agents",
            headers=auth_headers(token_b),
            json={"name": "B", "goal": "B", "runtime": "native"},
        )
    ).json()["id"]

    for payload in ({"prompt": "hello"}, {"directive": "hello"}):
        response = await client.post(
            "/api/runs",
            headers=auth_headers(token_b),
            json={"agent_id": agent_b, "conversation_id": conversation_a, **payload},
        )
        assert response.status_code == 404, response.text
    missing = await client.post(
        "/api/runs",
        headers=auth_headers(token_b),
        json={"agent_id": agent_b, "conversation_id": "missing", "prompt": "hello"},
    )
    assert missing.status_code == 404
    async with get_session_factory()() as session:
        assert (await session.execute(select(func.count()).select_from(Run))).scalar_one() == 0
        assert (await session.execute(select(func.count()).select_from(Message))).scalar_one() == 0

    # Same-tenant references still work and the event cursor resumes strictly after the offset.
    run = await client.post(
        "/api/runs",
        headers=auth_headers(token_a),
        json={"agent_id": agent_a, "conversation_id": conversation_a, "prompt": "hello"},
    )
    assert run.status_code == 201, run.text
    run_id = run.json()["id"]
    events = (await client.get(f"/api/runs/{run_id}/events", headers=auth_headers(token_a))).json()
    assert len(events) > 1
    sequences = [event["sequence"] for event in events]
    assert sequences == sorted(set(sequences))
    cursor = sequences[0]
    replay = await client.get(
        f"/api/runs/{run_id}/events?after_sequence={cursor}", headers=auth_headers(token_a)
    )
    assert replay.json() == events[1:]
    assert (await client.get(f"/api/runs/{run_id}/events")).status_code == 401
    assert (
        await client.get(f"/api/runs/{run_id}/events", headers=auth_headers(token_b))
    ).status_code == 404


async def test_run_creation_service_rejects_viewer(integrated_env: dict[str, Any]) -> None:
    principal = Principal(
        user_id="viewer",
        email="viewer@example.invalid",
        organization_id="org",
        role="viewer",
        session_id="s",
    )
    async with get_session_factory()() as session:
        with pytest.raises(HTTPException) as exc:
            await authorize_run_creation(
                session, principal=principal, agent_id="agent", conversation_id=None
            )
    assert exc.value.status_code == 403
