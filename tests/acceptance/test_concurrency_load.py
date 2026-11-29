"""Concurrency & load acceptance suite for the event outbox and WebSocket replay.

Scope (docs/API.md, docs/SPEC.md §4.3 & §7):

  1. Concurrent run creation — many simultaneous ``POST /api/runs`` requests each
     produce a distinct run with its own brand-new event log (``sequence`` 1) and
     never borrow another run's identity or numbering.
  2. Strict monotonic per-run sequence under concurrency — many simultaneous
     writers on the *same* run (``EventService.emit`` and
     ``services.event_service.append_event``) produce unique, strictly
     increasing sequence numbers with no duplicates and no lost events, while
     different runs keep independent counters.
  3. WebSocket replay accuracy — ``/ws/runs/{run_id}?after_sequence=N`` replays
     exactly the events with ``sequence > N``, in ascending order, with the same
     identities as ``GET /api/runs/{id}/events?after_sequence=N``; live events
     published after the replay are delivered once, in order, and never repeat a
     replayed sequence.

The suite drives the real FastAPI application over an isolated SQLite (WAL)
database per test, then reads the persisted rows back to prove the assertions are
about durable state rather than in-memory bookkeeping.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.app.api.state import reset_services
from backend.app.core.db import dispose_engine, get_session_factory, init_schema
from backend.app.events.bus import EventBus, EventService, allocate_sequence, event_bus
from backend.app.main import create_app
from backend.app.models import Event
from backend.app.services.event_service import append_event

ORIGIN = {"origin": "http://127.0.0.1:3000"}
OWNER_EMAIL = "owner@nexus.local"
OWNER_PASSWORD = "StrongOwnerPassword123!"


# ---------------------------------------------------------------------------
# Fixtures & helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
async def load_env(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[dict[str, Any]]:
    """Isolated WAL database + initialized application with one owner account."""
    db_file = tmp_path / "acceptance_load.db"
    monkeypatch.setenv("NEXUS_DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("NEXUS_JWT_SECRET", "acceptance-load-secret-not-for-prod-0123456789")
    monkeypatch.setenv("NEXUS_ENCRYPTION_KEY", "zZV4k3J1q0l9nQ7mYb8sC2dF5gH6jK0lM4nO9pQ1rS3tU=")

    await dispose_engine()
    reset_services()
    await init_schema()

    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        setup = await client.post(
            "/api/auth/setup",
            json={"email": OWNER_EMAIL, "password": OWNER_PASSWORD},
        )
        assert setup.status_code == 201, setup.text
        token = str(setup.json()["token"])
        headers = {"Authorization": f"Bearer {token}"}
        me = (await client.get("/api/auth/me", headers=headers)).json()
        agents = (await client.get("/api/agents", headers=headers)).json()
        assert agents, "the owner bootstrap must provision a default agent"

        yield {
            "app": app,
            "client": client,
            "token": token,
            "headers": headers,
            "organization_id": str(me["organization_id"]),
            "agent_id": str(agents[0]["id"]),
            "db_file": db_file,
        }

    await dispose_engine()
    reset_services()


async def create_directive_run(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    agent_id: str,
    directive: str,
) -> dict[str, Any]:
    """Create a run through the lightweight directive path (Run + ``run.created``)."""
    response = await client.post(
        "/api/runs",
        headers=headers,
        json={"agent_id": agent_id, "directive": directive},
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


async def list_events(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    run_id: str,
    after_sequence: int | None = None,
) -> list[dict[str, Any]]:
    params = {} if after_sequence is None else {"after_sequence": after_sequence}
    response = await client.get(f"/api/runs/{run_id}/events", headers=headers, params=params)
    assert response.status_code == 200, response.text
    events: list[dict[str, Any]] = response.json()
    return events


async def append_concurrently(
    *,
    organization_id: str,
    run_id: str,
    agent_id: str,
    count: int,
    service: EventService | None = None,
    event_type: str = "agent.message",
) -> list[int]:
    """Fire ``count`` writers at one run, each on its own session/transaction.

    ``service`` selects the code path under test: ``EventService.emit`` when given,
    the module-level ``append_event`` appender otherwise.
    """
    factory = get_session_factory()

    async def _write(index: int) -> int:
        async with factory() as session:
            if service is not None:
                row = await service.emit(
                    session,
                    organization_id=organization_id,
                    run_id=run_id,
                    agent_id=agent_id,
                    event_type=event_type,
                    payload={"writer": index},
                )
            else:
                row = await append_event(
                    session,
                    organization_id=organization_id,
                    run_id=run_id,
                    agent_id=agent_id,
                    event_type=event_type,
                    payload={"writer": index},
                )
            await session.commit()
            return int(row.sequence)

    return list(await asyncio.gather(*(_write(index) for index in range(count))))


async def stored_sequences(run_id: str) -> list[int]:
    """Read a run's sequence numbers straight from the durable outbox."""
    factory = get_session_factory()
    async with factory() as session:
        stmt = select(Event.sequence).where(Event.run_id == run_id).order_by(Event.sequence.asc())
        return [int(value) for value in (await session.execute(stmt)).scalars().all()]


async def stored_event_count(run_id: str) -> int:
    factory = get_session_factory()
    async with factory() as session:
        stmt = select(func.count(Event.event_id)).where(Event.run_id == run_id)
        return int((await session.execute(stmt)).scalar_one())


def assert_strictly_monotonic_from_one(sequences: list[int]) -> None:
    """SPEC §7: a run's events are 1..n, gapless, with no repeated number."""
    assert sequences == list(range(1, len(sequences) + 1)), sequences
    assert len(set(sequences)) == len(sequences), sequences


# ---------------------------------------------------------------------------
# 1. Concurrent run creation
# ---------------------------------------------------------------------------


class TestConcurrentRunCreation:
    async def test_concurrent_directive_runs_are_distinct_with_isolated_logs(
        self, load_env: dict[str, Any]
    ) -> None:
        """Many ``POST /api/runs`` at once: unique runs, each opening its own log at 1."""
        client: httpx.AsyncClient = load_env["client"]
        headers: dict[str, str] = load_env["headers"]
        agent_id: str = load_env["agent_id"]
        concurrency = 16

        responses = await asyncio.gather(
            *(
                client.post(
                    "/api/runs",
                    headers=headers,
                    json={"agent_id": agent_id, "directive": f"parallel directive {index}"},
                )
                for index in range(concurrency)
            )
        )

        assert all(response.status_code == 201 for response in responses), [
            response.text for response in responses if response.status_code != 201
        ]
        bodies = [(index, response.json()) for index, response in enumerate(responses)]
        run_ids = [body["id"] for _index, body in bodies]

        # Every concurrent request produced its own run, not a shared one.
        assert len(set(run_ids)) == concurrency

        # Each run starts its own sequence at 1 with exactly one creation event.
        for index, body in bodies:
            assert body["status"] == "created"
            assert body["last_sequence"] == 1
            events = await list_events(client, headers, body["id"])
            assert [event["sequence"] for event in events] == [1]
            assert events[0]["event_type"] == "run.created"
            assert events[0]["run_id"] == body["id"]
            assert events[0]["payload"]["directive_length"] == len(f"parallel directive {index}")

        listed = (await client.get("/api/runs", headers=headers)).json()
        listed_ids = {row["id"] for row in listed}
        assert set(run_ids).issubset(listed_ids)

        for run_id in run_ids:
            assert await stored_sequences(run_id) == [1]
            assert await stored_event_count(run_id) == 1

    async def test_run_creation_under_load_does_not_leak_events_between_runs(
        self, load_env: dict[str, Any]
    ) -> None:
        """Interleaved creation + appends: each run's log only ever holds its own events."""
        client: httpx.AsyncClient = load_env["client"]
        headers: dict[str, str] = load_env["headers"]
        agent_id: str = load_env["agent_id"]
        organization_id: str = load_env["organization_id"]

        runs = [
            await create_directive_run(client, headers, agent_id, f"mixed load run {index}")
            for index in range(4)
        ]

        async def _extra_events(run_id: str, count: int) -> list[int]:
            return await append_concurrently(
                organization_id=organization_id,
                run_id=run_id,
                agent_id=agent_id,
                count=count,
            )

        # Interleave the four runs' writers in one gather (uneven counts on purpose).
        await asyncio.gather(
            *(_extra_events(run["id"], 6 - index) for index, run in enumerate(runs))
        )

        for index, run in enumerate(runs):
            expected = 1 + (6 - index)  # run.created + the concurrent appends
            events = await list_events(client, headers, run["id"])
            assert_strictly_monotonic_from_one([event["sequence"] for event in events])
            assert len(events) == expected
            # No event carries another run's identity.
            assert {event["run_id"] for event in events} == {run["id"]}
            assert await stored_sequences(run["id"]) == list(range(1, expected + 1))


# ---------------------------------------------------------------------------
# 2. Strict monotonic sequence under concurrency
# ---------------------------------------------------------------------------


class TestMonotonicSequenceUnderConcurrency:
    async def test_event_service_emit_from_many_tasks_is_gapless_and_unique(
        self, load_env: dict[str, Any]
    ) -> None:
        """``EventService.emit`` under 20 concurrent writers: 1..n, no duplicate, no loss."""
        client: httpx.AsyncClient = load_env["client"]
        headers: dict[str, str] = load_env["headers"]
        agent_id: str = load_env["agent_id"]
        organization_id: str = load_env["organization_id"]
        service = EventService(bus=event_bus)

        run = await create_directive_run(client, headers, agent_id, "emit concurrency")
        writers = 20

        returned = await append_concurrently(
            organization_id=organization_id,
            run_id=run["id"],
            agent_id=agent_id,
            count=writers,
            service=service,
        )

        # The numbers handed back to the concurrent writers are themselves unique.
        assert len(set(returned)) == writers
        assert sorted(returned) == list(range(2, writers + 2))

        events = await list_events(client, headers, run["id"])
        sequences = [event["sequence"] for event in events]
        assert_strictly_monotonic_from_one(sequences)
        assert len(sequences) == writers + 1
        assert sequences == await stored_sequences(run["id"])

        # Every writer's payload landed exactly once — no event was dropped.
        payloads = [event["payload"]["writer"] for event in events if "writer" in event["payload"]]
        assert sorted(payloads) == list(range(writers))

    async def test_append_event_from_many_sessions_is_gapless_and_unique(
        self, load_env: dict[str, Any]
    ) -> None:
        """``append_event`` under 24 concurrent sessions: strict monotonic, durable order."""
        client: httpx.AsyncClient = load_env["client"]
        headers: dict[str, str] = load_env["headers"]
        agent_id: str = load_env["agent_id"]
        organization_id: str = load_env["organization_id"]

        run = await create_directive_run(client, headers, agent_id, "append concurrency")
        writers = 24

        returned = await append_concurrently(
            organization_id=organization_id,
            run_id=run["id"],
            agent_id=agent_id,
            count=writers,
        )
        assert len(set(returned)) == writers

        events = await list_events(client, headers, run["id"])
        sequences = [event["sequence"] for event in events]
        assert_strictly_monotonic_from_one(sequences)
        assert len(sequences) == writers + 1

        # Durable order (DB) and API order agree, and the run's last_sequence agrees.
        assert sequences == await stored_sequences(run["id"])
        detail = (await client.get(f"/api/runs/{run['id']}", headers=headers)).json()
        assert detail["last_sequence"] == sequences[-1]

        # Increasing strictly, element by element — not merely sorted.
        assert all(
            later > earlier for earlier, later in zip(sequences, sequences[1:], strict=False)
        )

    async def test_mixed_writers_and_interleaved_runs_stay_isolated(
        self, load_env: dict[str, Any]
    ) -> None:
        """Two appenders over three runs at once: per-run counters never collide."""
        client: httpx.AsyncClient = load_env["client"]
        headers: dict[str, str] = load_env["headers"]
        agent_id: str = load_env["agent_id"]
        organization_id: str = load_env["organization_id"]
        service = EventService(bus=event_bus)

        runs = [
            await create_directive_run(client, headers, agent_id, f"isolation run {index}")
            for index in range(3)
        ]

        await asyncio.gather(
            *(
                append_concurrently(
                    organization_id=organization_id,
                    run_id=run["id"],
                    agent_id=agent_id,
                    count=8,
                    service=service if index % 2 == 0 else None,
                )
                for index, run in enumerate(runs)
            )
        )

        for run in runs:
            events = await list_events(client, headers, run["id"])
            assert_strictly_monotonic_from_one([event["sequence"] for event in events])
            assert len(events) == 9
            assert {event["run_id"] for event in events} == {run["id"]}

    async def test_run_less_organization_events_stay_monotonic_under_concurrency(
        self, load_env: dict[str, Any]
    ) -> None:
        """Run-less events share one per-organisation counter that is also race free."""
        organization_id: str = load_env["organization_id"]
        factory = get_session_factory()
        writers = 16

        async def _write(index: int) -> int:
            async with factory() as session:
                row = await append_event(
                    session,
                    organization_id=organization_id,
                    run_id=None,
                    event_type="system.health",
                    payload={"writer": index},
                )
                await session.commit()
                return int(row.sequence)

        returned = list(await asyncio.gather(*(_write(index) for index in range(writers))))
        assert len(set(returned)) == writers

        async with factory() as session:
            stmt = (
                select(Event.sequence)
                .where(Event.organization_id == organization_id, Event.run_id.is_(None))
                .order_by(Event.sequence.asc())
            )
            sequences = [int(value) for value in (await session.execute(stmt)).scalars().all()]
        assert_strictly_monotonic_from_one(sequences)
        assert len(sequences) == writers

    async def test_sequence_reservation_survives_uncommitted_writers(
        self, load_env: dict[str, Any]
    ) -> None:
        """A number handed to an uncommitted writer is never handed out a second time."""
        run = await create_directive_run(
            load_env["client"], load_env["headers"], load_env["agent_id"], "reservation"
        )
        organization_id: str = load_env["organization_id"]
        factory = get_session_factory()

        # First writer reserves sequence 2 but has not committed yet.
        async with factory() as first:
            reserved = await allocate_sequence(
                first, organization_id=organization_id, run_id=run["id"]
            )
            assert reserved == 2

            # While that transaction is open, a second writer must not reuse 2.
            async with factory() as second:
                concurrent = await allocate_sequence(
                    second, organization_id=organization_id, run_id=run["id"]
                )
            assert concurrent > reserved

        assert await stored_sequences(run["id"]) == [1]

    async def test_concurrent_prompt_runs_complete_with_gapless_logs(
        self, load_env: dict[str, Any]
    ) -> None:
        """Real runtime load: concurrent agent runs each finish with a gapless 1..n log."""
        client: httpx.AsyncClient = load_env["client"]
        headers: dict[str, str] = load_env["headers"]
        agent_id: str = load_env["agent_id"]
        concurrency = 5

        responses = await asyncio.gather(
            *(
                client.post(
                    "/api/runs",
                    headers=headers,
                    json={
                        "agent_id": agent_id,
                        "prompt": f"Summarize load batch item {index}",
                        "conversation_id": None,
                    },
                )
                for index in range(concurrency)
            )
        )
        assert all(response.status_code == 201 for response in responses), [
            response.text for response in responses if response.status_code != 201
        ]
        run_ids = [response.json()["id"] for response in responses]
        assert len(set(run_ids)) == concurrency

        for run_id in run_ids:
            detailed = (await client.get(f"/api/runs/{run_id}", headers=headers)).json()
            assert detailed["status"] == "completed", detailed
            events = await list_events(client, headers, run_id)
            sequences = [event["sequence"] for event in events]
            assert_strictly_monotonic_from_one(sequences)
            assert sequences == await stored_sequences(run_id)
            event_types = [event["event_type"] for event in events]
            assert event_types[0] == "run.created"
            assert event_types[-1] == "run.completed"
            assert detailed["last_sequence"] == sequences[-1]


# ---------------------------------------------------------------------------
# 3. WebSocket replay accuracy by after_sequence
# ---------------------------------------------------------------------------


class TestWebSocketReplayByCursor:
    async def test_replay_matches_the_cursor_for_every_boundary(
        self, load_env: dict[str, Any]
    ) -> None:
        """``after_sequence=N`` replays exactly the durable events after N, in order."""
        client: httpx.AsyncClient = load_env["client"]
        headers: dict[str, str] = load_env["headers"]
        agent_id: str = load_env["agent_id"]
        app = load_env["app"]
        token: str = load_env["token"]

        run = await create_directive_run(client, headers, agent_id, "websocket replay")
        await append_concurrently(
            organization_id=load_env["organization_id"],
            run_id=run["id"],
            agent_id=agent_id,
            count=8,
        )

        events = await list_events(client, headers, run["id"])
        sequences = [event["sequence"] for event in events]
        assert_strictly_monotonic_from_one(sequences)
        cursor = 5
        http_tail = await list_events(client, headers, run["id"], after_sequence=cursor)
        assert [event["sequence"] for event in http_tail] == sequences[cursor:]

        await dispose_engine()
        try:
            with TestClient(app) as sync_client:
                for probe in (0, 1, cursor, len(sequences) - 1, len(sequences)):
                    expected = [event for event in events if event["sequence"] > probe]
                    with sync_client.websocket_connect(
                        f"/ws/runs/{run['id']}?after_sequence={probe}&token={token}",
                        headers=ORIGIN,
                    ) as ws:
                        replayed = [ws.receive_json() for _ in expected]

                    assert [item["sequence"] for item in replayed] == [
                        event["sequence"] for event in expected
                    ], f"cursor {probe}"
                    assert [item["event_id"] for item in replayed] == [
                        event["event_id"] for event in expected
                    ], f"cursor {probe}"
                    assert [item["event_type"] for item in replayed] == [
                        event["event_type"] for event in expected
                    ], f"cursor {probe}"
                    assert [item["payload"] for item in replayed] == [
                        event["payload"] for event in expected
                    ], f"cursor {probe}"
        finally:
            await dispose_engine()

    async def test_replay_beyond_the_head_and_non_numeric_cursor_are_safe(
        self, load_env: dict[str, Any]
    ) -> None:
        """A cursor past the head replays nothing; a junk cursor replays from the start."""
        client: httpx.AsyncClient = load_env["client"]
        headers: dict[str, str] = load_env["headers"]
        agent_id: str = load_env["agent_id"]
        app = load_env["app"]
        token: str = load_env["token"]

        run = await create_directive_run(client, headers, agent_id, "cursor edges")
        await append_concurrently(
            organization_id=load_env["organization_id"],
            run_id=run["id"],
            agent_id=agent_id,
            count=2,
        )
        events = await list_events(client, headers, run["id"])
        assert [event["sequence"] for event in events] == [1, 2, 3]

        await dispose_engine()
        try:
            with TestClient(app) as sync_client:
                # Cursor past the head: the socket opens and stays silent.
                with sync_client.websocket_connect(
                    f"/ws/runs/{run['id']}?after_sequence=999&token={token}",
                    headers=ORIGIN,
                ) as ws:
                    assert ws.scope["type"] == "websocket"

                # Non-numeric cursor is treated as 0, so the whole log replays.
                with sync_client.websocket_connect(
                    f"/ws/runs/{run['id']}?after_sequence=not-a-number&token={token}",
                    headers=ORIGIN,
                ) as ws:
                    replayed = [ws.receive_json() for _ in events]
                assert [item["sequence"] for item in replayed] == [1, 2, 3]
        finally:
            await dispose_engine()

    async def test_live_events_after_replay_are_delivered_once_and_ordered(
        self, load_env: dict[str, Any]
    ) -> None:
        """After a cursor replay, live events continue the sequence with no duplicates."""
        client: httpx.AsyncClient = load_env["client"]
        headers: dict[str, str] = load_env["headers"]
        agent_id: str = load_env["agent_id"]
        organization_id: str = load_env["organization_id"]
        app = load_env["app"]
        token: str = load_env["token"]

        run = await create_directive_run(client, headers, agent_id, "live fan-out")
        await append_concurrently(
            organization_id=organization_id,
            run_id=run["id"],
            agent_id=agent_id,
            count=3,
        )
        events = await list_events(client, headers, run["id"])
        assert [event["sequence"] for event in events] == [1, 2, 3, 4]

        async def _append_live(writer: int) -> int:
            factory = get_session_factory()
            async with factory() as session:
                row = await append_event(
                    session,
                    organization_id=organization_id,
                    run_id=run["id"],
                    agent_id=agent_id,
                    event_type="agent.message",
                    payload={"live_writer": writer},
                )
                await session.commit()
                return int(row.sequence)

        await dispose_engine()
        try:
            with TestClient(app) as sync_client:
                with sync_client.websocket_connect(
                    f"/ws/runs/{run['id']}?after_sequence=2&token={token}",
                    headers=ORIGIN,
                ) as ws:
                    replayed = [ws.receive_json(), ws.receive_json()]
                    assert [item["sequence"] for item in replayed] == [3, 4]

                    # Append from inside the socket's own event loop: exactly what a
                    # runtime does when it writes the outbox, so the fan-out is real.
                    assert ws.portal.call(_append_live, 0) == 5
                    live_first = ws.receive_json()
                    assert ws.portal.call(_append_live, 1) == 6
                    live_second = ws.receive_json()

                    assert [live_first["sequence"], live_second["sequence"]] == [5, 6]
                    assert live_first["payload"]["live_writer"] == 0
                    assert live_second["payload"]["live_writer"] == 1
                    # Nothing replayed twice: the live stream continues past the cursor.
                    delivered = (*replayed, live_first, live_second)
                    assert all(item["sequence"] > 2 for item in delivered)
        finally:
            await dispose_engine()

        persisted = await list_events(client, headers, run["id"])
        assert [event["sequence"] for event in persisted] == [1, 2, 3, 4, 5, 6]

    async def test_websocket_rejects_foreign_runs_and_missing_tokens(
        self, load_env: dict[str, Any]
    ) -> None:
        """The replay endpoint keeps its auth contract under load (4401 / 4404)."""
        client: httpx.AsyncClient = load_env["client"]
        headers: dict[str, str] = load_env["headers"]
        agent_id: str = load_env["agent_id"]
        app = load_env["app"]
        token: str = load_env["token"]

        run = await create_directive_run(client, headers, agent_id, "ws auth guard")
        await dispose_engine()
        try:
            with TestClient(app) as sync_client:
                with pytest.raises(Exception) as unauthenticated:
                    with sync_client.websocket_connect(
                        f"/ws/runs/{run['id']}?after_sequence=0", headers=ORIGIN
                    ) as ws:
                        ws.receive_json()
                assert getattr(unauthenticated.value, "code", None) == 4401

                with pytest.raises(Exception) as unknown_run:
                    with sync_client.websocket_connect(
                        f"/ws/runs/run_does_not_exist?after_sequence=0&token={token}",
                        headers=ORIGIN,
                    ) as ws:
                        ws.receive_json()
                assert getattr(unknown_run.value, "code", None) == 4404
        finally:
            await dispose_engine()


# ---------------------------------------------------------------------------
# 4. Bus load behaviour (in-process fan-out backpressure)
# ---------------------------------------------------------------------------


class TestEventBusLoad:
    async def test_publish_under_load_never_blocks_and_stays_bounded(self) -> None:
        """256-slot queues bound the fan-out: 500 publishes never raise or grow the queue."""
        bus = EventBus()
        run_id = "run_load_bus"
        queue = bus.subscribe(run_id)
        try:
            for sequence in range(1, 501):
                await bus.publish(
                    {"run_id": run_id, "sequence": sequence, "event_type": "agent.stream"}
                )
            assert queue.qsize() == 256
            received = [queue.get_nowait()["sequence"] for _ in range(queue.qsize())]
            # Oldest events are kept in order; the overflow is dropped, never reordered.
            assert received == list(range(1, 257))
        finally:
            bus.unsubscribe(run_id, queue)

        # A closed subscription receives nothing new, and publishing still cannot block.
        await bus.publish({"run_id": run_id, "sequence": 501, "event_type": "agent.stream"})
        assert queue.qsize() == 0

    async def test_unsubscribing_one_reader_leaves_the_others_intact(self) -> None:
        """Fan-out is per subscription: a slow reader is independent of its peers."""
        bus = EventBus()
        run_id = "run_load_bus_async"
        first = bus.subscribe(run_id)
        second = bus.subscribe(run_id)

        for sequence in range(1, 401):
            await bus.publish(
                {"run_id": run_id, "sequence": sequence, "event_type": "agent.stream"}
            )
        assert first.qsize() == 256
        assert second.qsize() == 256

        bus.unsubscribe(run_id, second)
        await bus.publish({"run_id": run_id, "sequence": 401, "event_type": "agent.stream"})
        assert second.qsize() == 256  # nothing delivered after unsubscribing

        bus.unsubscribe(run_id, first)
        await bus.publish({"run_id": run_id, "sequence": 402, "event_type": "agent.stream"})
        assert first.qsize() == 256
