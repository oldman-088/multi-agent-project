"""Acceptance: the orchestration engine and event bus under concurrency.

This is the only orchestrator-concurrency suite. It covers the five required
concurrency properties:

  1. **Concurrent multi-task DAG scheduling** — over large synthetic manifests,
     :func:`backend.app.orchestrator.scheduler.schedule_tasks` assigns every
     ready task exactly once, never double-books a worker inside a wave, and
     keeps every dependency in a strictly earlier wave — also when many
     manifests are planned at the same time from separate threads.
  2. **Workforce limits** — no wave uses more workers than the pool holds; the
     runtime scheduler (:class:`orchestrator.scheduler.Scheduler`) and the
     mission engine (:class:`orchestrator.engine.OrchestrationEngine`) never
     exceed ``max_concurrency``; pins survive a saturated pool.
  3. **No deadlock or stall** — every run finishes inside a hard timeout with
     progress on every round, including degenerate manifests where a pinned
     dependency defers to a later round and all other work must wait for it.
  4. **Continuation after a single failure** — one failing task parks only its
     own dependency chain while every independent task still completes.
  5. **Correct event ordering** — the runtime state log records one valid
     lifecycle per task, a task never starts before its dependencies are
     ``done``, and concurrent outbox writers on one run produce a single
     gapless, strictly ascending event sequence that fans out in that order.

The database-backed case uses an isolated SQLite (WAL) database and the real
FastAPI application, like the sibling acceptance suites.
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from backend.app.api.state import reset_services
from backend.app.core.db import dispose_engine, get_session_factory, init_schema
from backend.app.events.bus import (
    EventBus,
    EventService,
    in_flight_publish_count,
    publish_sequenced_event,
    reserve_sequence,
    reset_sequence_allocator,
)
from backend.app.main import create_app
from backend.app.models import Event
from backend.app.orchestrator.dag import build_dag
from backend.app.orchestrator.scheduler import Schedule, SchedulerError, schedule_tasks
from backend.app.services.event_service import append_event
from orchestrator.engine import OrchestrationEngine
from orchestrator.manifest import Task
from orchestrator.scheduler import Scheduler
from orchestrator.state import DONE, FAILED, QUEUED, RUNNING, StateLog

#: Hard ceiling for one scheduled run: a deadlock fails the suite, never hangs CI.
RUN_TIMEOUT_SECONDS = 30.0

ORIGIN = {"origin": "http://127.0.0.1:3000"}
OWNER_EMAIL = "orchestrator-concurrency@nexus.local"
OWNER_PASSWORD = "StrongOrchestratorPassword123!"


# ---------------------------------------------------------------------------
# Fixtures and manifest helpers
# ---------------------------------------------------------------------------


@pytest.fixture()
async def concurrency_env(
    tmp_path: Any, monkeypatch: pytest.MonkeyPatch
) -> AsyncIterator[dict[str, Any]]:
    """Isolated WAL database + initialized application with one owner account."""
    db_file = tmp_path / "orchestrator_concurrency.db"
    monkeypatch.setenv("NEXUS_DATABASE_URL", f"sqlite+aiosqlite:///{db_file}")
    monkeypatch.setenv("NEXUS_JWT_SECRET", "orchestrator-concurrency-secret-0123456789")
    monkeypatch.setenv("NEXUS_ENCRYPTION_KEY", "zZV4k3J1q0l9nQ7mYb8sC2dF5gH6jK0lM4nO9pQ1rS3tU=")

    await dispose_engine()
    reset_services()
    reset_sequence_allocator()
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
            "headers": headers,
            "organization_id": str(me["organization_id"]),
            "agent_id": str(agents[0]["id"]),
        }

    await dispose_engine()
    reset_services()
    reset_sequence_allocator()


def layered_manifest(
    *,
    layers: int = 4,
    width: int = 5,
    statuses: dict[str, str] | None = None,
    assignees: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build a layered DAG: every task in layer ``k`` depends on all of layer ``k - 1``.

    ``layers * width`` tasks — wide enough inside a layer to saturate a small
    worker pool, deep enough to prove wave ordering.
    """
    statuses = statuses or {}
    assignees = assignees or {}
    tasks: list[dict[str, Any]] = []
    previous: list[str] = []
    for layer in range(layers):
        current: list[str] = []
        for slot in range(width):
            task_id = f"L{layer}-T{slot}"
            tasks.append(
                {
                    "id": task_id,
                    "title": f"layer {layer} task {slot}",
                    "assignee": assignees.get(task_id, "unassigned"),
                    "status": statuses.get(task_id, "ready"),
                    "dependencies": list(previous),
                }
            )
            current.append(task_id)
        previous = current
    return {"tasks": tasks}


def plain_task(
    task_id: str, dependencies: tuple[str, ...] = (), assignee: str = "unassigned"
) -> Task:
    """A ready runtime task for the async schedulers."""
    return Task(
        id=task_id,
        title=f"task {task_id}",
        assignee=assignee,
        status="ready",
        dependencies=dependencies,
    )


def assert_schedule_invariants(schedule: Schedule) -> None:
    """Assert every conflict-free scheduling guarantee of one plan."""
    assert schedule.violations() == ()
    assert schedule.to_dict()["conflict_free"] is True

    placed: dict[str, int] = {}
    for wave in schedule.waves:
        workers_in_wave = wave.worker_ids()
        assert len(set(workers_in_wave)) == len(workers_in_wave), "worker double-booked in a wave"
        for assignment in wave.assignments:
            assert assignment.task_id not in placed, "task assigned twice"
            assert assignment.wave == wave.index
            placed[assignment.task_id] = wave.index

    # Every manifest task is either dispatched or explicitly skipped.
    skipped = {item.task_id for item in schedule.skipped}
    assert set(placed) | skipped == {task.id for task in schedule.dag.tasks}
    assert not set(placed) & skipped

    # Every dispatched dependency strictly precedes its dependent.
    for task_id in placed:
        for dep in schedule.dag.dependencies_of(task_id):
            assert dep not in placed or placed[dep] < placed[task_id], (
                f"dependency {dep!r} is not in an earlier wave than {task_id!r}"
            )


# ---------------------------------------------------------------------------
# 1. Concurrent multi-task DAG scheduling
# ---------------------------------------------------------------------------


class TestConcurrentDagScheduling:
    def test_large_layered_dag_plans_every_task_exactly_once(self) -> None:
        manifest = layered_manifest(layers=5, width=8)
        schedule = schedule_tasks(manifest, workers=["worker-1", "worker-2", "worker-3"])

        assert_schedule_invariants(schedule)
        assert len(schedule.assignments()) == 40
        assert schedule.skipped == ()
        # 8 tasks per layer over 3 workers -> each layer needs at least 3 waves.
        assert len(schedule.waves) >= 5 * 3

    def test_same_manifest_planned_from_many_threads_is_identical(self) -> None:
        """20 threads plan one manifest at once: one deterministic, conflict-free answer."""
        manifest = layered_manifest(layers=4, width=6)
        expected = schedule_tasks(manifest, workers=["worker-1", "worker-2"]).to_dict()

        with ThreadPoolExecutor(max_workers=20) as pool:
            results = list(
                pool.map(
                    lambda _index: schedule_tasks(
                        manifest, workers=["worker-2", "worker-1"]
                    ).to_dict(),
                    range(20),
                )
            )

        assert all(result == expected for result in results)
        assert all(result["conflict_free"] for result in results)

    def test_different_dags_planned_concurrently_never_conflict(self) -> None:
        """Each pool thread plans its own randomized DAG; every plan is conflict-free."""
        rng = random.Random(20240101)
        ready_or_done = ["ready", "ready", "ready", "done"]
        manifests = [
            layered_manifest(
                layers=rng.randint(1, 4),
                width=rng.randint(1, 5),
                statuses={
                    f"L{layer}-T{slot}": rng.choice(ready_or_done)
                    for layer in range(4)
                    for slot in range(5)
                },
            )
            for _ in range(16)
        ]

        with ThreadPoolExecutor(max_workers=8) as pool:
            schedules = list(
                pool.map(
                    lambda manifest: schedule_tasks(
                        manifest, workers=["worker-1", "worker-2", "worker-3"]
                    ),
                    manifests,
                )
            )

        for schedule in schedules:
            assert_schedule_invariants(schedule)


# ---------------------------------------------------------------------------
# 2. Workforce limits
# ---------------------------------------------------------------------------


class TestWorkforceLimits:
    def test_no_wave_exceeds_the_worker_pool(self) -> None:
        manifest = layered_manifest(layers=4, width=9)
        for pool in (
            ["worker-1"],
            ["worker-1", "worker-2"],
            ["worker-1", "worker-2", "worker-3", "worker-4"],
        ):
            schedule = schedule_tasks(manifest, workers=pool)
            assert_schedule_invariants(schedule)
            assert len(schedule.assignments()) == 36
            for wave in schedule.waves:
                assert 1 <= len(wave.assignments) <= len(pool)

    def test_pinned_tasks_never_share_a_worker_inside_a_wave(self) -> None:
        """Six tasks pinned to one worker must serialize across six waves."""
        manifest = {
            "tasks": [
                {
                    "id": f"P{index}",
                    "title": f"pinned {index}",
                    "assignee": "worker-1",
                    "status": "ready",
                    "dependencies": [],
                }
                for index in range(6)
            ]
        }
        schedule = schedule_tasks(manifest, workers=["worker-1", "worker-2"])
        assert_schedule_invariants(schedule)
        assert len(schedule.waves) == 6
        assert all(wave.worker_ids() == ("worker-1",) for wave in schedule.waves)
        assert {assignment.worker_id for assignment in schedule.assignments()} == {"worker-1"}

    async def test_runtime_scheduler_never_exceeds_max_concurrency(self) -> None:
        tasks = [plain_task(f"R{index}") for index in range(12)]
        state = {"in_flight": 0, "peak": 0}

        async def runner(task: Task, attempt: int) -> str:
            state["in_flight"] += 1
            state["peak"] = max(state["peak"], state["in_flight"])
            try:
                await asyncio.sleep(0.02)
                return task.id
            finally:
                state["in_flight"] -= 1

        for cap in (1, 2, 3, 4):
            state["peak"] = 0
            scheduler = Scheduler(runner=runner, max_concurrency=cap, max_attempts=1)
            report = await asyncio.wait_for(scheduler.run(tasks), timeout=RUN_TIMEOUT_SECONDS)
            assert report.max_parallel_observed <= cap, (cap, report.max_parallel_observed)
            assert state["peak"] <= cap, (cap, state["peak"])
            assert report.ok is True
            assert len(report.done_ids) == 12

    async def test_mission_engine_respects_max_concurrency(self) -> None:
        manifest = layered_manifest(layers=3, width=4)
        cap = 2
        state = {"in_flight": 0, "peak": 0}

        async def worker(task: Task, attempt: int, replan: int) -> str:
            state["in_flight"] += 1
            state["peak"] = max(state["peak"], state["in_flight"])
            try:
                await asyncio.sleep(0.01)
                return f"done {task.id}"
            finally:
                state["in_flight"] -= 1

        engine = OrchestrationEngine(worker=worker, max_concurrency=cap)
        report = await asyncio.wait_for(
            engine.execute_mission("deliver a small concurrent mission safely", manifest),
            timeout=RUN_TIMEOUT_SECONDS,
        )
        assert report.max_parallel_observed <= cap
        assert state["peak"] <= cap
        assert report.status == "completed"
        assert report.verifier_passed is True


# ---------------------------------------------------------------------------
# 3. No deadlock or stall
# ---------------------------------------------------------------------------


class TestNoDeadlockOrStall:
    def test_deferred_pinned_dependency_never_loses_to_its_dependent(self) -> None:
        """A pin that cannot be placed in round 0 must still precede its dependent.

        Regression guard: the planner used to compare a dependency's wave only
        against the *current* round, so ``d1`` (deferred because ``w1`` was
        busy) was placed after ``d2`` (which depends on it) and the plan failed
        its own invariant check with an internal ``SchedulerError``.
        """
        manifest = {
            "tasks": [
                {"id": "a", "title": "a", "assignee": "w1", "status": "ready", "dependencies": []},
                {"id": "c", "title": "c", "assignee": "w1", "status": "ready", "dependencies": []},
                {
                    "id": "d1",
                    "title": "d1",
                    "assignee": "w1",
                    "status": "ready",
                    "dependencies": [],
                },
                {
                    "id": "d2",
                    "title": "d2",
                    "assignee": "unassigned",
                    "status": "ready",
                    "dependencies": ["d1"],
                },
            ]
        }
        schedule = schedule_tasks(manifest, workers=["w1", "w2"])
        assert_schedule_invariants(schedule)
        placed = {
            assignment.task_id: wave.index
            for wave in schedule.waves
            for assignment in wave.assignments
        }
        assert set(placed) == {"a", "c", "d1", "d2"}
        assert placed["d1"] < placed["d2"]

    def test_randomized_manifests_always_produce_a_self_consistent_plan(self) -> None:
        """1200 randomized manifests: the planner never yields a conflicting plan."""
        rng = random.Random(7)
        statuses = ["ready"] * 8 + ["blocked", "done", "failed", "in_progress"]
        for _ in range(1200):
            size = rng.randint(1, 8)
            ids = [f"t{index}" for index in range(size)]
            workers = [f"w{index}" for index in range(rng.randint(1, 3))]
            tasks = [
                {
                    "id": task_id,
                    "title": task_id,
                    "assignee": rng.choice(workers) if rng.random() < 0.5 else "unassigned",
                    "status": rng.choice(statuses),
                    "dependencies": [dep for dep in ids[:index] if rng.random() < 0.35],
                }
                for index, task_id in enumerate(ids)
            ]
            rng.shuffle(tasks)
            schedule = schedule_tasks({"tasks": tasks}, workers=workers)
            assert_schedule_invariants(schedule)

    def test_blocked_chain_does_not_stall_the_rest_of_the_plan(self) -> None:
        manifest = layered_manifest(
            layers=3, width=3, statuses={"L0-T0": "failed", "L0-T1": "blocked"}
        )
        schedule = schedule_tasks(manifest, workers=["worker-1", "worker-2"])
        assert_schedule_invariants(schedule)
        skipped = {item.task_id: item.reason for item in schedule.skipped}
        assert skipped["L0-T0"].startswith("status is 'failed'")
        assert skipped["L0-T1"].startswith("status is 'blocked'")
        assert "L1-T0" in skipped and "can never complete" in skipped["L1-T0"]
        assert schedule.waves, "the independent remainder must still be planned"

    async def test_runtime_scheduler_terminates_when_every_attempt_fails(self) -> None:
        async def runner(task: Task, attempt: int) -> str:
            await asyncio.sleep(0)
            raise RuntimeError("always fails")

        scheduler = Scheduler(runner=runner, max_concurrency=1, max_attempts=2)
        report = await asyncio.wait_for(
            scheduler.run([plain_task("only")]), timeout=RUN_TIMEOUT_SECONDS
        )
        assert report.run_of("only").state == FAILED
        assert report.run_of("only").attempts == 2
        assert report.ok is False

    async def test_independent_fast_task_never_waits_for_a_slow_peer(self) -> None:
        completed: list[str] = []

        async def runner(task: Task, attempt: int) -> str:
            await asyncio.sleep(0.3 if task.id == "slow" else 0)
            completed.append(task.id)
            return task.id

        tasks = [plain_task("slow"), plain_task("fast")]
        scheduler = Scheduler(runner=runner, max_concurrency=2, max_attempts=1)
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=RUN_TIMEOUT_SECONDS)
        assert report.ok is True
        assert completed == ["fast", "slow"]


# ---------------------------------------------------------------------------
# 4. Continuation after a single task failure
# ---------------------------------------------------------------------------


class TestContinuationAfterSingleFailure:
    async def test_one_failure_parks_its_chain_and_lets_independents_finish(self) -> None:
        tasks = [
            plain_task("bad", assignee="w1"),
            plain_task("child", ("bad",), assignee="w2"),
            plain_task("good", assignee="w1"),
            plain_task("grandchild", ("good",), assignee="w2"),
        ]
        started: list[str] = []

        async def runner(task: Task, attempt: int) -> str:
            started.append(task.id)
            if task.id == "bad":
                raise RuntimeError("boom")
            return task.id

        scheduler = Scheduler(runner=runner, max_concurrency=2, max_attempts=1)
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=RUN_TIMEOUT_SECONDS)

        assert report.run_of("bad").state == FAILED
        assert report.run_of("child").state == FAILED
        assert "dependency 'bad' failed" in (report.run_of("child").error or "")
        assert report.run_of("good").state == DONE
        assert report.run_of("grandchild").state == DONE
        assert "child" not in started, "a parked dependent must never be started"
        assert report.done_ids == ("good", "grandchild")

    async def test_failure_with_retry_budget_still_finishes_other_branches(self) -> None:
        tasks = [plain_task("flaky", assignee="w1"), plain_task("fine", assignee="w2")]
        attempts: dict[str, int] = {}

        async def runner(task: Task, attempt: int) -> str:
            attempts[task.id] = attempt
            if task.id == "flaky" and attempt < 3:
                raise RuntimeError(f"flaky {attempt}")
            return task.id

        scheduler = Scheduler(runner=runner, max_concurrency=2, max_attempts=3)
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=RUN_TIMEOUT_SECONDS)
        assert report.run_of("flaky").state == DONE
        assert attempts["flaky"] == 3
        assert report.ok is True

    def test_planner_skips_exactly_the_failed_chain(self) -> None:
        manifest = {
            "tasks": [
                {
                    "id": "A",
                    "title": "A",
                    "assignee": "unassigned",
                    "status": "failed",
                    "dependencies": [],
                },
                {
                    "id": "B",
                    "title": "B",
                    "assignee": "unassigned",
                    "status": "ready",
                    "dependencies": ["A"],
                },
                {
                    "id": "C",
                    "title": "C",
                    "assignee": "unassigned",
                    "status": "ready",
                    "dependencies": [],
                },
                {
                    "id": "D",
                    "title": "D",
                    "assignee": "unassigned",
                    "status": "ready",
                    "dependencies": [],
                },
            ]
        }
        schedule = schedule_tasks(manifest, workers=["worker-1", "worker-2"])
        assert_schedule_invariants(schedule)
        assert {item.task_id for item in schedule.skipped} == {"A", "B"}
        assert {assignment.task_id for assignment in schedule.assignments()} == {"C", "D"}

    async def test_mission_engine_parks_failure_and_reports_partial_success(self) -> None:
        manifest = {
            "tasks": [
                {
                    "id": "boom",
                    "title": "boom",
                    "assignee": "w1",
                    "status": "ready",
                    "dependencies": [],
                },
                {
                    "id": "dep",
                    "title": "dep",
                    "assignee": "w2",
                    "status": "ready",
                    "dependencies": ["boom"],
                },
                {
                    "id": "solo",
                    "title": "solo",
                    "assignee": "w3",
                    "status": "ready",
                    "dependencies": [],
                },
            ]
        }

        async def worker(task: Task, attempt: int, replan: int) -> str:
            if task.id == "boom":
                raise RuntimeError("boom")
            return f"ok {task.id}"

        engine = OrchestrationEngine(worker=worker, max_concurrency=3, replan_budget=0)
        report = await asyncio.wait_for(
            engine.execute_mission("run a mission with one failing branch", manifest),
            timeout=RUN_TIMEOUT_SECONDS,
        )
        assert report.tasks["boom"].status == "blocked"
        assert report.tasks["dep"].status == "blocked"
        assert report.tasks["solo"].status == "done"
        assert report.status == "completed_with_parked"
        assert report.parked_task_ids == ["boom", "dep"]


# ---------------------------------------------------------------------------
# 5. Correct event ordering
# ---------------------------------------------------------------------------


def assert_valid_lifecycles(log: StateLog, task_ids: list[str]) -> None:
    """Every task has exactly one valid ``queued`` → ``running`` → terminal history."""
    for task_id in task_ids:
        history = log.transitions_for(task_id)
        assert history, f"{task_id} has no recorded history"
        assert history[0].from_state is None
        assert history[0].to_state == QUEUED
        for previous, current in zip(history, history[1:]):
            assert current.from_state == previous.to_state
            assert current.to_state in {RUNNING, QUEUED, DONE, FAILED}
        assert history[-1].to_state in {DONE, FAILED}
        running_attempts = [entry.attempt for entry in history if entry.to_state == RUNNING]
        assert running_attempts == sorted(running_attempts)


class TestCorrectEventOrdering:
    async def test_state_log_records_ordered_lifecycles_and_dependency_order(self) -> None:
        dag = build_dag(layered_manifest(layers=3, width=3))
        log = StateLog()
        completed: list[str] = []

        async def runner(task: Task, attempt: int) -> str:
            for dep in task.dependencies:
                assert log.state_of(dep) == DONE, (
                    f"{task.id} started before dependency {dep} completed"
                )
            await asyncio.sleep(0)
            completed.append(task.id)
            return task.id

        tasks = [dag.task(task_id) for task_id in dag.order]
        scheduler = Scheduler(runner=runner, max_concurrency=3, max_attempts=1, state_log=log)
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=RUN_TIMEOUT_SECONDS)

        assert report.ok is True
        assert_valid_lifecycles(log, [task.id for task in tasks])
        for task in tasks:
            for dep in task.dependencies:
                assert completed.index(dep) < completed.index(task.id)

    async def test_two_schedulers_running_at_once_keep_separate_logs(self) -> None:
        first_log = StateLog()
        second_log = StateLog()
        gate = asyncio.Event()

        async def runner(task: Task, attempt: int) -> str:
            await gate.wait()
            return task.id

        first_tasks = [plain_task("a1", assignee="w1"), plain_task("a2", ("a1",), assignee="w2")]
        second_tasks = [plain_task("b1", assignee="w1")]
        first = Scheduler(runner=runner, max_concurrency=2, max_attempts=1, state_log=first_log)
        second = Scheduler(runner=runner, max_concurrency=2, max_attempts=1, state_log=second_log)

        first_run = asyncio.create_task(first.run(first_tasks))
        second_run = asyncio.create_task(second.run(second_tasks))
        await asyncio.sleep(0.01)
        gate.set()
        reports = await asyncio.wait_for(
            asyncio.gather(first_run, second_run), timeout=RUN_TIMEOUT_SECONDS
        )

        assert all(report.ok for report in reports)
        assert {entry.task_id for entry in first_log.transitions} == {"a1", "a2"}
        assert {entry.task_id for entry in second_log.transitions} == {"b1"}
        assert first_log.state_of("b1") is None
        assert second_log.state_of("a1") is None

    async def test_concurrent_reservations_publish_in_strict_sequence_order(self) -> None:
        """32 writers reserve in jittered order; the bus still sees 1..32 ascending."""
        bus = EventBus()
        reset_sequence_allocator()
        run_id = "run_concurrency_ordering"
        subscriber = bus.subscribe(run_id)
        writer_count = 32
        # Front-load the writers whose reservation happens last.
        jitter = [0.02 * ((writer_count - index) % 4) for index in range(writer_count)]

        async def emit(index: int) -> int:
            await asyncio.sleep(jitter[index])
            allocated = reserve_sequence(f"run:{run_id}", 0, track_run_publish=run_id)
            await publish_sequenced_event(
                bus, run_id, allocated, {"run_id": run_id, "sequence": allocated, "writer": index}
            )
            return allocated

        try:
            allocated = await asyncio.gather(*(emit(index) for index in range(writer_count)))
            assert sorted(allocated) == list(range(1, writer_count + 1))
            delivered = [subscriber.get_nowait()["sequence"] for _ in range(subscriber.qsize())]
            assert delivered == list(range(1, writer_count + 1))
            assert in_flight_publish_count() == 0
        finally:
            bus.unsubscribe(run_id, subscriber)
            reset_sequence_allocator()


# ---------------------------------------------------------------------------
# 6. Database-backed concurrent outbox writers
# ---------------------------------------------------------------------------


async def _create_run_row(client: httpx.AsyncClient, headers: dict[str, str], agent_id: str) -> str:
    """Create a run through the API so the outbox writers have a valid parent."""
    response = await client.post(
        "/api/runs", headers=headers, json={"agent_id": agent_id, "directive": "outbox ordering"}
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


class TestDatabaseOutboxConcurrency:
    async def test_concurrent_writers_on_one_run_stay_gapless_and_ordered(
        self, concurrency_env: dict[str, Any]
    ) -> None:
        """24 concurrent DB writers extend the creation event into one gapless log."""
        organization_id: str = concurrency_env["organization_id"]
        agent_id: str = concurrency_env["agent_id"]
        client: httpx.AsyncClient = concurrency_env["client"]
        headers: dict[str, str] = concurrency_env["headers"]

        run_id = await _create_run_row(client, headers, agent_id)
        bus = EventBus()
        subscriber = bus.subscribe(run_id)
        writer_count = 24
        factory = get_session_factory()

        async def write(index: int) -> int:
            async with factory() as session:
                row = await append_event(
                    session,
                    organization_id=organization_id,
                    run_id=run_id,
                    agent_id=agent_id,
                    event_type="task.completed",
                    payload={"writer": index},
                )
                await session.commit()
                return int(row.sequence)

        try:
            sequences = await asyncio.gather(*(write(index) for index in range(writer_count)))
        finally:
            bus.unsubscribe(run_id, subscriber)

        # Sequence 1 is the run's own ``run.created`` event from the API call.
        assert sorted(sequences) == list(range(2, writer_count + 2))
        assert len(set(sequences)) == writer_count

        async with factory() as session:
            stored = (
                (
                    await session.execute(
                        select(Event.sequence)
                        .where(Event.run_id == run_id)
                        .order_by(Event.sequence.asc())
                    )
                )
                .scalars()
                .all()
            )
        assert list(stored) == list(range(1, writer_count + 2))

    async def test_concurrent_emit_on_two_runs_keeps_independent_counters(
        self, concurrency_env: dict[str, Any]
    ) -> None:
        """Two runs written at the same time never borrow each other's numbering."""
        organization_id: str = concurrency_env["organization_id"]
        agent_id: str = concurrency_env["agent_id"]
        client: httpx.AsyncClient = concurrency_env["client"]
        headers: dict[str, str] = concurrency_env["headers"]

        first = await _create_run_row(client, headers, agent_id)
        second = await _create_run_row(client, headers, agent_id)
        service = EventService(bus=EventBus())
        factory = get_session_factory()

        async def write(run_id: str, index: int) -> int:
            async with factory() as session:
                row = await service.emit(
                    session,
                    organization_id=organization_id,
                    run_id=run_id,
                    agent_id=agent_id,
                    event_type="agent.message",
                    payload={"writer": index, "run": run_id},
                )
                await session.commit()
                return int(row.sequence)

        jobs = [write(run_id, index) for run_id in (first, second) for index in range(10)]
        await asyncio.gather(*jobs)

        async with factory() as session:
            for run_id in (first, second):
                stored = (
                    (
                        await session.execute(
                            select(Event.sequence)
                            .where(Event.run_id == run_id)
                            .order_by(Event.sequence.asc())
                        )
                    )
                    .scalars()
                    .all()
                )
                # The creation event is sequence 1; the 10 concurrent appends follow.
                assert list(stored) == list(range(1, 12))

    async def test_database_backed_scheduled_run_under_concurrency(
        self, concurrency_env: dict[str, Any]
    ) -> None:
        """A concurrent mission writes one ordered event per task transition."""
        organization_id: str = concurrency_env["organization_id"]
        agent_id: str = concurrency_env["agent_id"]
        client: httpx.AsyncClient = concurrency_env["client"]
        headers: dict[str, str] = concurrency_env["headers"]

        run_id = await _create_run_row(client, headers, agent_id)
        factory = get_session_factory()
        write_lock = asyncio.Lock()
        counter = {"sequence": 1}

        async def record(task: Task, attempt: int) -> str:
            async with write_lock:
                counter["sequence"] += 1
                sequence = counter["sequence"]
                async with factory() as session:
                    await append_event(
                        session,
                        organization_id=organization_id,
                        run_id=run_id,
                        agent_id=agent_id,
                        event_type="task.completed",
                        payload={"task_id": task.id},
                        sequence=sequence,
                    )
                    await session.commit()
            await asyncio.sleep(0)
            return task.id

        tasks = [plain_task(f"job{index}") for index in range(6)]
        scheduler = Scheduler(runner=record, max_concurrency=3, max_attempts=1)
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=RUN_TIMEOUT_SECONDS)
        assert report.ok is True

        async with factory() as session:
            rows = (
                (
                    await session.execute(
                        select(Event.payload_json)
                        .where(Event.run_id == run_id)
                        .order_by(Event.sequence.asc())
                    )
                )
                .scalars()
                .all()
            )
        recorded_task_ids = [row for row in rows if "task_id" in row]
        assert len(recorded_task_ids) == 6


# ---------------------------------------------------------------------------
# 7. Explicit rejections instead of stalls
# ---------------------------------------------------------------------------


class TestExplicitRejectionsNotStalls:
    def test_no_workers_for_ready_tasks_is_an_error_not_a_stall(self) -> None:
        started = time.perf_counter()
        with pytest.raises(SchedulerError, match="no workers available"):
            schedule_tasks(layered_manifest(layers=1, width=2), workers=[])
        assert time.perf_counter() - started < 5.0

    def test_pin_outside_the_pool_is_an_error_not_a_stall(self) -> None:
        manifest = layered_manifest(layers=1, width=1, assignees={"L0-T0": "worker-9"})
        with pytest.raises(SchedulerError, match="not in the worker pool"):
            schedule_tasks(manifest, workers=["worker-1"])

    async def test_cancelling_a_run_does_not_leak_runners(self) -> None:
        """A cancelled mission releases its slots: a follow-up run completes normally."""
        started = asyncio.Event()
        state = {"in_flight": 0}

        async def runner(task: Task, attempt: int) -> str:
            state["in_flight"] += 1
            started.set()
            try:
                await asyncio.sleep(5)
                return task.id
            finally:
                state["in_flight"] -= 1

        scheduler = Scheduler(runner=runner, max_concurrency=1, max_attempts=1)
        task = asyncio.create_task(scheduler.run([plain_task("blocked-forever")]))
        await asyncio.wait_for(started.wait(), timeout=5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

        async def quick(task_: Task, attempt: int) -> str:
            return task_.id

        follow_up = Scheduler(runner=quick, max_concurrency=1, max_attempts=1)
        report = await asyncio.wait_for(
            follow_up.run([plain_task("after-cancel")]), timeout=RUN_TIMEOUT_SECONDS
        )
        assert report.ok is True


# ---------------------------------------------------------------------------
# 8. Fixture self-checks
# ---------------------------------------------------------------------------


class TestSuiteFixtures:
    def test_manifest_builder_is_deterministic(self) -> None:
        first = layered_manifest(layers=2, width=2)
        assert first == layered_manifest(layers=2, width=2)
        assert [task["id"] for task in first["tasks"]] == ["L0-T0", "L0-T1", "L1-T0", "L1-T1"]
        assert first["tasks"][2]["dependencies"] == ["L0-T0", "L0-T1"]

    def test_every_layered_task_is_ready_and_unassigned_by_default(self) -> None:
        manifest = layered_manifest(layers=2, width=3)
        assert all(task["status"] == "ready" for task in manifest["tasks"])
        assert all(task["assignee"] == "unassigned" for task in manifest["tasks"])
