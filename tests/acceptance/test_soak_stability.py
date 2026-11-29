"""Extended soak & stability acceptance suite under mixed concurrent load.

Builds on the single-burst invariants of ``tests/acceptance/test_concurrency_load.py``
(without modifying that file) and exercises the real FastAPI application + SQLite
WAL database over repeated mixed cycles to catch long-lived degradations:

  1. Extended mixed-workload soak — multiple cycles combining concurrent directive
     runs, runtime tool runs, approval-gated runs, concurrent ``EventService.emit``
     and ``append_event`` bursts, run-less organisation events, and concurrent
     approvals. Verifies strict monotonic sequencing across all cycles (including
     post-LRU-eviction recovery on early runs), bounded sequence-allocator state,
     bounded backend memory growth under ``tracemalloc``, and stable cycle latency.
  2. Concurrent approval decision stability — racing duplicate/conflicting
     ``POST /api/approvals/{id}/decide`` requests on the same approval must allow
     exactly one winner (200) while every loser receives 409, executing the gated
     tool at most once and never emitting contradictory terminal lifecycle events;
     distinct approvals decided concurrently alongside runs and events stay atomic.
  3. Ordered live event fan-out & abort recovery — concurrent writers on one run
     always publish to ``EventBus`` in strictly ascending sequence order across
     repeated bursts, and an aborted flush never deadlocks or leaks publish slots.
  4. Extended WebSocket replay + live burst soak — repeated connect, cursor
     replay, concurrent live-event burst, and disconnect cycles deliver every
     live event once in strict sequence order with zero drops, zero leaked
     subscribers/topics, and zero unawaited-task RuntimeWarnings.
"""

from __future__ import annotations

import asyncio
import gc
import statistics
import time
import tracemalloc
import warnings
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from backend.app.api.state import reset_services
from backend.app.core.db import dispose_engine, get_session_factory, init_schema
from backend.app.events.bus import (
    DEFAULT_MAX_SEQUENCE_SCOPES,
    EventBus,
    EventService,
    abort_sequenced_event,
    active_sequence_scope_count,
    event_bus,
    in_flight_publish_count,
    publish_sequenced_event,
    reserve_sequence,
    sequence_high_water_size,
    sequence_scope,
)
from backend.app.main import create_app
from backend.app.models import AuditLog, Event
from backend.app.services.event_service import append_event

ORIGIN = {"origin": "http://127.0.0.1:3000"}
OWNER_EMAIL = "soak-owner@nexus.local"
OWNER_PASSWORD = "StrongSoakPassword123!"


# ---------------------------------------------------------------------------
# Fixtures & helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
async def soak_env(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[dict[str, Any]]:
    """Isolated WAL database + initialized application with one owner account."""
    db_file = tmp_path / "acceptance_soak.db"
    monkeypatch.setenv("NEXUS_DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("NEXUS_JWT_SECRET", "acceptance-soak-secret-not-for-prod-0123456789")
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
    response = await client.post(
        "/api/runs",
        headers=headers,
        json={"agent_id": agent_id, "directive": directive},
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


async def create_approval_run(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    agent_id: str,
    note: str,
) -> dict[str, Any]:
    response = await client.post(
        "/api/runs",
        headers=headers,
        json={
            "agent_id": agent_id,
            "prompt": f"Record note via [CALL_APPROVAL_TOOL: {note}]",
            "autonomy_level": 1,
        },
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    assert body["status"] == "awaiting_approval", body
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
    cycle: int = 0,
) -> list[int]:
    """Fire ``count`` concurrent writers on separate sessions at one run."""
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
                    payload={"cycle": cycle, "writer": index},
                )
            else:
                row = await append_event(
                    session,
                    organization_id=organization_id,
                    run_id=run_id,
                    agent_id=agent_id,
                    event_type=event_type,
                    payload={"cycle": cycle, "writer": index},
                )
            await session.commit()
            return int(row.sequence)

    return list(await asyncio.gather(*(_write(index) for index in range(count))))


async def stored_sequences(run_id: str) -> list[int]:
    factory = get_session_factory()
    async with factory() as session:
        stmt = select(Event.sequence).where(Event.run_id == run_id).order_by(Event.sequence.asc())
        return [int(value) for value in (await session.execute(stmt)).scalars().all()]


async def stored_org_sequences(organization_id: str) -> list[int]:
    factory = get_session_factory()
    async with factory() as session:
        stmt = (
            select(Event.sequence)
            .where(Event.organization_id == organization_id, Event.run_id.is_(None))
            .order_by(Event.sequence.asc())
        )
        return [int(value) for value in (await session.execute(stmt)).scalars().all()]


async def count_tool_audits(run_id: str, decision: str) -> int:
    factory = get_session_factory()
    async with factory() as session:
        stmt = select(func.count(AuditLog.id)).where(
            AuditLog.run_id == run_id,
            AuditLog.action == "tool.workspace_note",
            AuditLog.decision == decision,
        )
        return int((await session.execute(stmt)).scalar_one())


def assert_strictly_monotonic_from_one(sequences: list[int]) -> None:
    """SPEC §7: every run's event sequence is 1..n, gapless, with no duplicates."""
    assert sequences == list(range(1, len(sequences) + 1)), sequences
    assert len(set(sequences)) == len(sequences), sequences


# ---------------------------------------------------------------------------
# 1. Extended mixed-workload soak (continuity, sequence, memory, latency)
# ---------------------------------------------------------------------------


class TestExtendedMixedWorkloadSoak:
    async def test_extended_mixed_cycles_preserve_sequence_and_bounded_memory(
        self, soak_env: dict[str, Any]
    ) -> None:
        """16 mixed cycles (>128 runs) keep monotonic sequences and bounded memory."""
        client: httpx.AsyncClient = soak_env["client"]
        headers: dict[str, str] = soak_env["headers"]
        agent_id: str = soak_env["agent_id"]
        organization_id: str = soak_env["organization_id"]
        service = EventService(bus=event_bus)
        factory = get_session_factory()

        # 16 cycles x 10 runs/cycle = 160 runs (> DEFAULT_MAX_SEQUENCE_SCOPES = 128),
        # forcing LRU eviction of older scopes well before the soak finishes.
        total_cycles = 16
        directive_per_cycle = 6
        calc_per_cycle = 1
        approval_per_cycle = 3
        org_events_per_cycle = 2

        all_run_ids: list[str] = []
        early_cycle_directive_ids: list[str] = []
        approval_run_outcomes: dict[str, str] = {}
        hwm_sizes: list[int] = []
        backend_mem_checkpoints: dict[int, int] = {}
        cycle_durations: list[float] = []

        backend_filter = [tracemalloc.Filter(True, "*/backend/*")]
        tracemalloc.start()
        try:
            for cycle in range(total_cycles):
                cycle_start = time.perf_counter()

                # Phase A: concurrently create directive, tool-calling, and approval-gated runs.
                dir_tasks = [
                    client.post(
                        "/api/runs",
                        headers=headers,
                        json={"agent_id": agent_id, "directive": f"soak-c{cycle}-d{i}"},
                    )
                    for i in range(directive_per_cycle)
                ]
                calc_tasks = [
                    client.post(
                        "/api/runs",
                        headers=headers,
                        json={
                            "agent_id": agent_id,
                            "prompt": f"Cycle {cycle} compute [CALL_CALCULATOR: {cycle + 1} + {i}]",
                            "autonomy_level": 3,
                        },
                    )
                    for i in range(calc_per_cycle)
                ]
                apr_tasks = [
                    client.post(
                        "/api/runs",
                        headers=headers,
                        json={
                            "agent_id": agent_id,
                            "prompt": f"Cycle {cycle} note [CALL_APPROVAL_TOOL: soak-{cycle}-{i}]",
                            "autonomy_level": 1,
                        },
                    )
                    for i in range(approval_per_cycle)
                ]

                created = await asyncio.gather(*dir_tasks, *calc_tasks, *apr_tasks)
                assert all(resp.status_code == 201 for resp in created), [
                    resp.text for resp in created if resp.status_code != 201
                ]

                dir_ids = [resp.json()["id"] for resp in created[:directive_per_cycle]]
                calc_ids = [
                    resp.json()["id"]
                    for resp in created[directive_per_cycle : directive_per_cycle + calc_per_cycle]
                ]
                apr_run_ids = [
                    resp.json()["id"] for resp in created[directive_per_cycle + calc_per_cycle :]
                ]
                cycle_run_ids = [*dir_ids, *calc_ids, *apr_run_ids]
                assert len(set(cycle_run_ids)) == len(cycle_run_ids)
                all_run_ids.extend(cycle_run_ids)
                if cycle == 0:
                    early_cycle_directive_ids.extend(dir_ids[:2])

                # Locate the pending approvals belonging to this cycle.
                approvals_resp = await client.get("/api/approvals", headers=headers)
                assert approvals_resp.status_code == 200
                cycle_approvals = [
                    item
                    for item in approvals_resp.json()
                    if item["run_id"] in apr_run_ids and item["status"] == "pending"
                ]
                assert len(cycle_approvals) == approval_per_cycle

                # Phase B: interleave concurrent event appends (both appenders + org-level)
                # with concurrent approval decisions (including a 3-way race on approval #0).
                async def _append_org_event(idx: int, current_cycle: int = cycle) -> int:
                    async with factory() as session:
                        row = await append_event(
                            session,
                            organization_id=organization_id,
                            run_id=None,
                            event_type="system.health",
                            payload={"cycle": current_cycle, "slot": idx},
                        )
                        await session.commit()
                        return int(row.sequence)

                race_approval = cycle_approvals[0]
                approve_target = cycle_approvals[1]
                reject_target = cycle_approvals[2]

                mixed_results = await asyncio.gather(
                    *(
                        append_concurrently(
                            organization_id=organization_id,
                            run_id=rid,
                            agent_id=agent_id,
                            count=3,
                            service=service if idx % 2 == 0 else None,
                            cycle=cycle,
                        )
                        for idx, rid in enumerate(dir_ids)
                    ),
                    *(_append_org_event(idx) for idx in range(org_events_per_cycle)),
                    # 3-way race on the first pending approval of this cycle.
                    client.post(
                        f"/api/approvals/{race_approval['id']}/decide",
                        headers=headers,
                        json={"decision": "approved", "reason": f"race-a-{cycle}"},
                    ),
                    client.post(
                        f"/api/approvals/{race_approval['id']}/decide",
                        headers=headers,
                        json={"decision": "rejected", "reason": f"race-b-{cycle}"},
                    ),
                    client.post(
                        f"/api/approvals/{race_approval['id']}/decide",
                        headers=headers,
                        json={"decision": "approved", "reason": f"race-c-{cycle}"},
                    ),
                    # Distinct concurrent decisions on the other two pending approvals.
                    client.post(
                        f"/api/approvals/{approve_target['id']}/decide",
                        headers=headers,
                        json={"decision": "approved", "reason": f"ok-{cycle}"},
                    ),
                    client.post(
                        f"/api/approvals/{reject_target['id']}/decide",
                        headers=headers,
                        json={"decision": "rejected", "reason": f"no-{cycle}"},
                    ),
                )

                race_start = directive_per_cycle + org_events_per_cycle
                race_responses: list[httpx.Response] = list(
                    mixed_results[race_start : race_start + 3]  # type: ignore[arg-type]
                )
                race_statuses = [resp.status_code for resp in race_responses]
                assert race_statuses.count(200) == 1, f"cycle {cycle}: {race_statuses}"
                assert race_statuses.count(409) == 2, f"cycle {cycle}: {race_statuses}"
                winner = next(resp.json() for resp in race_responses if resp.status_code == 200)
                approval_run_outcomes[str(race_approval["run_id"])] = str(winner["status"])

                approve_resp: httpx.Response = mixed_results[race_start + 3]  # type: ignore[assignment]
                reject_resp: httpx.Response = mixed_results[race_start + 4]  # type: ignore[assignment]
                assert approve_resp.status_code == 200, approve_resp.text
                assert reject_resp.status_code == 200, reject_resp.text
                approval_run_outcomes[str(approve_target["run_id"])] = "approved"
                approval_run_outcomes[str(reject_target["run_id"])] = "rejected"

                # Spot-check API sequence continuity & isolation across all 3 run kinds this cycle.
                sample_ids = [dir_ids[0], calc_ids[0], apr_run_ids[0]]
                sample_events, sample_details = await asyncio.gather(
                    asyncio.gather(*(list_events(client, headers, rid) for rid in sample_ids)),
                    asyncio.gather(
                        *(client.get(f"/api/runs/{rid}", headers=headers) for rid in sample_ids)
                    ),
                )
                for rid, events, detail_resp in zip(
                    sample_ids, sample_events, sample_details, strict=True
                ):
                    seqs = [event["sequence"] for event in events]
                    assert_strictly_monotonic_from_one(seqs)
                    assert {event["run_id"] for event in events} == {rid}
                    assert detail_resp.status_code == 200
                    assert detail_resp.json()["last_sequence"] == seqs[-1]

                # In cycle 14 (well past the 128-scope LRU cap), append concurrently to
                # Cycle-0 runs whose scopes were evicted, proving durable recovery.
                if cycle == total_cycles - 2:
                    await asyncio.gather(
                        *(
                            append_concurrently(
                                organization_id=organization_id,
                                run_id=old_rid,
                                agent_id=agent_id,
                                count=5,
                                service=service if idx == 0 else None,
                                cycle=cycle,
                            )
                            for idx, old_rid in enumerate(early_cycle_directive_ids)
                        )
                    )
                    for old_rid in early_cycle_directive_ids:
                        recovered = await stored_sequences(old_rid)
                        assert_strictly_monotonic_from_one(recovered)
                        assert len(recovered) == 1 + 3 + 5  # created + cycle0 + recovery

                # Clear cycle-local references before taking steady-state memory samples.
                del (
                    created,
                    approvals_resp,
                    cycle_approvals,
                    mixed_results,
                    race_responses,
                    sample_events,
                    sample_details,
                )
                gc.collect()

                hwm_now = sequence_high_water_size()
                assert hwm_now <= DEFAULT_MAX_SEQUENCE_SCOPES, (
                    f"sequence cache exceeded bound on cycle {cycle}: {hwm_now}"
                )
                assert active_sequence_scope_count() == 0
                assert in_flight_publish_count() == 0
                hwm_sizes.append(hwm_now)

                # Capture backend memory snapshots once LRU reaches steady state (cycles 12..15).
                if cycle in {12, 13, 14, 15}:
                    snap = tracemalloc.take_snapshot().filter_traces(backend_filter)
                    backend_mem_checkpoints[cycle] = sum(
                        stat.size for stat in snap.statistics("filename")
                    )

                cycle_durations.append(time.perf_counter() - cycle_start)
        finally:
            tracemalloc.stop()

        # Memory & allocator stability: after reaching the 128-scope LRU ceiling,
        # the cache size flatlines and backend traced memory does not grow linearly.
        assert max(hwm_sizes) == DEFAULT_MAX_SEQUENCE_SCOPES
        assert hwm_sizes[-1] == DEFAULT_MAX_SEQUENCE_SCOPES
        steady_growth_bytes = backend_mem_checkpoints[15] - backend_mem_checkpoints[12]
        assert steady_growth_bytes < 64 * 1024, (
            f"backend memory grew by {steady_growth_bytes} bytes after steady state: "
            f"{backend_mem_checkpoints}"
        )

        # Latency stability: late-cycle median does not degrade severely vs early cycles.
        early_median = statistics.median(cycle_durations[1:5])
        late_median = statistics.median(cycle_durations[-4:])
        assert late_median <= max(early_median * 3.5, early_median + 0.75), (
            f"cycle latency degraded: early={early_median:.3f}s late={late_median:.3f}s "
            f"series={[round(t, 3) for t in cycle_durations]}"
        )

        # End-of-soak health and durable verification across every run and run-less org event.
        health = await client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "ok"

        expected_run_count = total_cycles * (
            directive_per_cycle + calc_per_cycle + approval_per_cycle
        )
        assert len(set(all_run_ids)) == expected_run_count
        listed_runs = (await client.get("/api/runs", headers=headers)).json()
        assert len(listed_runs) == expected_run_count

        org_seqs = await stored_org_sequences(organization_id)
        assert_strictly_monotonic_from_one(org_seqs)
        assert len(org_seqs) == total_cycles * org_events_per_cycle

        # Single-session batch audit of every run's durable sequence and approval lifecycle.
        async with factory() as session:
            rows = (
                await session.execute(
                    select(Event.run_id, Event.sequence, Event.event_type)
                    .where(Event.run_id.is_not(None))
                    .order_by(Event.run_id.asc(), Event.sequence.asc())
                )
            ).all()

        seqs_by_run: dict[str, list[int]] = {}
        types_by_run: dict[str, list[str]] = {}
        for rid, seq, evt_type in rows:
            assert rid is not None
            seqs_by_run.setdefault(str(rid), []).append(int(seq))
            types_by_run.setdefault(str(rid), []).append(str(evt_type))

        assert set(seqs_by_run.keys()) == set(all_run_ids)
        for rid in all_run_ids:
            assert_strictly_monotonic_from_one(seqs_by_run[rid])

        for rid, outcome in approval_run_outcomes.items():
            types = types_by_run[rid]
            if outcome == "approved":
                assert types.count("approval.approved") == 1, types
                assert types.count("approval.rejected") == 0, types
                assert types.count("run.completed") == 1, types
                assert types.count("run.cancelled") == 0, types
            else:
                assert types.count("approval.rejected") == 1, types
                assert types.count("approval.approved") == 0, types
                assert types.count("run.cancelled") == 1, types
                assert types.count("run.completed") == 0, types


# ---------------------------------------------------------------------------
# 2. Concurrent approval decision stability
# ---------------------------------------------------------------------------


class TestConcurrentApprovalRaceStability:
    async def test_racing_decisions_on_same_approval_allow_exactly_one_winner(
        self, soak_env: dict[str, Any]
    ) -> None:
        """6 concurrent approve/reject callers on one approval: 1 x 200, 5 x 409, clean log."""
        client: httpx.AsyncClient = soak_env["client"]
        headers: dict[str, str] = soak_env["headers"]
        agent_id: str = soak_env["agent_id"]

        for round_idx in range(6):
            run = await create_approval_run(client, headers, agent_id, f"race-round-{round_idx}")
            approvals = (await client.get("/api/approvals", headers=headers)).json()
            pending = [
                item
                for item in approvals
                if item["run_id"] == run["id"] and item["status"] == "pending"
            ]
            assert len(pending) == 1
            approval_id = str(pending[0]["id"])

            decisions = ["approved", "rejected", "approved", "rejected", "approved", "rejected"]
            responses = await asyncio.gather(
                *(
                    client.post(
                        f"/api/approvals/{approval_id}/decide",
                        headers=headers,
                        json={"decision": choice, "reason": f"contender-{idx}"},
                    )
                    for idx, choice in enumerate(decisions)
                )
            )
            statuses = [resp.status_code for resp in responses]
            assert statuses.count(200) == 1, f"round {round_idx}: {statuses}"
            assert statuses.count(409) == len(decisions) - 1, f"round {round_idx}: {statuses}"

            winner = next(resp.json() for resp in responses if resp.status_code == 200)
            winning_status = str(winner["status"])
            assert winning_status in {"approved", "rejected"}

            # Every loser's 409 reflects the real persisted status, never stale "pending".
            for resp in responses:
                if resp.status_code == 409:
                    assert winning_status in str(resp.json()["detail"]), resp.json()

            stored_approval = (
                await client.get(f"/api/approvals/{approval_id}", headers=headers)
            ).json()
            assert stored_approval["status"] == winning_status

            events = await list_events(client, headers, run["id"])
            assert_strictly_monotonic_from_one([event["sequence"] for event in events])
            assert [event["sequence"] for event in events] == await stored_sequences(run["id"])

            event_types = [event["event_type"] for event in events]
            run_detail = (await client.get(f"/api/runs/{run['id']}", headers=headers)).json()
            if winning_status == "approved":
                assert run_detail["status"] == "completed"
                assert event_types.count("approval.approved") == 1
                assert event_types.count("approval.rejected") == 0
                assert event_types.count("tool.execution.completed") == 1
                assert event_types.count("run.completed") == 1
                assert event_types.count("run.cancelled") == 0
                assert await count_tool_audits(run["id"], "allowed") == 1
            else:
                assert run_detail["status"] == "cancelled"
                assert event_types.count("approval.rejected") == 1
                assert event_types.count("approval.approved") == 0
                assert event_types.count("tool.execution.completed") == 0
                assert event_types.count("run.cancelled") == 1
                assert event_types.count("run.completed") == 0
                assert await count_tool_audits(run["id"], "allowed") == 0

    async def test_concurrent_distinct_approvals_interleaved_with_runs_and_events(
        self, soak_env: dict[str, Any]
    ) -> None:
        """8 parallel approval decisions + 8 new runs + 24 event writes stay atomic & ordered."""
        client: httpx.AsyncClient = soak_env["client"]
        headers: dict[str, str] = soak_env["headers"]
        agent_id: str = soak_env["agent_id"]
        organization_id: str = soak_env["organization_id"]

        seeded_runs = await asyncio.gather(
            *(
                create_approval_run(client, headers, agent_id, f"distinct-approval-{i}")
                for i in range(8)
            )
        )
        seeded_ids = [run["id"] for run in seeded_runs]
        approvals = (await client.get("/api/approvals", headers=headers)).json()
        by_run = {
            item["run_id"]: item["id"]
            for item in approvals
            if item["run_id"] in seeded_ids and item["status"] == "pending"
        }
        assert len(by_run) == 8

        expected_decision = {
            rid: ("approved" if idx % 2 == 0 else "rejected") for idx, rid in enumerate(seeded_ids)
        }

        burst = await asyncio.gather(
            *(
                client.post(
                    f"/api/approvals/{by_run[rid]}/decide",
                    headers=headers,
                    json={"decision": expected_decision[rid]},
                )
                for rid in seeded_ids
            ),
            *(
                create_directive_run(client, headers, agent_id, f"interleaved-dir-{i}")
                for i in range(8)
            ),
            *(
                append_concurrently(
                    organization_id=organization_id,
                    run_id=rid,
                    agent_id=agent_id,
                    count=3,
                )
                for rid in seeded_ids
            ),
        )

        decision_responses: list[httpx.Response] = list(burst[:8])  # type: ignore[arg-type]
        new_directive_runs: list[dict[str, Any]] = list(burst[8:16])  # type: ignore[arg-type]

        assert all(resp.status_code == 200 for resp in decision_responses), [
            resp.text for resp in decision_responses if resp.status_code != 200
        ]

        for rid in seeded_ids:
            detail = (await client.get(f"/api/runs/{rid}", headers=headers)).json()
            expected_status = "completed" if expected_decision[rid] == "approved" else "cancelled"
            assert detail["status"] == expected_status
            seqs = await stored_sequences(rid)
            assert_strictly_monotonic_from_one(seqs)
            assert detail["last_sequence"] == seqs[-1]

        for run in new_directive_runs:
            assert await stored_sequences(run["id"]) == [1]


# ---------------------------------------------------------------------------
# 3. Ordered live event fan-out, abort recovery, and allocator LRU bounds
# ---------------------------------------------------------------------------


class TestEventOrderingAndFailureRecoveryUnderSoak:
    async def test_concurrent_event_bus_fanout_stays_strictly_ordered_over_many_bursts(
        self, soak_env: dict[str, Any]
    ) -> None:
        """10 consecutive concurrent bursts fan out 2..101 in exact ascending order."""
        client: httpx.AsyncClient = soak_env["client"]
        headers: dict[str, str] = soak_env["headers"]
        agent_id: str = soak_env["agent_id"]
        organization_id: str = soak_env["organization_id"]
        service = EventService(bus=event_bus)

        run = await create_directive_run(client, headers, agent_id, "ordered fanout soak")
        queue = event_bus.subscribe(run["id"])
        delivered: list[int] = []
        try:
            for burst_idx in range(10):
                await append_concurrently(
                    organization_id=organization_id,
                    run_id=run["id"],
                    agent_id=agent_id,
                    count=10,
                    service=service if burst_idx % 2 == 0 else None,
                    cycle=burst_idx,
                )
                while not queue.empty():
                    delivered.append(int(queue.get_nowait()["sequence"]))
                assert in_flight_publish_count() == 0
        finally:
            event_bus.unsubscribe(run["id"], queue)

        assert delivered == list(range(2, 102))
        assert await stored_sequences(run["id"]) == list(range(1, 102))
        assert event_bus.subscriber_count() == 0
        assert event_bus.topic_count() == 0

    async def test_failed_event_flush_unblocks_higher_sequences_and_leaks_nothing(
        self, soak_env: dict[str, Any]
    ) -> None:
        """If a lower in-flight sequence aborts or fails to flush, nothing stalls or leaks."""
        bus = EventBus()
        run_id = "run_abort_recovery"
        scope = sequence_scope(run_id, "org_abort")
        queue = bus.subscribe(run_id)
        try:
            seq_a = reserve_sequence(scope, 0, track_run_publish=run_id)
            seq_b = reserve_sequence(scope, 0, track_run_publish=run_id)
            seq_c = reserve_sequence(scope, 0, track_run_publish=run_id)
            assert [seq_a, seq_b, seq_c] == [1, 2, 3]

            # Higher sequences flush first while seq_a is still in flight -> buffered.
            await publish_sequenced_event(bus, run_id, seq_c, {"run_id": run_id, "sequence": seq_c})
            await publish_sequenced_event(bus, run_id, seq_b, {"run_id": run_id, "sequence": seq_b})
            assert queue.qsize() == 0

            # seq_a fails/aborts -> seq_b and seq_c flush immediately in ascending order.
            await abort_sequenced_event(run_id, seq_a)
            received = [queue.get_nowait()["sequence"] for _ in range(queue.qsize())]
            assert received == [2, 3]
            assert in_flight_publish_count() == 0
        finally:
            bus.unsubscribe(run_id, queue)

        # Also exercise a real DB flush failure (FK violation on nonexistent run_id)
        # through both EventService.emit and append_event.
        organization_id: str = soak_env["organization_id"]
        agent_id: str = soak_env["agent_id"]
        service = EventService(bus=event_bus)
        factory = get_session_factory()

        async with factory() as session:
            with pytest.raises(Exception):
                await service.emit(
                    session,
                    organization_id=organization_id,
                    run_id="run_nonexistent_fk",
                    agent_id=agent_id,
                    event_type="agent.message",
                    payload={"broken": True},
                )
            await session.rollback()

        async with factory() as session:
            with pytest.raises(Exception):
                await append_event(
                    session,
                    organization_id=organization_id,
                    run_id="run_nonexistent_fk",
                    agent_id=agent_id,
                    event_type="agent.message",
                    payload={"broken": True},
                )
            await session.rollback()

        assert in_flight_publish_count() == 0
        assert active_sequence_scope_count() == 0

    async def test_sequence_cache_bounds_memory_and_recovers_evicted_runs(
        self, soak_env: dict[str, Any]
    ) -> None:
        """Creating >MAX_SCOPES runs caps memory and evicted runs recover from DB max."""
        client: httpx.AsyncClient = soak_env["client"]
        headers: dict[str, str] = soak_env["headers"]
        agent_id: str = soak_env["agent_id"]
        organization_id: str = soak_env["organization_id"]

        total_runs = DEFAULT_MAX_SEQUENCE_SCOPES + 32
        first_run = await create_directive_run(client, headers, agent_id, "oldest-run")

        # Create enough newer runs in batches to evict ``first_run`` from the LRU map.
        batch_size = 16
        for start in range(0, total_runs - 1, batch_size):
            count = min(batch_size, (total_runs - 1) - start)
            responses = await asyncio.gather(
                *(
                    client.post(
                        "/api/runs",
                        headers=headers,
                        json={"agent_id": agent_id, "directive": f"evict-{start + offset}"},
                    )
                    for offset in range(count)
                )
            )
            assert all(resp.status_code == 201 for resp in responses)
            assert sequence_high_water_size() <= DEFAULT_MAX_SEQUENCE_SCOPES

        assert sequence_high_water_size() == DEFAULT_MAX_SEQUENCE_SCOPES
        assert active_sequence_scope_count() == 0

        # Concurrent writes against the evicted run must resume cleanly at 2..9.
        returned = await append_concurrently(
            organization_id=organization_id,
            run_id=first_run["id"],
            agent_id=agent_id,
            count=8,
        )
        assert sorted(returned) == list(range(2, 10))
        assert await stored_sequences(first_run["id"]) == list(range(1, 10))
        assert sequence_high_water_size() == DEFAULT_MAX_SEQUENCE_SCOPES
        assert active_sequence_scope_count() == 0


# ---------------------------------------------------------------------------
# 4. Extended WebSocket replay + live burst soak
# ---------------------------------------------------------------------------


class TestWebSocketSoakStability:
    async def test_repeated_websocket_replay_and_live_bursts_do_not_drop_or_leak(
        self, soak_env: dict[str, Any]
    ) -> None:
        """8 WS cycles: cursor replay + concurrent live bursts deliver every event once."""
        client: httpx.AsyncClient = soak_env["client"]
        headers: dict[str, str] = soak_env["headers"]
        agent_id: str = soak_env["agent_id"]
        organization_id: str = soak_env["organization_id"]
        app = soak_env["app"]
        token: str = soak_env["token"]

        run_ids: list[str] = []
        for idx in range(8):
            run = await create_directive_run(client, headers, agent_id, f"ws-soak-{idx}")
            await append_concurrently(
                organization_id=organization_id,
                run_id=run["id"],
                agent_id=agent_id,
                count=3,
                cycle=idx,
            )
            run_ids.append(run["id"])

        async def _live_concurrent_burst(rid: str, count: int) -> list[int]:
            factory = get_session_factory()

            async def _one(writer: int) -> int:
                async with factory() as session:
                    row = await append_event(
                        session,
                        organization_id=organization_id,
                        run_id=rid,
                        agent_id=agent_id,
                        event_type="agent.message",
                        payload={"live_burst_writer": writer},
                    )
                    await session.commit()
                    return int(row.sequence)

            return list(await asyncio.gather(*(_one(w) for w in range(count))))

        await dispose_engine()
        try:
            with warnings.catch_warnings(record=True) as caught:
                warnings.simplefilter("always")
                with TestClient(app) as sync_client:
                    for rid in run_ids:
                        # Replay from cursor=2 (expects 3, 4), then stream 8 concurrent live events.
                        with sync_client.websocket_connect(
                            f"/ws/runs/{rid}?after_sequence=2&token={token}",
                            headers=ORIGIN,
                        ) as ws:
                            replayed = [ws.receive_json(), ws.receive_json()]
                            assert [item["sequence"] for item in replayed] == [3, 4]

                            emitted = ws.portal.call(_live_concurrent_burst, rid, 8)
                            assert sorted(emitted) == list(range(5, 13))

                            live_received = [ws.receive_json() for _ in range(8)]
                            assert [item["sequence"] for item in live_received] == list(
                                range(5, 13)
                            )

                        assert event_bus.subscriber_count() == 0
                        assert event_bus.topic_count() == 0
                        assert in_flight_publish_count() == 0

                runtime_warnings = [
                    str(w.message) for w in caught if issubclass(w.category, RuntimeWarning)
                ]
                assert not runtime_warnings, runtime_warnings
        finally:
            await dispose_engine()

        for rid in run_ids:
            persisted = await list_events(client, headers, rid)
            assert [event["sequence"] for event in persisted] == list(range(1, 13))
