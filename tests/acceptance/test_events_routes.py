"""Event outbox contract through the standalone events routes (AATM-d3daa0d6).

These tests target ``backend/app/api/routes/events.py`` (``events_router``) and
the outbox write it stands on (``event_service.append_event``), so the three
event-contract areas named for this deliverable are enforced by evidence:

* **event creation** — state-changing routes append typed events to the outbox
  in their own transaction; sequences are monotonic per run, unknown event
  types are refused before anything is written, and payloads are
  secret-redacted before they are stored.
* **event stream display** — ``GET /api/runs/{id}/events`` and
  ``GET /api/events`` return the tenant's timeline ordered by sequence.
* **after_sequence replay cursor** — exclusive: paging with the cursor visits
  every event exactly once, without repeats or gaps.
"""

from __future__ import annotations

import secrets
from typing import Any

import httpx
import pytest

from acceptance.test_full_flow import auth_headers, bootstrap_owner
from backend.app.core.db import get_session_factory
from backend.app.services import event_service

pytest_plugins = ("acceptance.test_full_flow",)


async def _seed_run(
    client: httpx.AsyncClient, headers: dict[str, str], directive: str = "emit events"
) -> str:
    """Create an agent + directive run; returns the run id (``run.created`` at sequence 1)."""
    agent = (
        await client.post(
            "/api/agents",
            headers=headers,
            json={"name": "Event Scribe", "goal": "Emit events", "runtime": "native"},
        )
    ).json()
    run = (
        await client.post(
            "/api/runs",
            headers=headers,
            json={"agent_id": agent["id"], "directive": directive},
        )
    ).json()
    assert run["last_sequence"] == 1
    return str(run["id"])


async def test_event_creation_lifecycle_is_visible_in_both_streams(
    integrated_env: dict[str, Any],
) -> None:
    """State changes create outbox events that both event routes expose in order."""
    client: httpx.AsyncClient = integrated_env["client"]
    token, _ = await bootstrap_owner(client)
    headers = auth_headers(token)
    run_id = await _seed_run(client, headers)

    started = await client.post(f"/api/runs/{run_id}/start", headers=headers)
    assert started.status_code == 200, started.text
    assert started.json()["last_sequence"] == 2

    timeline = (await client.get(f"/api/runs/{run_id}/events", headers=headers)).json()
    assert [event["event_type"] for event in timeline] == ["run.created", "run.started"]
    assert [event["sequence"] for event in timeline] == [1, 2]

    org_stream = (await client.get("/api/events", headers=headers)).json()
    assert [(event["event_type"], event["sequence"]) for event in org_stream] == [
        ("run.created", 1),
        ("run.started", 2),
    ]

    filtered = (
        await client.get("/api/events", headers=headers, params={"event_type": "run.started"})
    ).json()
    assert [event["event_type"] for event in filtered] == ["run.started"]


async def test_after_sequence_replay_cursor_is_exclusive_and_gapless(
    integrated_env: dict[str, Any],
) -> None:
    """``after_sequence=N`` is exclusive: every prefix replays exactly the tail."""
    client: httpx.AsyncClient = integrated_env["client"]
    token, _ = await bootstrap_owner(client)
    headers = auth_headers(token)
    run_id = await _seed_run(client, headers)

    for step in ("start", "pause", "resume", "complete"):
        response = await client.post(f"/api/runs/{run_id}/{step}", headers=headers)
        assert response.status_code == 200, response.text

    events = (await client.get(f"/api/runs/{run_id}/events", headers=headers)).json()
    assert [event["event_type"] for event in events] == [
        "run.created",
        "run.started",
        "run.paused",
        "run.resumed",
        "run.completed",
    ]
    assert [event["sequence"] for event in events] == [1, 2, 3, 4, 5]

    for cursor in range(0, 6):
        tail = (
            await client.get(
                f"/api/runs/{run_id}/events", headers=headers, params={"after_sequence": cursor}
            )
        ).json()
        assert tail == events[cursor:], f"cursor {cursor} must replay exactly the tail"

    # Paging the organization stream one event at a time visits each event once.
    collected: list[dict[str, Any]] = []
    cursor = 0
    while True:
        batch = (
            await client.get("/api/events", headers=headers, params={"after_sequence": cursor})
        ).json()
        if not batch:
            break
        collected.extend(batch)
        cursor = int(batch[-1]["sequence"])
    assert collected == events


async def test_event_creation_redacts_secrets_and_refuses_unknown_types(
    integrated_env: dict[str, Any],
) -> None:
    """The outbox write redacts secret-shaped values and validates ``event_type``."""
    client: httpx.AsyncClient = integrated_env["client"]
    token, _ = await bootstrap_owner(client)
    headers = auth_headers(token)
    run_id = await _seed_run(client, headers)
    raw_key = f"sk-{secrets.token_hex(20)}"
    me = (await client.get("/api/auth/me", headers=headers)).json()
    organization_id = str(me["organization"]["id"])

    async with get_session_factory()() as session:
        stored = await event_service.append_event(
            session,
            organization_id=organization_id,
            run_id=run_id,
            event_type="agent.message",
            payload={"api_key": raw_key, "note": "plain"},
        )
        await session.commit()
        assert stored.sequence == 2

    events = (await client.get(f"/api/runs/{run_id}/events", headers=headers)).json()
    wire = events[-1]
    assert raw_key not in str(wire)
    assert wire["payload"]["api_key"] == "***redacted***"
    assert wire["payload"]["note"] == "plain"

    async with get_session_factory()() as session:
        with pytest.raises(ValueError, match="Unsupported event_type"):
            await event_service.append_event(
                session,
                organization_id=organization_id,
                run_id=run_id,
                event_type="not.a.real.event",
                payload={},
            )


async def test_event_routes_require_authentication_and_stay_tenant_scoped(
    integrated_env: dict[str, Any],
) -> None:
    """Security Q5: anonymous callers get 401; a foreign tenant gets 404/empty."""
    client: httpx.AsyncClient = integrated_env["client"]
    token_a, _ = await bootstrap_owner(client)
    headers_a = auth_headers(token_a)
    run_id = await _seed_run(client, headers_a)

    client.cookies.clear()
    assert (await client.get(f"/api/runs/{run_id}/events")).status_code == 401
    assert (await client.get("/api/events")).status_code == 401

    registration = await client.post(
        "/api/auth/register-org",
        json={
            "organization_name": "Events Tenant B",
            "email": "owner-events-b@example.invalid",
            "password": secrets.token_urlsafe(18),
        },
    )
    assert registration.status_code == 201
    headers_b = auth_headers(str(registration.json()["token"]))
    client.cookies.clear()

    foreign = await client.get(f"/api/runs/{run_id}/events", headers=headers_b)
    assert foreign.status_code == 404
    assert (await client.get("/api/events", headers=headers_b)).json() == []
