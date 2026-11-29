"""Tests for ``orchestrator.scheduler`` — the task-dispatch scheduling engine.

Maps one-to-one onto the orchestration task's acceptance criteria:

* **immediate dispatch** — every ready task whose dependencies are satisfied
  starts at once, in parallel, with no batch/wave waiting;
* **dependency gating** — a task never starts before all its referenced
  dependencies complete (chains, diamonds, free-slot cases, and the real
  register from ``docs/ORCHESTRATION.md``);
* **concurrency cap** — ``max_concurrency`` is never exceeded, and the run
  report attests the observed peak;
* **state recording** — every ``queued``/``running``/``done``/``failed``
  transition is logged through ``orchestrator.state``, exactly and in order;
* **bounded self-retries** — failed attempts retry automatically up to
  ``max_attempts`` and never loop forever.

Plus the contract reader (``load_register``) and input validation.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from orchestrator.manifest import ManifestError, Task, parse_manifest
from orchestrator.scheduler import Scheduler, ScheduleRunReport, load_register
from orchestrator.state import DONE, FAILED, QUEUED, RUNNING, VALID_STATES, StateLog

REPO_ROOT = Path(__file__).resolve().parents[2]

#: The two build-on relations documented in docs/ORCHESTRATION.md §5.1.
BACKEND_TASK = "AATM-e7410b2b-c9c7-428b-b8ee-dd062c39afc3"
REST_SURFACE_TASK = "AATM-0eecd025-ef28-4f8d-997c-54caec787381"
WEB_SHELL_TASK = "AATM-1dbc5f1d-f858-474b-b0cc-28ec3ebee603"
CHAT_SCREENS_TASK = "AATM-6e8b401c-9af6-4b04-bb86-04a4f0bbfa01"


def make_task(
    task_id: str,
    dependencies: tuple[str, ...] = (),
    *,
    status: str = "ready",
    assignee: str = "unassigned",
    title: str | None = None,
) -> Task:
    return Task(
        id=task_id,
        title=title or f"Task {task_id}",
        assignee=assignee,
        status=status,
        dependencies=dependencies,
    )


def state_sequence(report: ScheduleRunReport, task_id: str) -> list[str]:
    return [t.to_state for t in report.transitions if t.task_id == task_id]


class TestLoadRegister:
    def test_reads_the_full_register_snapshot_from_the_contract(self) -> None:
        tasks = load_register()
        assert {"ready", "done", "in_progress"} <= {t.status for t in tasks}
        parse_manifest({"tasks": [t.to_dict() for t in tasks]})  # schema round-trip
        by_id = {t.id: t for t in tasks}
        assert BACKEND_TASK in by_id[REST_SURFACE_TASK].dependencies
        assert WEB_SHELL_TASK in by_id[CHAT_SCREENS_TASK].dependencies
        assert [t for t in tasks if t.status == "ready"]  # non-empty ready register

    def test_the_contract_file_it_reads_is_the_shared_contract(self) -> None:
        assert (REPO_ROOT / "docs" / "ORCHESTRATION.md").is_file()
        for task in load_register():
            assert task.id.startswith("AATM-")  # the contract's AATM-<uuid> id form

    def test_missing_contract_raises_manifest_error(self, tmp_path: Path) -> None:
        with pytest.raises(ManifestError, match="cannot read contract"):
            load_register(tmp_path / "absent.md")

    def test_contract_without_a_register_snapshot_raises(self, tmp_path: Path) -> None:
        path = tmp_path / "contract.md"
        path.write_text('# Doc\n\n```json\n{"tasks": []}\n```\n', encoding="utf-8")
        with pytest.raises(ManifestError, match="full task-register snapshot"):
            load_register(path)

    def test_only_ready_examples_are_not_mistaken_for_the_register(self, tmp_path: Path) -> None:
        path = tmp_path / "contract.md"
        path.write_text(
            '# Doc\n\n```json\n{"tasks": [{"id": "AATM-1", "title": "t", '
            '"assignee": "unassigned", "status": "ready", "dependencies": []}]}\n```\n',
            encoding="utf-8",
        )
        with pytest.raises(ManifestError, match="found 0"):
            load_register(path)

    def test_two_register_snapshots_raise(self, tmp_path: Path) -> None:
        block = (
            '```json\n{"tasks": [{"id": "AATM-1", "title": "t", "assignee": "unassigned", '
            '"status": "done", "dependencies": []}]}\n```'
        )
        path = tmp_path / "contract.md"
        path.write_text(f"# Doc\n\n{block}\n\n{block}\n", encoding="utf-8")
        with pytest.raises(ManifestError, match="found 2"):
            load_register(path)

    def test_invalid_register_content_is_rejected_by_the_reference_validator(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "contract.md"
        path.write_text(
            '# Doc\n\n```json\n{"tasks": [{"id": "AATM-1", "title": "t", '
            '"assignee": "unassigned", "status": "queued", "dependencies": []}]}\n```\n',
            encoding="utf-8",
        )
        with pytest.raises(ManifestError, match="must be one of"):
            load_register(path)


class TestImmediateDispatch:
    async def test_all_startable_tasks_enter_the_runner_before_any_finishes(self) -> None:
        tasks = [make_task(f"T{i}") for i in range(4)]
        started = 0
        all_started = asyncio.Event()
        release = asyncio.Event()

        async def runner(task: Task, attempt: int) -> str:
            nonlocal started
            started += 1
            if started == 4:
                all_started.set()
            await release.wait()
            return task.id

        scheduler = Scheduler(runner=runner, max_concurrency=4)
        run = asyncio.create_task(scheduler.run(tasks))
        await asyncio.wait_for(all_started.wait(), timeout=5)
        assert started == 4  # all four are inside the runner, none finished
        release.set()
        report = await asyncio.wait_for(run, timeout=5)
        assert report.ok
        assert set(report.done_ids) == {"T0", "T1", "T2", "T3"}
        assert report.max_parallel_observed == 4

    async def test_a_dependent_starts_while_unrelated_tasks_still_run(self) -> None:
        """No batch barrier: B runs as soon as A is done, not after S0..S2."""
        tasks = [
            make_task("A"),
            make_task("B", ("A",)),
            make_task("S0"),
            make_task("S1"),
            make_task("S2"),
        ]
        finished: list[str] = []
        finished_when_b_entered: list[str] = []
        b_entered = asyncio.Event()
        release_slow = asyncio.Event()

        async def runner(task: Task, attempt: int) -> str:
            if task.id == "B":
                finished_when_b_entered.extend(finished)
                b_entered.set()
                return "b"
            if task.id.startswith("S"):
                await release_slow.wait()
            finished.append(task.id)
            return task.id

        scheduler = Scheduler(runner=runner, max_concurrency=4)
        run = asyncio.create_task(scheduler.run(tasks))
        await asyncio.wait_for(b_entered.wait(), timeout=5)
        assert finished_when_b_entered == ["A"]  # B started before S0..S2 finished
        release_slow.set()
        report = await asyncio.wait_for(run, timeout=5)
        assert report.ok


class TestDependencyGating:
    async def test_a_chain_runs_in_dependency_order(self) -> None:
        tasks = [make_task("A"), make_task("B", ("A",)), make_task("C", ("B",))]
        completed: set[str] = set()
        snapshots: dict[str, set[str]] = {}

        async def runner(task: Task, attempt: int) -> str:
            snapshots[task.id] = set(completed)
            await asyncio.sleep(0)
            completed.add(task.id)
            return task.id

        scheduler = Scheduler(runner=runner, max_concurrency=3)
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=5)
        assert report.ok
        assert snapshots["A"] == set()
        assert snapshots["B"] == {"A"}
        assert snapshots["C"] == {"A", "B"}

    async def test_a_diamond_waits_for_every_dependency(self) -> None:
        tasks = [
            make_task("A"),
            make_task("B", ("A",)),
            make_task("C", ("A",)),
            make_task("D", ("B", "C")),
        ]
        completed: set[str] = set()
        snapshots: dict[str, set[str]] = {}
        release_b = asyncio.Event()

        async def runner(task: Task, attempt: int) -> str:
            snapshots[task.id] = set(completed)
            if task.id == "B":
                await release_b.wait()
            await asyncio.sleep(0)
            completed.add(task.id)
            return task.id

        scheduler = Scheduler(runner=runner, max_concurrency=4)
        run = asyncio.create_task(scheduler.run(tasks))
        await asyncio.sleep(0.1)  # C finished, B still blocked
        assert "D" not in snapshots  # D must not have started without B
        release_b.set()
        report = await asyncio.wait_for(run, timeout=5)
        assert report.ok
        assert snapshots["D"] == {"A", "B", "C"}

    async def test_gating_holds_even_with_free_concurrency_slots(self) -> None:
        tasks = [make_task("A"), make_task("B", ("A",))]
        a_entered = asyncio.Event()
        release_a = asyncio.Event()
        entered: list[str] = []

        async def runner(task: Task, attempt: int) -> str:
            entered.append(task.id)
            if task.id == "A":
                a_entered.set()
                await release_a.wait()
            return task.id

        scheduler = Scheduler(runner=runner, max_concurrency=4)  # free slots available
        run = asyncio.create_task(scheduler.run(tasks))
        await asyncio.wait_for(a_entered.wait(), timeout=5)
        await asyncio.sleep(0.1)
        assert entered == ["A"]  # B never started before A completed
        release_a.set()
        report = await asyncio.wait_for(run, timeout=5)
        assert report.ok
        assert entered == ["A", "B"]


class TestConcurrencyCap:
    async def test_the_concurrent_execution_limit_is_never_exceeded(self) -> None:
        tasks = [make_task(f"T{i}") for i in range(6)]
        in_runner = 0
        peak = 0

        async def runner(task: Task, attempt: int) -> str:
            nonlocal in_runner, peak
            in_runner += 1
            peak = max(peak, in_runner)
            await asyncio.sleep(0.02)
            in_runner -= 1
            return task.id

        scheduler = Scheduler(runner=runner, max_concurrency=2)
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=10)
        assert report.ok
        assert len(report.done_ids) == 6
        assert peak <= 2  # the hard guarantee
        assert report.max_parallel_observed <= 2
        assert report.max_parallel_observed == 2  # and parallelism was really used

    async def test_a_cap_of_one_serializes_execution(self) -> None:
        tasks = [make_task(f"T{i}") for i in range(3)]
        in_runner = 0
        peak = 0

        async def runner(task: Task, attempt: int) -> str:
            nonlocal in_runner, peak
            in_runner += 1
            peak = max(peak, in_runner)
            await asyncio.sleep(0.01)
            in_runner -= 1
            return task.id

        scheduler = Scheduler(runner=runner, max_concurrency=1)
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=5)
        assert report.ok
        assert peak == 1
        assert report.max_parallel_observed == 1


class TestBoundedRetries:
    async def test_a_failed_attempt_is_retried_and_can_succeed(self) -> None:
        failures_left = 2
        attempts_seen: list[int] = []

        async def runner(task: Task, attempt: int) -> str:
            nonlocal failures_left
            attempts_seen.append(attempt)
            if failures_left > 0:
                failures_left -= 1
                raise RuntimeError("planned failure")
            return "recovered"

        scheduler = Scheduler(runner=runner, max_concurrency=1, max_attempts=3)
        report = await asyncio.wait_for(scheduler.run([make_task("T")]), timeout=5)
        run = report.run_of("T")
        assert run.state == DONE
        assert run.attempts == 3
        assert attempts_seen == [1, 2, 3]
        assert run.result == "recovered"
        assert state_sequence(report, "T") == [
            QUEUED,
            RUNNING,
            QUEUED,
            RUNNING,
            QUEUED,
            RUNNING,
            DONE,
        ]

    async def test_retries_are_bounded_never_an_unlimited_loop(self) -> None:
        calls = 0

        async def runner(task: Task, attempt: int) -> str:
            nonlocal calls
            calls += 1
            raise RuntimeError("always broken")

        scheduler = Scheduler(runner=runner, max_concurrency=1, max_attempts=3)
        report = await asyncio.wait_for(scheduler.run([make_task("T")]), timeout=5)
        run = report.run_of("T")
        assert run.state == FAILED
        assert run.attempts == 3
        assert calls == 3  # exactly max_attempts executions, then stop
        assert "retry budget" in (run.error or "")
        assert state_sequence(report, "T") == [
            QUEUED,
            RUNNING,
            QUEUED,
            RUNNING,
            QUEUED,
            RUNNING,
            FAILED,
        ]

    async def test_max_attempts_one_disables_retries(self) -> None:
        calls = 0

        async def runner(task: Task, attempt: int) -> str:
            nonlocal calls
            calls += 1
            raise RuntimeError("boom")

        scheduler = Scheduler(runner=runner, max_concurrency=1, max_attempts=1)
        report = await asyncio.wait_for(scheduler.run([make_task("T")]), timeout=5)
        assert report.run_of("T").state == FAILED
        assert calls == 1

    async def test_retries_are_tracked_per_task_not_globally(self) -> None:
        flaky_calls = 0

        async def runner(task: Task, attempt: int) -> str:
            nonlocal flaky_calls
            if task.id == "FLAKY":
                flaky_calls += 1
                if flaky_calls < 3:
                    raise RuntimeError("flaky")
            return "ok"

        scheduler = Scheduler(runner=runner, max_concurrency=2, max_attempts=3)
        tasks = [make_task("FLAKY"), make_task("SOLID")]
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=5)
        assert report.ok
        assert report.run_of("FLAKY").attempts == 3
        assert report.run_of("SOLID").attempts == 1


class TestFailurePropagation:
    async def test_dependents_of_a_failed_task_fail_without_being_started(self) -> None:
        async def runner(task: Task, attempt: int) -> str:
            if task.id == "A":
                raise RuntimeError("root failure")
            return "never"

        scheduler = Scheduler(runner=runner, max_concurrency=2, max_attempts=2)
        tasks = [
            make_task("A"),
            make_task("B", ("A",)),
            make_task("C", ("B",)),
        ]
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=5)
        assert report.run_of("A").state == FAILED
        assert report.run_of("A").attempts == 2  # bounded retries before failing
        for dependent in ("B", "C"):
            run = report.run_of(dependent)
            assert run.state == FAILED
            assert run.attempts == 0  # never started
            assert "failed" in (run.error or "")
            assert state_sequence(report, dependent) == [QUEUED, FAILED]
        assert report.failed_ids == ("A", "B", "C")

    async def test_a_register_task_with_failed_status_blocks_its_dependents(self) -> None:
        async def runner(task: Task, attempt: int) -> str:
            return "never"

        scheduler = Scheduler(runner=runner, max_concurrency=2)
        tasks = [
            make_task("A", status="failed"),
            make_task("B", ("A",)),
        ]
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=5)
        run = report.run_of("B")
        assert run.state == FAILED
        assert run.attempts == 0
        assert "A" in (run.error or "")
        assert not any(t.task_id == "A" for t in report.tasks)  # not scheduled


class TestWaitingOnUnfinishedDependencies:
    async def test_dependents_of_incomplete_tasks_stay_queued(self) -> None:
        async def runner(task: Task, attempt: int) -> str:
            return "never"

        scheduler = Scheduler(runner=runner, max_concurrency=2)
        tasks = [
            make_task("X", status="in_progress"),
            make_task("B", ("X",)),
            make_task("C", ("B",)),
        ]
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=5)
        assert report.waiting_ids == ("B", "C")
        assert report.run_of("B").state == QUEUED
        assert report.run_of("C").state == QUEUED
        assert report.run_of("B").attempts == 0
        assert state_sequence(report, "B") == [QUEUED]  # enqueued, never started

    async def test_blocked_dependencies_also_park_their_dependents(self) -> None:
        async def runner(task: Task, attempt: int) -> str:
            return "never"

        scheduler = Scheduler(runner=runner, max_concurrency=2)
        tasks = [
            make_task("X", status="blocked"),
            make_task("B", ("X",)),
        ]
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=5)
        assert report.waiting_ids == ("B",)
        assert report.run_of("B").attempts == 0


class TestStateRecording:
    async def test_every_transition_is_recorded_exactly_and_in_order(self) -> None:
        log = StateLog()
        scheduler = Scheduler(runner=self._instant_runner, max_concurrency=1, state_log=log)
        tasks = [make_task("A"), make_task("B", ("A",))]
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=5)

        assert report.transitions == log.transitions  # the report is the state log
        assert [(t.task_id, t.from_state, t.to_state, t.attempt) for t in report.transitions] == [
            ("A", None, QUEUED, 0),
            ("B", None, QUEUED, 0),
            ("A", QUEUED, RUNNING, 1),
            ("A", RUNNING, DONE, 1),
            ("B", QUEUED, RUNNING, 1),
            ("B", RUNNING, DONE, 1),
        ]

    async def test_only_the_four_runtime_states_are_used(self) -> None:
        async def runner(task: Task, attempt: int) -> str:
            if task.id == "FLAKY":
                raise RuntimeError("boom")
            return "ok"

        scheduler = Scheduler(runner=runner, max_concurrency=2, max_attempts=1)
        tasks = [
            make_task("OK"),
            make_task("FLAKY"),
            make_task("X", status="in_progress"),
            make_task("WAITER", ("X",)),
        ]
        report = await asyncio.wait_for(scheduler.run(tasks), timeout=5)
        for transition in report.transitions:
            assert transition.to_state in VALID_STATES
        for run in report.tasks:
            assert run.state in VALID_STATES
        assert set(report.done_ids) == {"OK"}
        assert set(report.failed_ids) == {"FLAKY"}
        assert set(report.waiting_ids) == {"WAITER"}

    @staticmethod
    async def _instant_runner(task: Task, attempt: int) -> str:
        return task.id


class TestExplicitTaskValidation:
    async def test_duplicate_task_ids_are_rejected(self) -> None:
        scheduler = Scheduler(runner=TestStateRecording._instant_runner)
        with pytest.raises(ManifestError, match="duplicate task id"):
            await scheduler.run([make_task("A"), make_task("A")])

    async def test_unknown_dependency_references_are_rejected(self) -> None:
        scheduler = Scheduler(runner=TestStateRecording._instant_runner)
        with pytest.raises(ManifestError, match="unknown task id"):
            await scheduler.run([make_task("A", ("ghost",))])

    async def test_dependency_cycles_are_rejected(self) -> None:
        scheduler = Scheduler(runner=TestStateRecording._instant_runner)
        with pytest.raises(ManifestError, match="cycle"):
            await scheduler.run([make_task("A", ("B",)), make_task("B", ("A",))])


class TestConstructionValidation:
    def test_max_concurrency_must_be_positive(self) -> None:
        with pytest.raises(ValueError, match="max_concurrency"):
            Scheduler(runner=TestStateRecording._instant_runner, max_concurrency=0)

    def test_max_attempts_must_be_positive(self) -> None:
        with pytest.raises(ValueError, match="max_attempts"):
            Scheduler(runner=TestStateRecording._instant_runner, max_attempts=0)


class TestRealContractRun:
    async def test_runs_the_contract_register_with_the_documented_ordering(self) -> None:
        register = load_register()
        ready = [t for t in register if t.status == "ready"]
        by_id = {t.id: t for t in register}
        completed: set[str] = set()
        snapshot_at_entry: dict[str, set[str]] = {}
        invoked: list[str] = []

        async def runner(task: Task, attempt: int) -> str:
            invoked.append(task.id)
            snapshot_at_entry[task.id] = set(completed)
            await asyncio.sleep(0)
            completed.add(task.id)
            return task.id

        scheduler = Scheduler(runner=runner, max_concurrency=4)
        report = await asyncio.wait_for(scheduler.run(), timeout=10)

        # Exactly the register's ready tasks were scheduled; all completed.
        assert {r.task_id for r in report.tasks} == {t.id for t in ready}
        assert set(invoked) == {t.id for t in ready}
        assert report.ok
        assert report.contract_path == "docs/ORCHESTRATION.md"
        assert report.max_parallel_observed <= 4

        # No non-ready task (done / in_progress / blocked / failed) was touched.
        for task in register:
            if task.status != "ready":
                assert task.id not in snapshot_at_entry

        # A task never started before every non-done dependency completed.
        for task in ready:
            for dep in task.dependencies:
                if by_id[dep].status == "done":
                    continue  # already complete in the register itself
                assert dep in snapshot_at_entry[task.id], (
                    f"{task.id} started before its dependency {dep} completed"
                )

        # The two build-on relations documented in the contract really gated.
        assert BACKEND_TASK in snapshot_at_entry[REST_SURFACE_TASK]
        assert WEB_SHELL_TASK in snapshot_at_entry[CHAT_SCREENS_TASK]
