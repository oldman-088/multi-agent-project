"""Stability and resilience tests for the orchestration engine.

``tests/orchestrator/test_engine.py``, ``test_scheduler_engine.py`` and
``test_integration.py`` pin the engine's functional behaviour one feature at a
time. This module stresses the engine *as a whole* and pins the stability
properties a long-lived multi-agent deployment needs, mapping one-to-one onto
the stability/resilience task's four areas:

* **budgeted replanning** — ``replan_budget`` extends the per-plan retry
  budget exactly once per plan, is bounded, is per-task (one task's replans
  never consume another task's budget), recovers downstream work, and parks a
  task only after its full ``(retries + 1) × (replans + 1)`` attempt budget is
  exhausted;
* **behaviour under mixed load** — a large deterministic manifest mixing
  instant, slow, transiently-failing and permanently-failing tasks (plus their
  dependants) under a tight concurrency cap keeps every invariant: the cap is
  honoured, budgets are neither exceeded nor shared, failures stay isolated to
  their subtree, reviewer verdicts never cross tasks, repeated runs of the
  same mission are stable, and the report stays JSON-serializable. The same
  invariants are pinned for :class:`orchestrator.scheduler.Scheduler`;
* **retry and rollback** — a rejected verifier pass rolls ``done`` tasks back
  through ``ready`` for a bounded corrective pass that preserves dependency
  order; a task that fails after the rollback is parked instead of vanishing;
* **ledger state** — the append-only state log (:mod:`orchestrator.state`),
  the task register audit trail (سجل المهام), and the docs/API.md journey
  ledger record every transition exactly once, in order, legally (no
  transition ever leaves a terminal state), with monotonic timestamps and
  correct attempt numbers, and survive a JSON round trip. The API journeys
  speak exactly the documented endpoints of ``docs/API.md`` — including a 503
  retry storm and a kill switch that engages mid-mission.

Every mission is awaited through :func:`run`, which bounds the whole run with
``asyncio.wait_for`` so a lost wake-up or deadlock fails the test instead of
hanging it. These tests run inside the QA merge gate
(``backend.app.orchestrator.qa`` scope ``orchestrator`` → ``pytest
tests/orchestrator``), and :class:`TestQaMergeGateWiring` pins that wiring as
a regression test: if the gate's pytest scope or this file's location ever
drift apart, CI goes red instead of silently excluding the suite from the
merge decision.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pytest

import orchestrator.engine as engine_module
from backend.app.orchestrator.qa import default_checks
from orchestrator.engine import (
    BackendApiError,
    BackendTaskExecutor,
    OrchestrationEngine,
    TaskExecutionRecord,
    TaskRegister,
)
from orchestrator.manifest import Task, parse_manifest
from orchestrator.scheduler import Scheduler, ScheduleRunReport
from orchestrator.state import (
    ALLOWED_TRANSITIONS,
    DONE,
    FAILED,
    QUEUED,
    RUNNING,
    StateLog,
    TaskState,
)

REPO_ROOT = Path(__file__).resolve().parents[2]

#: Hard wall-clock bound for one mission; a deadlocked run fails, never hangs.
MISSION_TIMEOUT = 15.0


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------


def task_doc(
    task_id: str,
    dependencies: tuple[str, ...] = (),
    *,
    status: str = "ready",
    title: str | None = None,
    assignee: str = "worker-1",
) -> dict[str, Any]:
    """One task record of the manifest document shape from docs/ORCHESTRATION.md."""
    return {
        "id": task_id,
        "title": title or f"Task {task_id}",
        "assignee": assignee,
        "status": status,
        "dependencies": list(dependencies),
    }


def manifest(*tasks: dict[str, Any]) -> dict[str, Any]:
    """A manifest document with exactly the ``tasks`` field."""
    return {"tasks": list(tasks)}


async def run(
    engine: OrchestrationEngine,
    doc: dict[str, Any] | None = None,
    *,
    directive: str = "Deliver the coordinated multi agent release with verified slices",
    timeout: float = MISSION_TIMEOUT,
    **kwargs: Any,
) -> Any:
    """Execute one mission inside a wall-clock bound."""
    coro = engine.execute_mission(directive, doc, **kwargs)
    return await asyncio.wait_for(coro, timeout=timeout)


class ConcurrencyProbe:
    """Track the peak number of worker invocations alive at the same time."""

    def __init__(self) -> None:
        self.current = 0
        self.peak = 0

    def enter(self) -> None:
        self.current += 1
        self.peak = max(self.peak, self.current)

    def leave(self) -> None:
        self.current -= 1


class StatusHistoryRecord(TaskExecutionRecord):
    """A ``TaskExecutionRecord`` that remembers every ``status`` assignment.

    The engine builds its records through the module-level ``TaskExecutionRecord``
    name, so substituting this subclass lets a test observe the *intermediate*
    states (including the rollback's re-entry through ``ready``) that the
    finished report no longer shows.
    """

    def __setattr__(self, name: str, value: object) -> None:
        object.__setattr__(self, name, value)
        if name == "status":
            history = list(getattr(self, "status_history", []))
            history.append(str(value))
            object.__setattr__(self, "status_history", history)


def status_history(record: TaskExecutionRecord) -> list[str]:
    return list(getattr(record, "status_history", []))


def make_task(
    task_id: str,
    dependencies: tuple[str, ...] = (),
    *,
    status: str = "ready",
    title: str | None = None,
) -> Task:
    return Task(
        id=task_id,
        title=title or f"Task {task_id}",
        assignee="worker-1",
        status=status,
        dependencies=dependencies,
    )


def state_sequence(report: ScheduleRunReport, task_id: str) -> list[str]:
    return [t.to_state for t in report.transitions if t.task_id == task_id]


def assert_legal_history(transitions: Any) -> None:
    """Replay an append-only ledger and prove every transition was legal.

    The first record of a task must be its enqueue (``None`` → ``queued``);
    every later record must leave the state the previous record entered, along
    an edge of :data:`orchestrator.state.ALLOWED_TRANSITIONS` — so no history
    can ever contain a move out of a terminal state, and every ``running``
    record carries a strictly increasing attempt number. Timestamps never go
    backwards.
    """
    current: dict[str, TaskState] = {}
    last_timestamp = 0.0
    running_attempts: dict[str, int] = {}
    for transition in transitions:
        assert transition.timestamp >= last_timestamp, "ledger timestamps went backwards"
        last_timestamp = transition.timestamp
        if transition.from_state is None:
            assert transition.task_id not in current, "task enqueued twice"
            assert transition.to_state == QUEUED
        else:
            assert current[transition.task_id] == transition.from_state
            assert transition.to_state in ALLOWED_TRANSITIONS[current[transition.task_id]], (
                f"illegal ledger move {transition.from_state} -> {transition.to_state} "
                f"for {transition.task_id}"
            )
        if transition.to_state == RUNNING:
            assert transition.attempt > running_attempts.get(transition.task_id, 0)
            running_attempts[transition.task_id] = transition.attempt
        current[transition.task_id] = transition.to_state


def _documented_endpoint_rows() -> list[tuple[str, str]]:
    """Read the machine-readable endpoint table out of docs/API.md."""
    text = (REPO_ROOT / "docs" / "API.md").read_text(encoding="utf-8")
    return [
        (match.group(1), match.group(2))
        for match in re.finditer(
            r"^\|\s*(GET|POST|PUT|PATCH|DELETE)\s*\|\s*(/api/[^|\s]+)\s*\|", text, re.MULTILINE
        )
    ]


def assert_only_documented_calls(calls: list[tuple[str, str]]) -> None:
    """Every (method, path) the journeys made is one row of docs/API.md."""
    rows = _documented_endpoint_rows()
    assert rows, "docs/API.md must carry the machine-readable endpoint table"
    patterns = [
        (method, re.compile("^" + re.escape(path).replace(re.escape("{id}"), "[^/]+") + "$"))
        for method, path in rows
    ]
    for call_method, call_path in calls:
        assert any(
            call_method == row_method and pattern.match(call_path)
            for row_method, pattern in patterns
        ), f"call {call_method} {call_path} is not a documented docs/API.md endpoint"


# ---------------------------------------------------------------------------
# A scripted docs/API.md backend for resilience journeys
# ---------------------------------------------------------------------------


class ScriptedApiBackend:
    """A deterministic docs/API.md backend scripted per task prompt.

    The executor is built with ``prompt_template="{id}"``, so the prompt *is*
    the task id. Per prompt:

    * ``failed_creates[prompt]`` — the first N ``POST /api/runs`` attempts fail
      with ``503`` (a backend overload storm the engine must retry through);
    * ``run_outcomes[prompt]`` — the terminal run status (``completed`` or
      ``failed``);
    * ``polls_to_terminal[prompt]`` — the run stays ``running`` for that many
      ``GET /api/runs/{id}`` polls before its terminal status;
    * ``engage_after_prompt`` — the kill switch engages the moment that task's
      run is polled to its terminal state (a mid-mission emergency stop).

    Every request is recorded as ``(method, path)`` so a test can prove only
    documented endpoints were used.
    """

    def __init__(
        self,
        *,
        failed_creates: Mapping[str, int] | None = None,
        run_outcomes: Mapping[str, str] | None = None,
        polls_to_terminal: Mapping[str, int] | None = None,
        engage_after_prompt: str | None = None,
    ) -> None:
        self.calls: list[tuple[str, str]] = []
        self.runs: dict[str, dict[str, Any]] = {}
        self.engaged = False
        self._failed_creates = dict(failed_creates or {})
        self._run_outcomes = dict(run_outcomes or {})
        self._polls_to_terminal = dict(polls_to_terminal or {})
        self._engage_after_prompt = engage_after_prompt
        self._create_counts: dict[str, int] = {}
        self._poll_counts: dict[str, int] = {}
        self._next_run = 0

    def create_calls(self) -> list[tuple[str, str]]:
        return [call for call in self.calls if call == ("POST", "/api/runs")]

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Mapping[str, Any] | None = None,
    ) -> Any:
        self.calls.append((method, path))
        await asyncio.sleep(0)  # let sibling dispatches genuinely interleave
        if method == "GET" and path == "/api/system/emergency-stop":
            return {"engaged": self.engaged, "reason": "drill" if self.engaged else None}
        if method == "POST" and path == "/api/runs":
            prompt = str((json_body or {}).get("prompt"))
            count = self._create_counts.get(prompt, 0) + 1
            self._create_counts[prompt] = count
            if count <= self._failed_creates.get(prompt, 0):
                raise BackendApiError(method, path, 503, "backend overloaded")
            self._next_run += 1
            run_id = f"run-{self._next_run}"
            outcome = self._run_outcomes.get(prompt, "completed")
            final = outcome if outcome in {"failed", "cancelled"} else "completed"
            self.runs[run_id] = {
                "id": run_id,
                "agent_id": str((json_body or {}).get("agent_id")),
                "status": "created",
                "output_text": f"delivered {prompt}" if final == "completed" else "",
                "error_message": None
                if final == "completed"
                else f"{prompt} failed on the backend",
                "_final": final,
                "_prompt": prompt,
                "_polls": 0,
            }
            return dict(self.runs[run_id])
        match = re.fullmatch(r"/api/runs/([^/]+)(/events|/cancel)?", path)
        if match:
            run_id, suffix = match.group(1), match.group(2)
            run = self.runs[run_id]
            if method == "GET" and suffix is None:
                polls = self._poll_counts.get(run_id, 0) + 1
                self._poll_counts[run_id] = polls
                needed = self._polls_to_terminal.get(str(run["_prompt"]), 1)
                if polls < needed:
                    return {**run, "status": "running"}
                run["status"] = run["_final"]
                if str(run["_prompt"]) == self._engage_after_prompt:
                    self.engaged = True
                return dict(run)
            if method == "GET" and suffix == "/events":
                return []
            if method == "POST" and suffix == "/cancel":
                run["status"] = "cancelled"
                return dict(run)
        raise AssertionError(f"undocumented call {method} {path}")


def api_executor(backend: ScriptedApiBackend) -> BackendTaskExecutor:
    return BackendTaskExecutor(backend, agent_id="agent-resilience", prompt_template="{id}")


# ---------------------------------------------------------------------------
# 1. Budgeted replanning (إعادة التخطيط بميزانية)
# ---------------------------------------------------------------------------


class TestBudgetedReplanning:
    async def test_replan_budget_of_two_recovers_a_task_that_fails_across_plans(self) -> None:
        seen: list[tuple[int, int]] = []

        async def worker(task: Task, attempt: int, replan: int) -> str:
            seen.append((attempt, replan))
            if attempt < 5:
                raise RuntimeError(f"fails until attempt 5 (replan {replan})")
            return f"recovered:{task.id}"

        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=1, replan_budget=2)
        report = await run(engine, manifest(task_doc("stubborn")))

        record = report.tasks["stubborn"]
        assert record.status == "done"
        # Plans of two attempts each: two retries in plan 0, two in plan 1,
        # success on the first attempt of plan 2.
        assert seen == [(1, 0), (2, 0), (3, 1), (4, 1), (5, 2)]
        assert record.attempts == 5
        assert record.replan_count == 2
        assert record.error is None

    async def test_a_retry_inside_the_replanned_plan_keeps_the_new_plan_number(self) -> None:
        seen: list[tuple[int, int]] = []

        async def worker(task: Task, attempt: int, replan: int) -> str:
            seen.append((attempt, replan))
            if attempt < 4:
                raise RuntimeError(f"fails until attempt 4 (replan {replan})")
            return "ok"

        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=1, replan_budget=1)
        report = await run(engine, manifest(task_doc("stubborn")))

        record = report.tasks["stubborn"]
        assert record.status == "done"
        # Attempt 3 fails *inside* the replanned plan, so attempt 4 retries with
        # the same plan number instead of consuming another replan.
        assert seen == [(1, 0), (2, 0), (3, 1), (4, 1)]
        assert record.attempts == 4
        assert record.replan_count == 1

    async def test_exhausted_budget_parks_after_exactly_the_full_attempt_budget(self) -> None:
        seen: list[tuple[int, int]] = []

        async def worker(task: Task, attempt: int, replan: int) -> str:
            seen.append((attempt, replan))
            raise RuntimeError("hopeless")

        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=1, replan_budget=2)
        report = await run(engine, manifest(task_doc("hopeless")))

        record = report.tasks["hopeless"]
        # (1 per-plan retry + 1 initial) x (2 replans + 1 initial plan) = 6.
        assert seen == [(1, 0), (2, 0), (3, 1), (4, 1), (5, 2), (6, 2)]
        assert record.attempts == 6
        assert record.replan_count == 2
        assert record.status == "blocked"
        assert report.parked_task_ids == ["hopeless"]
        assert report.status == "verification_failed"

    async def test_replan_budgets_are_per_task_and_never_shared(self) -> None:
        seen: dict[str, list[tuple[int, int]]] = {}

        async def worker(task: Task, attempt: int, replan: int) -> str:
            seen.setdefault(task.id, []).append((attempt, replan))
            if attempt < 3:
                raise RuntimeError(f"fails until attempt 3 (replan {replan})")
            return "ok"

        engine = OrchestrationEngine(
            worker=worker, max_concurrency=2, max_retries_per_plan=0, replan_budget=2
        )
        report = await run(engine, manifest(task_doc("stubborn-a"), task_doc("stubborn-b")))

        # Both stubborn tasks consumed their *own* full budget in the same wave;
        # neither task's replans were consumed by its peer.
        assert seen["stubborn-a"] == [(1, 0), (2, 1), (3, 2)]
        assert seen["stubborn-b"] == [(1, 0), (2, 1), (3, 2)]
        for task_id in ("stubborn-a", "stubborn-b"):
            record = report.tasks[task_id]
            assert record.status == "done"
            assert record.attempts == 3
            assert record.replan_count == 2
        assert report.status == "completed"
        assert report.parked_task_ids == []

    async def test_a_replan_recovery_unblocks_the_downstream_chain(self) -> None:
        started: list[str] = []

        async def worker(task: Task, attempt: int, _replan: int) -> str:
            started.append(task.id)
            if task.id == "root" and attempt < 3:
                raise RuntimeError("root fails until its second replan")
            return f"done:{task.id}"

        doc = manifest(
            task_doc("root"),
            task_doc("mid", ("root",)),
            task_doc("leaf", ("mid",)),
        )
        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=0, replan_budget=2)
        report = await run(engine, doc)

        record = report.tasks["root"]
        assert record.status == "done"
        assert record.attempts == 3
        assert record.replan_count == 2
        # The replan genuinely recovered the chain: mid and leaf ran after the
        # root's replanned success (the root's extra entries are its retries).
        assert list(dict.fromkeys(started)) == ["root", "mid", "leaf"]
        assert all(rec.status == "done" for rec in report.tasks.values())
        assert report.status == "completed"
        assert report.verifier_summary == "Acceptance verifier confirmed 3/3 task(s) done"

    async def test_reviewer_request_changes_consumes_the_replan_budget_and_clears_the_error(
        self,
    ) -> None:
        replans: list[int] = []

        async def worker(task: Task, _attempt: int, replan: int) -> str:
            replans.append(replan)
            return f"output:{replan}"

        async def reviewer(task: Task, _output: str, _strict_retry: bool) -> str:
            current_replan = replans[-1]
            verdict = "request_changes" if current_replan < 2 else "approve"
            return json.dumps({"verdict": verdict, "summary": f"review of {task.id}"})

        engine = OrchestrationEngine(
            worker=worker, reviewer=reviewer, max_retries_per_plan=0, replan_budget=2
        )
        report = await run(engine, manifest(task_doc("gated")))

        record = report.tasks["gated"]
        assert replans == [0, 1, 2]
        assert record.status == "done"
        assert record.attempts == 3
        assert record.replan_count == 2
        # The last rejection reason was recorded mid-flight, but the eventual
        # approval cleared the error and stored the final verdict.
        assert record.error is None
        assert record.review_verdict == {
            "verdict": "approve",
            "summary": "review of gated",
        }
        assert record.output == "output:2"


# ---------------------------------------------------------------------------
# 2. Behaviour under mixed load (السلوك تحت الحمل المختلط)
# ---------------------------------------------------------------------------


def mixed_manifest() -> dict[str, Any]:
    """24 tasks: instant, slow, transiently-failing, doomed, and dependants."""
    tasks = [task_doc(f"inst-{index}") for index in range(8)]
    tasks += [task_doc(f"slow-{index}") for index in range(6)]
    tasks += [task_doc(f"flaky-{index}") for index in range(4)]
    tasks += [task_doc(f"doomed-{index}") for index in range(2)]
    tasks += [task_doc(f"dep-of-doomed-{index}", (f"doomed-{index % 2}",)) for index in range(4)]
    return manifest(*tasks)


async def mixed_worker(task: Task, attempt: int, replan: int, probe: ConcurrencyProbe) -> str:
    probe.enter()
    try:
        if task.id.startswith("doomed"):
            raise RuntimeError("permanently broken")
        if task.id.startswith("flaky") and attempt < 3:
            raise RuntimeError(f"transient #{attempt}")
        if task.id.startswith("slow"):
            await asyncio.sleep(0.01)
        return f"output:{task.id}:a{attempt}:r{replan}"
    finally:
        probe.leave()


class TestMixedLoadResilience:
    async def test_mixed_manifest_under_a_tight_cap_keeps_every_invariant(self) -> None:
        probe = ConcurrencyProbe()

        async def worker(task: Task, attempt: int, replan: int) -> str:
            return await mixed_worker(task, attempt, replan, probe)

        engine = OrchestrationEngine(
            worker=worker, max_concurrency=3, max_retries_per_plan=1, replan_budget=1
        )
        report = await run(engine, mixed_manifest())

        done_ids = (
            {f"inst-{i}" for i in range(8)}
            | {f"slow-{i}" for i in range(6)}
            | {f"flaky-{i}" for i in range(4)}
        )
        parked_ids = {f"doomed-{i}" for i in range(2)} | {f"dep-of-doomed-{i}" for i in range(4)}

        # The cap was really used and never exceeded, under the full mix.
        assert probe.peak == 3
        assert report.max_parallel_observed == 3

        for task_id in done_ids:
            record = report.tasks[task_id]
            assert record.status == "done", task_id
        for index in range(4):
            record = report.tasks[f"flaky-{index}"]
            assert record.attempts == 3
            assert record.replan_count == 1
        for index in range(2):
            record = report.tasks[f"doomed-{index}"]
            assert record.status == "blocked"
            # The full budget (1 retry + 1) x (1 replan + 1) = 4 attempts was
            # burned exactly, then the task was parked.
            assert record.attempts == 4
            assert record.replan_count == 1
            assert record.error == "permanently broken"
        for index in range(4):
            record = report.tasks[f"dep-of-doomed-{index}"]
            assert record.status == "blocked"
            assert record.attempts == 0  # never dispatched
            assert record.error == "Blocked by upstream parked/failed dependency"

        assert report.parked_task_ids == sorted(parked_ids)
        assert report.verifier_passed is True
        assert report.status == "completed_with_parked"

        payload = report.to_dict()
        assert json.loads(json.dumps(payload)) == payload
        assert set(payload["tasks"]) == done_ids | parked_ids

    async def test_mixed_reviewer_verdicts_under_load_stay_per_task(self) -> None:
        calls: list[tuple[str, bool]] = []
        task_ids = ["clean-0", "clean-1", "clean-2", "prose-1", "changes-1", "changes-2"]

        async def worker(task: Task, attempt: int, _replan: int) -> str:
            return f"out:{task.id}:{attempt}"

        async def reviewer(task: Task, output: str, strict_retry: bool) -> str:
            # A cross-talk bug would feed one task's output to another's review.
            assert output.startswith(f"out:{task.id}:"), "reviewer saw another task's output"
            calls.append((task.id, strict_retry))
            attempt = int(output.rsplit(":", 1)[1])
            if task.id == "prose-1":
                if not strict_retry:
                    return "ship it, looks great"  # malformed verdict -> strict retry
                return json.dumps({"verdict": "approve", "summary": "strict ok"})
            if task.id == "changes-1":
                verdict = "request_changes" if attempt == 1 else "approve"
            elif task.id == "changes-2":
                verdict = "request_changes" if attempt < 3 else "approve"
            else:
                verdict = "approve"
            return json.dumps({"verdict": verdict, "summary": f"review {attempt}"})

        engine = OrchestrationEngine(
            worker=worker, reviewer=reviewer, max_concurrency=3, max_retries_per_plan=1
        )
        report = await run(engine, manifest(*(task_doc(tid) for tid in task_ids)))

        per_task = {tid: [strict for tid_, strict in calls if tid_ == tid] for tid in task_ids}
        assert per_task["prose-1"] == [False, True]  # exactly one strict retry
        assert per_task["changes-1"] == [False, False]
        assert per_task["changes-2"] == [False, False, False]
        assert per_task["clean-0"] == [False]
        assert per_task["clean-1"] == [False]
        assert per_task["clean-2"] == [False]

        expected_attempts = {
            "clean-0": 1,
            "clean-1": 1,
            "clean-2": 1,
            "prose-1": 1,
            "changes-1": 2,
            "changes-2": 3,
        }
        for task_id, attempts in expected_attempts.items():
            record = report.tasks[task_id]
            assert record.status == "done", task_id
            assert record.attempts == attempts
            assert record.error is None

    async def test_repeated_runs_of_the_same_mission_are_stable(self) -> None:
        """The same mixed mission must land on the same outcome every time."""

        async def worker(task: Task, attempt: int, _replan: int) -> str:
            if task.id == "flaky-mid" and attempt < 3:
                raise RuntimeError("transient")
            if task.id == "root" and attempt < 2:
                raise RuntimeError("transient")
            if task.id == "doomed":
                raise RuntimeError("permanent")
            return f"done:{task.id}"

        doc = manifest(
            task_doc("root"),
            task_doc("flaky-mid"),
            task_doc("doomed"),
            task_doc("leaf", ("root",)),
            task_doc("indep-0"),
            task_doc("indep-1"),
        )
        outcomes: list[Any] = []
        for _iteration in range(5):
            engine = OrchestrationEngine(
                worker=worker, max_concurrency=3, max_retries_per_plan=1, replan_budget=1
            )
            report = await run(engine, doc)
            outcomes.append(
                (
                    report.status,
                    report.verifier_passed,
                    tuple(report.parked_task_ids),
                    tuple(
                        (task_id, rec.status, rec.attempts, rec.replan_count)
                        for task_id, rec in sorted(report.tasks.items())
                    ),
                )
            )

        assert outcomes[0] == outcomes[1] == outcomes[2] == outcomes[3] == outcomes[4]
        status, verifier_passed, parked, task_rows = outcomes[0]
        assert status == "completed_with_parked"
        assert verifier_passed is True
        assert parked == ("doomed",)
        by_id = {row[0]: row[1:] for row in task_rows}
        assert by_id["root"] == ("done", 2, 0)
        assert by_id["flaky-mid"] == ("done", 3, 1)
        assert by_id["doomed"] == ("blocked", 4, 1)
        assert by_id["leaf"] == ("done", 1, 0)

    async def test_scheduler_under_mixed_load_isolates_failures_and_honours_the_cap(self) -> None:
        in_runner = 0
        peak = 0

        async def runner(task: Task, attempt: int) -> str:
            nonlocal in_runner, peak
            in_runner += 1
            peak = max(peak, in_runner)
            try:
                if task.id == "broken":
                    raise RuntimeError("never works")
                if task.id == "flaky" and attempt == 1:
                    raise RuntimeError("flaky once")
                if task.id.startswith("slow"):
                    await asyncio.sleep(0.01)
                return f"ok:{task.id}"
            finally:
                in_runner -= 1

        tasks = [
            make_task("flaky"),
            make_task("broken"),
            make_task("slow-0"),
            make_task("slow-1"),
            make_task("slow-2"),
            make_task("after-flaky", ("flaky",)),
            make_task("after-broken", ("broken",)),
        ]
        scheduler = Scheduler(runner=runner, max_concurrency=3, max_attempts=2)
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=MISSION_TIMEOUT)

        assert report.max_parallel_observed <= 3
        assert peak <= 3
        assert set(report.done_ids) == {"flaky", "slow-0", "slow-1", "slow-2", "after-flaky"}
        assert set(report.failed_ids) == {"broken", "after-broken"}
        assert report.run_of("flaky").attempts == 2  # recovered on the retry
        assert report.run_of("after-flaky").attempts == 1  # ran after its dep recovered
        broken = report.run_of("broken")
        assert broken.attempts == 2  # bounded by max_attempts, never exceeded
        assert "retry budget of 2" in (broken.error or "")
        orphan = report.run_of("after-broken")
        assert orphan.attempts == 0  # never started
        assert "failed" in (orphan.error or "")
        assert report.ok is False

    async def test_scheduler_ledger_stays_legal_under_concurrent_mixed_load(self) -> None:
        tick = 0.0

        def clock() -> float:
            nonlocal tick
            tick += 1.0
            return tick

        async def runner(task: Task, attempt: int) -> str:
            if task.id == "broken-0":
                raise RuntimeError("never works")
            if task.id.startswith("flaky") and attempt == 1:
                raise RuntimeError("flaky once")
            return f"ok:{task.id}"

        tasks = [
            make_task("root-0"),
            make_task("root-1"),
            make_task("mid-0", ("root-0",)),
            make_task("mid-1", ("root-1",)),
            make_task("leaf", ("mid-0", "mid-1")),
            make_task("flaky-0"),
            make_task("flaky-1"),
            make_task("flaky-2"),
            make_task("broken-0"),
            make_task("dep-of-broken", ("broken-0",)),
            make_task("indep-0"),
            make_task("indep-1"),
        ]
        log = StateLog(clock=clock)
        scheduler = Scheduler(runner=runner, max_concurrency=4, max_attempts=2, state_log=log)
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=MISSION_TIMEOUT)

        # The report is the ledger, the ledger is legal, and the clock is real.
        assert report.transitions == log.transitions
        assert_legal_history(report.transitions)
        timestamps = [t.timestamp for t in report.transitions]
        assert timestamps == sorted(timestamps)
        assert len(set(timestamps)) == len(timestamps)

        assert set(report.done_ids) == {t.id for t in tasks} - {"broken-0", "dep-of-broken"}
        assert set(report.failed_ids) == {"broken-0", "dep-of-broken"}
        # The doomed chain shows the documented lifecycle even under load.
        assert state_sequence(report, "broken-0") == [
            QUEUED,
            RUNNING,
            QUEUED,
            RUNNING,
            FAILED,
        ]
        assert state_sequence(report, "dep-of-broken") == [QUEUED, FAILED]
        assert state_sequence(report, "flaky-0") == [
            QUEUED,
            RUNNING,
            QUEUED,
            RUNNING,
            DONE,
        ]


# ---------------------------------------------------------------------------
# 3. Retry and rollback (إعادة المحاولة والإعادة)
# ---------------------------------------------------------------------------


class TestRetryAndRollback:
    async def test_verifier_rollback_moves_done_tasks_back_through_ready(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(engine_module, "TaskExecutionRecord", StatusHistoryRecord)
        passes: list[int] = []

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            return f"done:{task.id}"

        async def verifier(
            _directive: str, records: dict[str, TaskExecutionRecord]
        ) -> tuple[bool, str]:
            passes.append(len(passes) + 1)
            if len(passes) == 1:
                return False, "integration proof missing"
            return True, "all slices verified"

        engine = OrchestrationEngine(worker=worker, verifier=verifier, max_concurrency=2)
        report = await run(engine, manifest(task_doc("a"), task_doc("b")), max_verifier_passes=2)

        # The rollback is a real state transition: done -> ready -> done again.
        for task_id in ("a", "b"):
            assert status_history(report.tasks[task_id]) == [
                "ready",
                "in_progress",
                "done",
                "ready",
                "in_progress",
                "done",
            ]
            assert report.tasks[task_id].attempts == 2
        assert passes == [1, 2]
        assert report.verifier_summary == "all slices verified"
        assert report.status == "completed"

    async def test_the_corrective_pass_preserves_dependency_order(self) -> None:
        events: list[str] = []

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            events.append(f"start:{task.id}")
            await asyncio.sleep(0.002)
            events.append(f"end:{task.id}")
            return "ok"

        async def verifier(
            _directive: str, records: dict[str, TaskExecutionRecord]
        ) -> tuple[bool, str]:
            return len(events) > 4, "verifier"

        doc = manifest(task_doc("upstream"), task_doc("downstream", ("upstream",)))
        engine = OrchestrationEngine(worker=worker, verifier=verifier, max_concurrency=2)
        report = await run(engine, doc, max_verifier_passes=2)

        # Both passes re-ran upstream before downstream: the rollback re-enters
        # the DAG through the dependency gate, not around it.
        assert events == [
            "start:upstream",
            "end:upstream",
            "start:downstream",
            "end:downstream",
            "start:upstream",
            "end:upstream",
            "start:downstream",
            "end:downstream",
        ]
        assert report.tasks["upstream"].attempts == 2
        assert report.tasks["downstream"].attempts == 2
        assert report.verifier_passed is True

    async def test_a_task_that_fails_after_rollback_is_parked_and_fails_verification(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(engine_module, "TaskExecutionRecord", StatusHistoryRecord)

        async def worker(task: Task, attempt: int, _replan: int) -> str:
            if task.id == "degraded" and attempt >= 2:
                raise RuntimeError("broke after the rollback")
            return f"done:{task.id}"

        async def verifier(
            _directive: str, records: dict[str, TaskExecutionRecord]
        ) -> tuple[bool, str]:
            if any(rec.status == "blocked" for rec in records.values()):
                return False, "a rolled-back task ended parked"
            return False, "integration proof missing"

        doc = manifest(task_doc("stable"), task_doc("degraded"))
        engine = OrchestrationEngine(
            worker=worker, verifier=verifier, max_retries_per_plan=0, replan_budget=0
        )
        report = await run(engine, doc, max_verifier_passes=2)

        degraded = report.tasks["degraded"]
        # Succeeded in pass 1, rolled back to ready, then failed and parked.
        assert status_history(degraded) == [
            "ready",
            "in_progress",
            "done",
            "ready",
            "in_progress",
            "blocked",
        ]
        assert degraded.error == "broke after the rollback"
        assert report.tasks["stable"].attempts == 2  # the stable task re-ran anyway
        assert report.parked_task_ids == ["degraded"]
        assert report.verifier_passed is False
        assert report.status == "verification_failed"

    async def test_corrective_passes_are_bounded_by_max_verifier_passes(self) -> None:
        verifier_calls: list[int] = []

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            return f"done:{task.id}"

        async def verifier(
            _directive: str, records: dict[str, TaskExecutionRecord]
        ) -> tuple[bool, str]:
            verifier_calls.append(len(verifier_calls) + 1)
            return False, "gate never satisfied"

        engine = OrchestrationEngine(worker=worker, verifier=verifier, max_retries_per_plan=0)
        report = await run(
            engine,
            manifest(task_doc("a"), task_doc("b")),
            max_verifier_passes=3,
        )

        assert verifier_calls == [1, 2, 3]  # exactly max_verifier_passes passes
        # Each corrective pass re-ran every task exactly once — the rollback is
        # bounded, never an unbounded redo loop.
        assert report.tasks["a"].attempts == 3
        assert report.tasks["b"].attempts == 3
        assert report.verifier_passed is False
        assert report.status == "verification_failed"
        assert report.parked_task_ids == []


# ---------------------------------------------------------------------------
# 4. Ledger state (حالة السجل)
# ---------------------------------------------------------------------------


class TestLedgerState:
    async def test_state_log_records_the_retry_cycle_with_monotonic_clock(self) -> None:
        tick = 0

        def clock() -> float:
            nonlocal tick
            tick += 1
            return float(tick)

        async def runner(task: Task, attempt: int) -> str:
            if attempt < 3:
                raise RuntimeError(f"planned failure #{attempt}")
            return "recovered"

        log = StateLog(clock=clock)
        scheduler = Scheduler(runner=runner, max_concurrency=1, max_attempts=3, state_log=log)
        report = await asyncio.wait_for(
            scheduler.run([make_task("flaky")]), timeout=MISSION_TIMEOUT
        )

        assert report.transitions == log.transitions
        assert [(t.from_state, t.to_state, t.attempt) for t in report.transitions] == [
            (None, QUEUED, 0),
            (QUEUED, RUNNING, 1),
            (RUNNING, QUEUED, 1),
            (QUEUED, RUNNING, 2),
            (RUNNING, QUEUED, 2),
            (QUEUED, RUNNING, 3),
            (RUNNING, DONE, 3),
        ]
        timestamps = [t.timestamp for t in report.transitions]
        assert timestamps == [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0]  # monotonic, injectable
        assert report.run_of("flaky").state == DONE

    async def test_task_register_audit_trail_covers_the_api_journey(self) -> None:
        backend = ScriptedApiBackend(run_outcomes={"api": "failed"})
        register = TaskRegister.from_manifest(
            manifest(
                task_doc("contract", title="Define the shared API contract"),
                task_doc("api", ("contract",), title="Implement backend API slice"),
                task_doc("ui", ("contract",), title="Implement frontend UI slice"),
                task_doc("needs-api", ("api",), title="Build on the API slice"),
            )
        )
        engine = OrchestrationEngine(max_retries_per_plan=0)
        report = await asyncio.wait_for(
            engine.run_register_integration(register, api_executor(backend), directive="Journey"),
            timeout=MISSION_TIMEOUT,
        )

        def transitions_of(task_id: str) -> list[tuple[str, str, str]]:
            return [
                (t["from"], t["to"], t["reason"])
                for t in report.transitions
                if t["task_id"] == task_id
            ]

        # The audit trail is the proof of the journey: dispatch, then terminal.
        assert transitions_of("contract") == [
            ("ready", "in_progress", "dispatched to the backend"),
            ("in_progress", "done", "run run-1 completed"),
        ]
        assert transitions_of("api")[0] == ("ready", "in_progress", "dispatched to the backend")
        assert transitions_of("api")[-1] == ("in_progress", "failed", "api failed on the backend")
        assert transitions_of("needs-api") == [
            ("ready", "blocked", "blocked by parked upstream dependency"),
        ]
        assert all(transition["reason"] for transition in report.transitions)

        statuses = {t["id"]: t["status"] for t in report.register["tasks"]}
        assert statuses == {
            "contract": "done",
            "api": "failed",
            "ui": "done",
            "needs-api": "blocked",
        }
        # The register document stays on-contract after the whole journey.
        parse_manifest(register.to_dict())
        assert report.status == "failed"
        assert set(report.published) == {"contract", "api", "ui"}
        assert_only_documented_calls(backend.calls)

    async def test_api_retry_storm_recovers_within_the_documented_endpoints(self) -> None:
        backend = ScriptedApiBackend(
            failed_creates={"t1": 2, "t2": 2, "t3": 2, "t4": 99},
        )
        register = TaskRegister.from_manifest(
            manifest(
                task_doc("t1"),
                task_doc("t2"),
                task_doc("t3"),
                task_doc("t4"),
                task_doc("needs-t4", ("t4",)),
            )
        )
        engine = OrchestrationEngine(max_retries_per_plan=2)
        report = await asyncio.wait_for(
            engine.run_register_integration(register, api_executor(backend), directive="Storm"),
            timeout=MISSION_TIMEOUT,
        )

        # Three tasks rode out the 503 storm on their third create attempt.
        for task_id in ("t1", "t2", "t3"):
            assert report.published[task_id].attempts == 3
            row = next(t for t in report.register["tasks"] if t["id"] == task_id)
            assert row["status"] == "done"
        # The permanently-overloaded task burned its retry budget and failed;
        # its dependant was parked without ever being published.
        row4 = next(t for t in report.register["tasks"] if t["id"] == "t4")
        assert row4["status"] == "failed"
        assert "t4" not in report.published
        needs_t4 = next(t for t in report.register["tasks"] if t["id"] == "needs-t4")
        assert needs_t4["status"] == "blocked"
        assert report.status == "failed"

        retries = [w for w in report.warnings if "retrying after backend overloaded" in w]
        assert len(retries) == 8  # 2 per recovered task x 3 + 2 before t4 failed
        assert_only_documented_calls(backend.calls)

    async def test_mid_mission_kill_switch_parks_later_dispatches(self) -> None:
        backend = ScriptedApiBackend(
            polls_to_terminal={"root-a": 1, "root-b": 3},
            engage_after_prompt="root-a",
        )
        register = TaskRegister.from_manifest(
            manifest(
                task_doc("root-a"),
                task_doc("root-b"),
                task_doc("child-a", ("root-a",)),
                task_doc("child-b", ("root-b",)),
            )
        )
        engine = OrchestrationEngine()
        report = await asyncio.wait_for(
            engine.run_register_integration(
                register, api_executor(backend), directive="Kill switch drill"
            ),
            timeout=MISSION_TIMEOUT,
        )

        statuses = {t["id"]: t["status"] for t in report.register["tasks"]}
        # The wave that was already in flight ran to its terminal state; the
        # kill switch parked everything that would have been dispatched after.
        assert statuses == {
            "root-a": "done",
            "root-b": "done",
            "child-a": "blocked",
            "child-b": "blocked",
        }
        assert set(report.published) == {"root-a", "root-b"}
        assert report.cancelled_on_emergency_stop is True
        assert report.status == "cancelled_on_emergency_stop"

        def transitions_of(task_id: str) -> list[tuple[str, str, str]]:
            return [
                (t["from"], t["to"], t["reason"])
                for t in report.transitions
                if t["task_id"] == task_id
            ]

        # The engine discovers the engaged switch when the next dispatch reads
        # ``GET /api/system/emergency-stop``: the children were dispatched, the
        # executor refused to create any run for them, and they were parked.
        assert transitions_of("child-a") == [
            ("ready", "in_progress", "dispatched to the backend"),
            ("in_progress", "blocked", "emergency stop engaged"),
        ]
        assert transitions_of("child-b") == [
            ("ready", "in_progress", "dispatched to the backend"),
            ("in_progress", "blocked", "emergency stop engaged"),
        ]
        # Nothing was published after the switch engaged: only the two wave-1 runs.
        assert len(backend.create_calls()) == 2
        assert_only_documented_calls(backend.calls)

    async def test_ledgers_survive_a_json_round_trip_after_a_stress_mission(self) -> None:
        probe = ConcurrencyProbe()

        async def worker(task: Task, attempt: int, replan: int) -> str:
            return await mixed_worker(task, attempt, replan, probe)

        engine = OrchestrationEngine(
            worker=worker, max_concurrency=3, max_retries_per_plan=1, replan_budget=1
        )
        report = await run(engine, mixed_manifest())
        payload = report.to_dict()
        assert json.loads(json.dumps(payload)) == payload

        async def runner(task: Task, attempt: int) -> str:
            if task.id == "flaky" and attempt == 1:
                raise RuntimeError("flaky once")
            return f"ok:{task.id}"

        log = StateLog()
        scheduler = Scheduler(runner=runner, max_concurrency=2, max_attempts=2, state_log=log)
        await asyncio.wait_for(scheduler.run([make_task("flaky"), make_task("solid")]), timeout=5)
        log_document = log.to_dict()
        assert json.loads(json.dumps(log_document)) == log_document
        assert set(log_document["states"]) == {"flaky", "solid"}

        backend = ScriptedApiBackend()
        register = TaskRegister.from_manifest(manifest(task_doc("one"), task_doc("two")))
        integration = await asyncio.wait_for(
            engine.run_register_integration(
                register, api_executor(backend), directive="Round trip"
            ),
            timeout=MISSION_TIMEOUT,
        )
        register_document = register.to_dict()
        assert json.loads(json.dumps(register_document)) == register_document
        parse_manifest(register_document)
        assert integration.status == "completed"


# ---------------------------------------------------------------------------
# 5. QA merge gate wiring
# ---------------------------------------------------------------------------


class TestQaMergeGateWiring:
    """The stability suite stays inside the QA merge gate's targets.

    Acceptance requires these tests to pass *within* the gate
    (``backend.app.orchestrator.qa``, scope ``orchestrator``): that gate lints
    and runs ``tests/orchestrator``. If the gate's pytest scope or this file's
    location ever drift apart, this test fails CI instead of letting the suite
    silently fall out of the merge decision.
    """

    def test_the_stability_suite_is_inside_the_gate_targets(self) -> None:
        gate = {check.name: check.argv for check in default_checks("orchestrator")}
        suite = REPO_ROOT / "tests" / "orchestrator" / "test_stability_resilience.py"
        assert suite.is_file()

        pytest_argv = gate["tests"]
        assert pytest_argv[1:3] == ("-m", "pytest")
        assert any(suite.is_relative_to(REPO_ROOT / target) for target in pytest_argv[3:-1]), (
            f"{suite} must stay inside the gate's pytest targets {pytest_argv[3:-1]}"
        )

        # The lint and format halves of the gate cover the suite's directory too.
        for name in ("ruff", "format"):
            assert "tests/orchestrator" in gate[name]
