"""Tests for ``orchestrator.engine`` — the multi-agent orchestration engine.

Maps one-to-one onto the orchestration task's acceptance criteria, against
``orchestrator/engine.py`` and the shared task-manifest contract at
``docs/ORCHESTRATION.md`` (see :mod:`orchestrator.manifest`):

* **parallel ready wave** — every task whose dependencies are satisfied starts
  in the same wave, genuinely concurrently (a task only finishes once all of
  its wave peers have entered the worker), and ``max_parallel_observed``
  attests the observed peak;
* **concurrency cap** — ``max_concurrency`` is never exceeded, and the cap is
  clamped to at least one;
* **state transitions** — every task moves ``ready → in_progress → done`` (or
  ``ready → in_progress → blocked``), and a task blocked by an upstream parked
  dependency goes ``ready → blocked`` without ever being dispatched;
* **retry** — a failed attempt retries automatically within the per-plan retry
  budget, and the reviewer's ``request_changes`` verdict retries exactly like an
  exception;
* **replan** — once the per-plan retries are spent the attempt budget replans
  (``replan_count`` grows, the worker sees the new replan number) and the task
  runs again;
* **parking** — an exhausted task is parked ``blocked`` while independent tasks
  still complete, and the mission reports ``completed_with_parked``;
* **strict-JSON reviewer retry** — malformed prose, a valid JSON object without
  a usable ``verdict``, and an unknown verdict all trigger exactly one strict
  retry; a second failure escalates to an error and parks the task;
* **verifier** — a rejected first pass resets the done tasks for one corrective
  pass; a verifier that never accepts fails verification;
* the module-level helpers (``build_default_plan``, ``detect_contract_warnings``,
  ``extract_directive_assumptions``), the default worker/reviewer/verifier, and
  the report shape (``contract_path``, ``to_dict``).

Every mission is awaited through :func:`run`, which bounds the whole run with
``asyncio.wait_for`` so a lost wake-up fails the test instead of hanging it.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

import orchestrator.engine as engine_module
from orchestrator.engine import (
    MissionExecutionReport,
    OrchestrationEngine,
    TaskExecutionRecord,
    build_default_plan,
    detect_contract_warnings,
    extract_directive_assumptions,
)
from orchestrator.manifest import CONTRACT_PATH, ManifestError, Task, parse_manifest

#: A directive long enough (and question-mark free) to record no assumptions.
DIRECTIVE = "Deliver the coordinated multi agent release with verified slices"

#: Hard wall-clock bound for one mission; a deadlocked run fails, never hangs.
MISSION_TIMEOUT = 10.0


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
    directive: str = DIRECTIVE,
    timeout: float = MISSION_TIMEOUT,
    **kwargs: Any,
) -> MissionExecutionReport:
    """Execute one mission inside a wall-clock bound."""
    coro = engine.execute_mission(directive, doc, **kwargs)
    return await asyncio.wait_for(coro, timeout=timeout)


class WaveBarrier:
    """Gate the worker until every expected task of the wave has entered it.

    A worker that awaits :meth:`wait` can only return once *all* of its wave
    peers have started, which is only possible when the engine really dispatches
    the ready wave concurrently.
    """

    def __init__(self, expected: int, *, timeout: float = 3.0) -> None:
        self._expected = expected
        self._timeout = timeout
        self.entered: list[str] = []
        self._open = asyncio.Event()

    def enter(self, task_id: str) -> None:
        self.entered.append(task_id)
        if len(self.entered) >= self._expected:
            self._open.set()

    async def wait(self) -> None:
        await asyncio.wait_for(self._open.wait(), timeout=self._timeout)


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
    states (``in_progress``) that the finished report no longer shows.
    """

    def __setattr__(self, name: str, value: object) -> None:
        object.__setattr__(self, name, value)
        if name == "status":
            history = list(getattr(self, "status_history", []))
            history.append(str(value))
            object.__setattr__(self, "status_history", history)


def status_history(record: TaskExecutionRecord) -> list[str]:
    return list(getattr(record, "status_history", []))


class TestParallelReadyWave:
    async def test_independent_ready_tasks_run_in_one_concurrent_wave(self) -> None:
        ids = ["alpha", "bravo", "charlie", "delta"]
        barrier = WaveBarrier(len(ids))

        async def worker(task: Task, attempt: int, replan: int) -> str:
            barrier.enter(task.id)
            await barrier.wait()
            return f"output:{task.id}:a{attempt}:r{replan}"

        engine = OrchestrationEngine(worker=worker, max_concurrency=4)
        report = await run(engine, manifest(*(task_doc(tid) for tid in ids)))

        # Every task was inside the worker before any of them returned.
        assert sorted(barrier.entered) == sorted(ids)
        assert report.max_parallel_observed == len(ids)
        assert report.status == "completed"
        assert all(report.tasks[tid].status == "done" for tid in ids)
        assert all(report.tasks[tid].output.startswith("output:") for tid in ids)

    async def test_single_ready_task_observes_one_parallel_slot(self) -> None:
        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            return f"done:{task.id}"

        engine = OrchestrationEngine(worker=worker)
        report = await run(engine, manifest(task_doc("solo")))

        assert report.max_parallel_observed == 1
        assert report.tasks["solo"].status == "done"

    async def test_empty_manifest_runs_no_task_and_fails_verification(self) -> None:
        engine = OrchestrationEngine()
        report = await run(engine, manifest())

        assert report.tasks == {}
        assert report.max_parallel_observed == 0
        assert report.verifier_passed is False
        assert report.status == "verification_failed"
        assert report.parked_task_ids == []

    async def test_dependencies_are_dispatched_in_separate_waves(self) -> None:
        started: list[str] = []

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            started.append(task.id)
            await asyncio.sleep(0.005)
            return f"done:{task.id}"

        doc = manifest(
            task_doc("root"),
            task_doc("left", ("root",)),
            task_doc("right", ("root",)),
            task_doc("sink", ("left", "right")),
        )
        engine = OrchestrationEngine(worker=worker, max_concurrency=8)
        report = await run(engine, doc)

        assert started[0] == "root"
        assert sorted(started[1:3]) == ["left", "right"]
        assert started[-1] == "sink"
        # The two mid-wave tasks are the widest point of the diamond.
        assert report.max_parallel_observed == 2
        assert all(rec.status == "done" for rec in report.tasks.values())

    async def test_a_task_starts_only_after_every_dependency_is_done(self) -> None:
        events: list[str] = []

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            events.append(f"start:{task.id}")
            await asyncio.sleep(0.005)
            events.append(f"end:{task.id}")
            return "ok"

        doc = manifest(
            task_doc("first"),
            task_doc("second", ("first",)),
            task_doc("third", ("second",)),
        )
        engine = OrchestrationEngine(worker=worker)
        await run(engine, doc)

        assert events == [
            "start:first",
            "end:first",
            "start:second",
            "end:second",
            "start:third",
            "end:third",
        ]


class TestConcurrencyCap:
    async def test_max_concurrency_cap_is_never_exceeded(self) -> None:
        ids = [f"task-{index}" for index in range(6)]
        probe = ConcurrencyProbe()

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            probe.enter()
            try:
                await asyncio.sleep(0.01)
                return f"done:{task.id}"
            finally:
                probe.leave()

        engine = OrchestrationEngine(worker=worker, max_concurrency=2)
        report = await run(engine, manifest(*(task_doc(tid) for tid in ids)))

        assert probe.peak == 2
        assert report.max_parallel_observed == 2
        assert report.max_parallel_observed <= 2
        assert all(report.tasks[tid].status == "done" for tid in ids)

    async def test_cap_of_one_runs_tasks_strictly_one_at_a_time(self) -> None:
        probe = ConcurrencyProbe()

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            probe.enter()
            try:
                await asyncio.sleep(0.002)
                return f"done:{task.id}"
            finally:
                probe.leave()

        engine = OrchestrationEngine(worker=worker, max_concurrency=1)
        report = await run(engine, manifest(*(task_doc(f"t{index}") for index in range(4))))

        assert probe.peak == 1
        assert report.max_parallel_observed == 1

    async def test_non_positive_concurrency_is_clamped_to_one(self) -> None:
        probe = ConcurrencyProbe()

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            probe.enter()
            try:
                await asyncio.sleep(0.002)
                return "ok"
            finally:
                probe.leave()

        engine = OrchestrationEngine(worker=worker, max_concurrency=0)
        report = await run(engine, manifest(*(task_doc(f"t{index}") for index in range(3))))

        assert probe.peak == 1
        assert report.max_parallel_observed == 1

    async def test_cap_applies_across_dependency_waves(self) -> None:
        probe = ConcurrencyProbe()

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            probe.enter()
            try:
                await asyncio.sleep(0.005)
                return "ok"
            finally:
                probe.leave()

        doc = manifest(
            task_doc("root"),
            *(task_doc(f"child-{index}", ("root",)) for index in range(5)),
        )
        engine = OrchestrationEngine(worker=worker, max_concurrency=3)
        report = await run(engine, doc)

        assert probe.peak == 3
        assert report.max_parallel_observed == 3
        assert all(rec.status == "done" for rec in report.tasks.values())


class TestStateTransitions:
    async def test_each_dispatched_task_moves_ready_in_progress_done(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(engine_module, "TaskExecutionRecord", StatusHistoryRecord)

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            await asyncio.sleep(0.002)
            return f"done:{task.id}"

        engine = OrchestrationEngine(worker=worker, max_concurrency=2)
        report = await run(engine, manifest(task_doc("a"), task_doc("b")))

        for tid in ("a", "b"):
            record = report.tasks[tid]
            assert isinstance(record, StatusHistoryRecord)
            assert status_history(record) == ["ready", "in_progress", "done"]

    async def test_parked_task_moves_ready_in_progress_blocked(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(engine_module, "TaskExecutionRecord", StatusHistoryRecord)

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            raise RuntimeError("permanently broken")

        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=0, replan_budget=0)
        report = await run(engine, manifest(task_doc("doomed")))

        record = report.tasks["doomed"]
        assert status_history(record) == ["ready", "in_progress", "blocked"]
        assert record.status == "blocked"
        assert record.error == "permanently broken"

    async def test_task_blocked_by_upstream_never_enters_in_progress(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(engine_module, "TaskExecutionRecord", StatusHistoryRecord)
        called: list[str] = []

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            called.append(task.id)
            raise RuntimeError("feed unreachable")

        doc = manifest(
            task_doc("feed"),
            task_doc("consumer", ("feed",)),
        )
        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=0, replan_budget=0)
        report = await run(engine, doc)

        assert called == ["feed"]
        assert status_history(report.tasks["consumer"]) == ["ready", "blocked"]
        assert report.tasks["consumer"].status == "blocked"
        assert report.tasks["consumer"].error == "Blocked by upstream parked/failed dependency"

    async def test_manifest_statuses_that_are_not_ready_are_not_dispatched(self) -> None:
        called: list[str] = []

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            called.append(task.id)
            return "ok"

        doc = manifest(
            task_doc("fresh"),
            task_doc("already-done", status="done"),
            task_doc("already-blocked", status="blocked"),
            task_doc("in-flight", status="in_progress"),
        )
        engine = OrchestrationEngine(worker=worker)
        report = await run(engine, doc)

        assert called == ["fresh"]
        assert report.tasks["already-done"].status == "done"
        assert report.tasks["already-blocked"].status == "blocked"
        assert report.tasks["in-flight"].status == "in_progress"
        assert report.tasks["fresh"].status == "done"
        # One parked task -> the mission reports the parked ids.
        assert report.parked_task_ids == ["already-blocked"]


class TestRetryAndReplan:
    async def test_transient_worker_failure_is_retried_within_the_plan(self) -> None:
        attempts: list[int] = []
        replans: list[int] = []

        async def worker(task: Task, attempt: int, replan: int) -> str:
            attempts.append(attempt)
            replans.append(replan)
            if attempt < 2:
                raise RuntimeError(f"transient #{attempt}")
            return f"recovered:{task.id}"

        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=1, replan_budget=0)
        report = await run(engine, manifest(task_doc("flaky")))

        record = report.tasks["flaky"]
        assert record.status == "done"
        assert record.attempts == 2
        assert record.replan_count == 0
        assert record.error is None
        assert attempts == [1, 2]
        assert replans == [0, 0]

    async def test_retry_budget_is_bounded_and_then_parks_the_task(self) -> None:
        attempts: list[int] = []

        async def worker(task: Task, attempt: int, _replan: int) -> str:
            attempts.append(attempt)
            raise RuntimeError("never works")

        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=2, replan_budget=0)
        report = await run(engine, manifest(task_doc("doomed")))

        record = report.tasks["doomed"]
        assert attempts == [1, 2, 3]  # 1 initial attempt + 2 retries
        assert record.attempts == 3
        assert record.status == "blocked"
        assert record.error == "never works"

    async def test_zero_retry_budget_parks_after_the_first_failure(self) -> None:
        attempts: list[int] = []

        async def worker(task: Task, attempt: int, _replan: int) -> str:
            attempts.append(attempt)
            raise RuntimeError("one shot")

        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=0, replan_budget=0)
        report = await run(engine, manifest(task_doc("once")))

        assert attempts == [1]
        assert report.tasks["once"].attempts == 1
        assert report.tasks["once"].status == "blocked"

    async def test_replan_extends_the_budget_and_the_worker_sees_the_replan(self) -> None:
        seen: list[tuple[int, int]] = []

        async def worker(task: Task, attempt: int, replan: int) -> str:
            seen.append((attempt, replan))
            if attempt < 3:
                raise RuntimeError(f"fails until the replan #{replan}")
            return "ok after replan"

        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=1, replan_budget=1)
        report = await run(engine, manifest(task_doc("stubborn")))

        record = report.tasks["stubborn"]
        assert record.status == "done"
        assert record.attempts == 3
        assert record.replan_count == 1
        assert seen == [(1, 0), (2, 0), (3, 1)]

    async def test_exhausted_retries_and_replans_park_with_the_full_attempt_count(self) -> None:
        attempts: list[int] = []

        async def worker(task: Task, attempt: int, _replan: int) -> str:
            attempts.append(attempt)
            raise RuntimeError("hopeless")

        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=1, replan_budget=1)
        report = await run(engine, manifest(task_doc("hopeless")))

        # (1 per-plan retry + 1 initial) x (1 replan + 1 initial plan) = 4 attempts.
        assert attempts == [1, 2, 3, 4]
        record = report.tasks["hopeless"]
        assert record.attempts == 4
        assert record.replan_count == 1
        assert record.status == "blocked"

    async def test_negative_budgets_are_clamped_to_zero(self) -> None:
        attempts: list[int] = []

        async def worker(task: Task, attempt: int, _replan: int) -> str:
            attempts.append(attempt)
            raise RuntimeError("nope")

        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=-5, replan_budget=-3)
        report = await run(engine, manifest(task_doc("clamped")))

        assert attempts == [1]
        assert report.tasks["clamped"].status == "blocked"

    async def test_parked_task_does_not_stop_independent_tasks(self) -> None:
        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            await asyncio.sleep(0.003)
            if task.id == "unstable-feed":
                raise RuntimeError("feed permanently unreachable")
            return f"done:{task.id}"

        doc = manifest(
            task_doc("stable-a"),
            task_doc("unstable-feed"),
            task_doc("stable-b"),
            task_doc("downstream-of-feed", ("unstable-feed",)),
        )
        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=1, replan_budget=1)
        report = await run(engine, doc)

        assert report.tasks["stable-a"].status == "done"
        assert report.tasks["stable-b"].status == "done"
        assert report.tasks["unstable-feed"].status == "blocked"
        assert report.tasks["downstream-of-feed"].status == "blocked"
        assert report.parked_task_ids == ["downstream-of-feed", "unstable-feed"]
        assert report.verifier_passed is True
        assert report.status == "completed_with_parked"

    async def test_all_tasks_parked_fails_verification(self) -> None:
        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            raise RuntimeError("all broken")

        engine = OrchestrationEngine(worker=worker, max_retries_per_plan=0, replan_budget=0)
        report = await run(engine, manifest(task_doc("a"), task_doc("b")))

        assert report.verifier_passed is False
        assert report.status == "verification_failed"
        assert report.parked_task_ids == ["a", "b"]


class TestReviewerStrictJsonRetry:
    async def test_prose_verdict_triggers_exactly_one_strict_retry(self) -> None:
        strict_flags: list[bool] = []

        async def reviewer(task: Task, output: str, strict_retry: bool) -> str:
            strict_flags.append(strict_retry)
            if not strict_retry:
                return "Looks good to me, ship it!"
            return json.dumps({"verdict": "approve", "summary": f"verified {task.id}"})

        engine = OrchestrationEngine(reviewer=reviewer)
        report = await run(engine, manifest(task_doc("slice")))

        record = report.tasks["slice"]
        assert strict_flags == [False, True]
        assert record.status == "done"
        assert record.review_verdict == {"verdict": "approve", "summary": "verified slice"}
        assert record.attempts == 1

    async def test_valid_json_without_a_verdict_field_is_rejected_and_retried(self) -> None:
        calls: list[tuple[bool, str]] = []

        async def worker(task: Task, attempt: int, _replan: int) -> str:
            return f"attempt-{attempt}"

        async def reviewer(task: Task, output: str, strict_retry: bool) -> str:
            calls.append((strict_retry, output))
            if strict_retry:
                return json.dumps({"verdict": "request_changes", "summary": "needs tests"})
            if output == "attempt-1":
                return json.dumps({"summary": "a summary but no verdict"})
            return json.dumps({"verdict": "approve", "summary": "good now"})

        engine = OrchestrationEngine(worker=worker, reviewer=reviewer, max_retries_per_plan=1)
        report = await run(engine, manifest(task_doc("slice")))

        record = report.tasks["slice"]
        assert calls == [
            (False, "attempt-1"),
            (True, "attempt-1"),
            (False, "attempt-2"),
        ]
        assert record.status == "done"
        assert record.attempts == 2
        assert record.review_verdict == {"verdict": "approve", "summary": "good now"}

    async def test_unknown_verdict_value_triggers_the_strict_retry(self) -> None:
        strict_flags: list[bool] = []

        async def reviewer(task: Task, _output: str, strict_retry: bool) -> str:
            strict_flags.append(strict_retry)
            if not strict_retry:
                return json.dumps({"verdict": "looks-fine"})
            return json.dumps({"verdict": "approve", "summary": "ok"})

        engine = OrchestrationEngine(reviewer=reviewer)
        report = await run(engine, manifest(task_doc("slice")))

        assert strict_flags == [False, True]
        assert report.tasks["slice"].status == "done"

    async def test_two_malformed_verdicts_escalate_and_park_the_task(self) -> None:
        strict_flags: list[bool] = []

        async def reviewer(task: Task, _output: str, strict_retry: bool) -> str:
            strict_flags.append(strict_retry)
            return "not json at all"

        engine = OrchestrationEngine(reviewer=reviewer, max_retries_per_plan=0, replan_budget=0)
        report = await run(engine, manifest(task_doc("slice")))

        record = report.tasks["slice"]
        assert strict_flags == [False, True]
        assert record.status == "blocked"
        assert record.review_verdict is None
        assert "invalid JSON after strict retry" in str(record.error)

    async def test_strict_retry_without_verdict_field_escalates(self) -> None:
        calls: list[bool] = []

        async def reviewer(task: Task, _output: str, strict_retry: bool) -> str:
            calls.append(strict_retry)
            return json.dumps({"summary": "still no verdict"})

        engine = OrchestrationEngine(reviewer=reviewer, max_retries_per_plan=0, replan_budget=0)
        report = await run(engine, manifest(task_doc("slice")))

        record = report.tasks["slice"]
        assert calls == [False, True]
        assert record.status == "blocked"
        assert "missing valid 'verdict'" in str(record.error)

    async def test_strict_retry_is_attempted_once_per_attempt_while_retrying(self) -> None:
        strict_flags: list[bool] = []

        async def reviewer(task: Task, _output: str, strict_retry: bool) -> str:
            strict_flags.append(strict_retry)
            return "prose, never JSON"

        engine = OrchestrationEngine(reviewer=reviewer, max_retries_per_plan=1, replan_budget=0)
        report = await run(engine, manifest(task_doc("slice")))

        assert strict_flags == [False, True, False, True]
        assert report.tasks["slice"].attempts == 2
        assert report.tasks["slice"].status == "blocked"

    async def test_request_changes_verdict_retries_and_clears_the_error_once_approved(
        self,
    ) -> None:
        verdicts = ["request_changes", "approve"]
        summaries: list[str] = []

        async def reviewer(task: Task, _output: str, strict_retry: bool) -> str:
            assert strict_retry is False
            verdict = verdicts.pop(0)
            summary = f"review {verdict}"
            summaries.append(summary)
            return json.dumps({"verdict": verdict, "summary": summary})

        engine = OrchestrationEngine(reviewer=reviewer, max_retries_per_plan=1)
        report = await run(engine, manifest(task_doc("slice")))

        record = report.tasks["slice"]
        assert summaries == ["review request_changes", "review approve"]
        assert record.status == "done"
        assert record.attempts == 2
        assert record.error is None
        assert record.review_verdict == {"verdict": "approve", "summary": "review approve"}

    async def test_review_failure_can_be_recovered_by_a_replan(self) -> None:
        verdicts = ["request_changes", "approve"]
        replans: list[int] = []

        async def worker(task: Task, _attempt: int, replan: int) -> str:
            replans.append(replan)
            return "output"

        async def reviewer(task: Task, _output: str, _strict_retry: bool) -> str:
            return json.dumps({"verdict": verdicts.pop(0), "summary": "gate"})

        engine = OrchestrationEngine(
            worker=worker,
            reviewer=reviewer,
            max_retries_per_plan=0,
            replan_budget=1,
        )
        report = await run(engine, manifest(task_doc("slice")))

        record = report.tasks["slice"]
        assert replans == [0, 1]
        assert record.replan_count == 1
        assert record.status == "done"


class TestVerifier:
    async def test_rejected_pass_resets_done_tasks_for_a_corrective_pass(self) -> None:
        passes: list[int] = []
        attempts: list[int] = []

        async def worker(task: Task, attempt: int, _replan: int) -> str:
            attempts.append(attempt)
            return f"attempt-{attempt}"

        async def verifier(
            directive: str, records: dict[str, TaskExecutionRecord]
        ) -> tuple[bool, str]:
            passes.append(len(passes) + 1)
            if len(passes) == 1:
                return False, "integration proof missing"
            return True, "all slices verified"

        engine = OrchestrationEngine(worker=worker, verifier=verifier, max_concurrency=2)
        report = await run(engine, manifest(task_doc("a"), task_doc("b")), max_verifier_passes=2)

        assert passes == [1, 2]
        # Both tasks re-ran: the corrective pass is each task's second attempt.
        assert sorted(attempts) == [1, 1, 2, 2]
        assert report.verifier_passed is True
        assert report.verifier_summary == "all slices verified"
        assert report.status == "completed"
        assert report.tasks["a"].attempts == 2
        assert report.tasks["b"].attempts == 2

    async def test_verifier_that_never_accepts_fails_the_mission(self) -> None:
        async def verifier(
            directive: str, records: dict[str, TaskExecutionRecord]
        ) -> tuple[bool, str]:
            return False, "gate never satisfied"

        engine = OrchestrationEngine(verifier=verifier)
        report = await run(engine, manifest(task_doc("a")), max_verifier_passes=1)

        assert report.verifier_passed is False
        assert report.verifier_summary == "gate never satisfied"
        assert report.status == "verification_failed"
        # The task itself succeeded; only acceptance verification failed.
        assert report.tasks["a"].status == "done"

    async def test_verifier_failure_with_parked_tasks_reports_verification_failed(self) -> None:
        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            if task.id == "bad":
                raise RuntimeError("broken")
            return "ok"

        async def verifier(
            directive: str, records: dict[str, TaskExecutionRecord]
        ) -> tuple[bool, str]:
            return False, "nope"

        engine = OrchestrationEngine(worker=worker, verifier=verifier, max_retries_per_plan=0)
        report = await run(
            engine, manifest(task_doc("good"), task_doc("bad")), max_verifier_passes=1
        )

        assert report.status == "verification_failed"
        assert report.parked_task_ids == ["bad"]

    async def test_default_verifier_counts_done_tasks(self) -> None:
        engine = OrchestrationEngine()
        report = await run(engine, manifest(task_doc("a"), task_doc("b", ("a",))))

        assert report.verifier_passed is True
        assert report.verifier_summary == "Acceptance verifier confirmed 2/2 task(s) done"
        assert report.status == "completed"
        assert report.parked_task_ids == []


class TestReportAndContract:
    async def test_report_references_the_shared_manifest_contract(self) -> None:
        engine = OrchestrationEngine()
        report = await run(engine, manifest(task_doc("a")))

        assert CONTRACT_PATH == "docs/ORCHESTRATION.md"
        assert report.contract_path == CONTRACT_PATH
        assert report.directive == DIRECTIVE

    async def test_report_to_dict_is_json_serializable_and_complete(self) -> None:
        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            return f"output:{task.id}"

        engine = OrchestrationEngine(worker=worker)
        report = await run(engine, manifest(task_doc("a")))

        payload = report.to_dict()
        assert json.loads(json.dumps(payload)) == payload
        assert payload["contract_path"] == CONTRACT_PATH
        assert payload["status"] == "completed"
        assert payload["max_parallel_observed"] == 1
        assert payload["verifier_passed"] is True
        assert payload["parked_task_ids"] == []
        assert payload["assumptions"] == []
        assert set(payload["tasks"]) == {"a"}
        entry = payload["tasks"]["a"]
        assert entry["id"] == "a"
        assert entry["title"] == "Task a"
        assert entry["assignee"] == "worker-1"
        assert entry["status"] == "done"
        assert entry["attempts"] == 1
        assert entry["replan_count"] == 0
        assert entry["output"] == "output:a"
        assert entry["error"] is None
        assert entry["review_verdict"] == {"verdict": "approve", "summary": "Verified a (8 chars)"}

    async def test_default_plan_is_used_when_no_manifest_is_supplied(self) -> None:
        engine = OrchestrationEngine()
        report = await run(engine, None, directive="Deliver the coordinated multi agent release")

        assert set(report.tasks) == {"AATM-plan-contract", "AATM-plan-impl-1", "AATM-plan-verify"}
        assert all(rec.status == "done" for rec in report.tasks.values())
        assert report.status == "completed"

    async def test_cyclic_manifest_is_rejected_before_any_dispatch(self) -> None:
        called: list[str] = []

        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            called.append(task.id)
            return "ok"

        doc = manifest(task_doc("a", ("b",)), task_doc("b", ("a",)))
        engine = OrchestrationEngine(worker=worker)

        with pytest.raises(ManifestError, match="cycle"):
            await run(engine, doc)
        assert called == []

    async def test_unknown_dependency_is_rejected_before_any_dispatch(self) -> None:
        async def worker(task: Task, _attempt: int, _replan: int) -> str:
            return "ok"

        doc = manifest(task_doc("a", ("ghost",)))
        engine = OrchestrationEngine(worker=worker)

        with pytest.raises(ManifestError, match="unknown task id"):
            await run(engine, doc)


class TestHelpers:
    def test_default_plan_with_a_single_task_is_a_valid_manifest(self) -> None:
        doc = build_default_plan("Deliver the release", task_count=1)
        tasks = parse_manifest(doc)

        assert len(tasks) == 1
        assert tasks[0].dependencies == ()

    def test_default_plan_with_two_tasks_chains_verify_onto_the_contract(self) -> None:
        doc = build_default_plan("Deliver the release", task_count=2)
        tasks = parse_manifest(doc)

        assert [t.id for t in tasks] == ["AATM-plan-contract", "AATM-plan-verify"]
        assert tasks[1].dependencies == ("AATM-plan-contract",)

    def test_default_plan_scales_to_ten_tasks_with_valid_dependencies(self) -> None:
        doc = build_default_plan("Deliver the release", task_count=10)
        tasks = {t.id: t for t in parse_manifest(doc)}

        assert len(tasks) == 10
        verify = tasks["AATM-plan-verify"]
        assert verify.dependencies
        assert all(dependency in tasks for dependency in verify.dependencies)
        for impl_id in verify.dependencies:
            assert tasks[impl_id].dependencies == ("AATM-plan-contract",)

    def test_default_plan_metadata_matches_the_contract(self) -> None:
        doc = build_default_plan("Deliver the release", task_count=4)
        tasks = parse_manifest(doc)

        assert all(t.status == "ready" for t in tasks)
        assert all(t.assignee.startswith("worker-") for t in tasks)

    def test_build_default_plan_result_runs_to_completion(self) -> None:
        async def scenario() -> MissionExecutionReport:
            engine = OrchestrationEngine(max_concurrency=2)
            return await run(engine, build_default_plan(DIRECTIVE, task_count=5))

        report = asyncio.run(scenario())
        assert report.status == "completed"
        assert len(report.tasks) == 5

    def test_contract_warning_when_frontend_and_backend_are_unlinked(self) -> None:
        tasks = [
            Task(id="be", title="Implement backend API endpoint", assignee="w1", status="ready"),
            Task(id="fe", title="Build frontend UI screen", assignee="w2", status="ready"),
        ]

        warnings = detect_contract_warnings(tasks)

        assert len(warnings) == 1
        assert "shared API contract" in warnings[0]

    def test_no_contract_warning_when_tasks_share_a_contract_dependency(self) -> None:
        tasks = [
            Task(id="contract", title="Define shared API contract", assignee="w1", status="ready"),
            Task(id="be", title="Implement backend API endpoint", assignee="w1", status="ready"),
            Task(
                id="fe",
                title="Build frontend UI screen",
                assignee="w2",
                status="ready",
                dependencies=("contract",),
            ),
        ]

        assert detect_contract_warnings(tasks) == []

    def test_no_contract_warning_without_both_sides(self) -> None:
        tasks = [Task(id="be", title="Implement backend API", assignee="w1", status="ready")]

        assert detect_contract_warnings(tasks) == []

    @pytest.mark.parametrize(
        ("directive", "records_assumption"),
        [
            ("Ship it", True),
            ("Do", True),
            ("maybe add caching", True),
            ("Can you add caching?", True),
            ("Deliver the coordinated multi agent release with verified slices", False),
        ],
    )
    def test_directive_assumptions_are_recorded_only_when_underspecified(
        self, directive: str, records_assumption: bool
    ) -> None:
        assumptions = extract_directive_assumptions(directive)

        assert bool(assumptions) is records_assumption
        if records_assumption:
            assert "Assumed default NEXUS local-first stack" in assumptions[0]

    async def test_assumptions_and_warnings_are_reported_on_the_mission(self) -> None:
        doc = manifest(
            task_doc("be", title="Implement backend API endpoint"),
            task_doc("fe", title="Build frontend UI screen"),
        )
        engine = OrchestrationEngine()
        report = await run(engine, doc, directive="Ship it")

        assert report.assumptions
        assert len(report.warnings) == 1
        assert report.to_dict()["assumptions"] == report.assumptions
