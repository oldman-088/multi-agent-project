"""Tests for the task-register scheduler (``orchestrator/scheduler.py``).

Everything the task requires is asserted end to end against real runs:

* the register is read from exactly ``docs/ORCHESTRATION.md`` and validated by
  the reference reader ``orchestrator/manifest.py``;
* every task whose dependencies are complete starts immediately, in parallel;
* no task starts before all of its dependencies have completed;
* the configured maximum concurrency is respected and never exceeded;
* every state transition lands in the state store
  (``orchestrator/state.py``): queued -> running -> done/failed;
* failed tasks are retried automatically, a bounded number of times.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from orchestrator import manifest, scheduler, state

REPO_ROOT = Path(__file__).resolve().parents[2]
CONTRACT_PATH = REPO_ROOT / "docs" / "ORCHESTRATION.md"


def task(
    task_id: str,
    *,
    status: str = "ready",
    dependencies: tuple[str, ...] = (),
    assignee: str = "worker-1",
) -> manifest.Task:
    return manifest.Task(
        id=task_id,
        title=f"Task {task_id}",
        assignee=assignee,
        status=status,
        dependencies=dependencies,
    )


class Tracker:
    """Executor double: records overlap and can fail chosen attempts."""

    def __init__(
        self,
        *,
        duration: float = 0.01,
        fail: dict[str, set[int]] | None = None,
        fail_always: set[str] | None = None,
    ) -> None:
        self.duration = duration
        self.fail = fail or {}
        self.fail_always = fail_always or set()
        self.active = 0
        self.peak = 0
        self.calls: list[tuple[str, int]] = []
        self.started: list[str] = []
        self.finished: list[str] = []

    async def __call__(self, task_obj: manifest.Task, attempt: int) -> None:
        self.calls.append((task_obj.id, attempt))
        self.started.append(task_obj.id)
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(self.duration)
        finally:
            self.active -= 1
        if task_obj.id in self.fail_always or attempt in self.fail.get(task_obj.id, set()):
            raise RuntimeError(f"executor failed {task_obj.id} attempt {attempt}")
        self.finished.append(task_obj.id)


# ---------------------------------------------------------------------------
# 1. Reading the register from the shared contract
# ---------------------------------------------------------------------------


class TestReadRegister:
    def test_reads_the_register_from_the_shared_contract_only(self) -> None:
        tasks = scheduler.read_register()
        assert scheduler.CONTRACT_PATH == "docs/ORCHESTRATION.md"
        assert len(tasks) == 18
        assert {t.status for t in tasks} == {"ready", "in_progress", "done"}

    def test_the_scheduler_default_path_is_the_contract_in_this_repo(self) -> None:
        assert scheduler.CONTRACT_PATH == manifest.CONTRACT_PATH
        assert (REPO_ROOT / scheduler.CONTRACT_PATH).is_file()

    def test_register_matches_the_contracts_documented_ready_set(self) -> None:
        text = CONTRACT_PATH.read_text(encoding="utf-8")
        section = text.split("### 5.2", 1)[1].split("## 6.", 1)[0]
        block = section.split("```json", 1)[1].split("```", 1)[0]
        documented = manifest.parse_manifest(json.loads(block))
        assert {t.id: t.dependencies for t in scheduler.load_ready_tasks()} == {
            t.id: t.dependencies for t in documented
        }

    def test_the_scheduler_source_references_the_contract_path_only(self) -> None:
        source = (REPO_ROOT / "orchestrator" / "scheduler.py").read_text(encoding="utf-8")
        assert "docs/ORCHESTRATION.md" in source
        # It must reach the contract through the reference reader, not a second copy.
        assert "from orchestrator.manifest import" in source
        assert "parse_manifest" in source

    def test_ready_tasks_only_returns_the_ready_entries(self) -> None:
        ready = scheduler.load_ready_tasks()
        assert len(ready) == 16
        assert all(t.status == "ready" for t in ready)

    def test_a_ready_only_contract_is_accepted(self, tmp_path: Path) -> None:
        document = {
            "tasks": [
                {
                    "id": "AATM-a",
                    "title": "A",
                    "assignee": "worker-1",
                    "status": "ready",
                    "dependencies": [],
                }
            ]
        }
        path = tmp_path / "contract.md"
        path.write_text(f"```json\n{json.dumps(document)}\n```\n", encoding="utf-8")
        assert [t.id for t in scheduler.read_register(path)] == ["AATM-a"]

    def test_prefers_the_full_register_snapshot_over_the_ready_example(self) -> None:
        # The contract's first manifest block is the full snapshot (§5.1).
        tasks = scheduler.read_register()
        assert any(t.status == "done" for t in tasks)
        assert any(t.status == "in_progress" for t in tasks)

    def test_ignores_non_manifest_json_examples(self, tmp_path: Path) -> None:
        path = tmp_path / "contract.md"
        path.write_text(
            '```json\n{"id": "AATM-x", "title": "t", "assignee": "worker-1", '
            '"status": "ready", "dependencies": []}\n```\n'
            '```json\n{"tasks": [{"id": "AATM-a", "title": "A", "assignee": '
            '"worker-1", "status": "ready", "dependencies": []}]}\n```\n',
            encoding="utf-8",
        )
        assert [t.id for t in scheduler.read_register(path)] == ["AATM-a"]

    def test_missing_contract_is_an_error(self, tmp_path: Path) -> None:
        with pytest.raises(scheduler.SchedulerError, match="cannot read the task register"):
            scheduler.read_register(tmp_path / "absent.md")

    def test_contract_without_a_register_is_an_error(self, tmp_path: Path) -> None:
        path = tmp_path / "contract.md"
        path.write_text("# nothing here\n", encoding="utf-8")
        with pytest.raises(scheduler.SchedulerError, match="no valid task register"):
            scheduler.read_register(path)

    def test_invalid_contract_data_is_rejected_by_the_reference_validator(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "contract.md"
        bad = {
            "tasks": [
                {"id": "", "title": "t", "assignee": "w", "status": "ready", "dependencies": []}
            ]
        }
        path.write_text(f"```json\n{json.dumps(bad)}\n```\n", encoding="utf-8")
        with pytest.raises(scheduler.SchedulerError, match="no valid task register"):
            scheduler.read_register(path)


# ---------------------------------------------------------------------------
# 2. Immediate parallel dispatch
# ---------------------------------------------------------------------------


class TestImmediateParallelDispatch:
    async def test_every_independent_ready_task_starts_without_waiting(self) -> None:
        tasks = [task(f"AATM-{index}") for index in range(6)]
        tracker = Tracker(duration=0.02)
        run = scheduler.Scheduler(executor=tracker, max_concurrency=6)
        report = await run.run(tasks)

        assert sorted(tracker.started) == sorted(t.id for t in tasks)
        assert report.counts == {"queued": 0, "running": 0, "done": 6, "failed": 0}
        # All six overlapped: nothing waited for anything else.
        assert report.max_parallel_observed == 6

    async def test_full_project_register_is_scheduled_end_to_end(self) -> None:
        tracker = Tracker(duration=0.005)
        run = scheduler.Scheduler(executor=tracker, max_concurrency=4)
        report = await run.run()

        assert report.counts["failed"] == 0
        assert len(report.done_ids) == 17  # 16 ready + 1 already done
        assert report.waiting_on_dependencies == []
        # The one in_progress task is queued, never dispatched.
        in_progress = next(t for t in scheduler.read_register() if t.status == "in_progress")
        assert report.outcomes[in_progress.id].state is state.TaskState.QUEUED
        assert in_progress.id not in tracker.calls and all(
            task_id != in_progress.id for task_id, _ in tracker.calls
        )

    async def test_ready_tasks_dependent_on_an_already_done_task_start_immediately(self) -> None:
        tasks = [
            task("AATM-done", status="done"),
            task("AATM-next", dependencies=("AATM-done",)),
        ]
        tracker = Tracker(duration=0.0)
        report = await scheduler.run_scheduler(tasks, executor=tracker)
        assert tracker.started == ["AATM-next"]
        assert report.outcomes["AATM-next"].state is state.TaskState.DONE

    async def test_a_freed_slot_is_refilled_immediately(self) -> None:
        tasks = [task("AATM-slow"), task("AATM-fast")]
        order: list[str] = []

        async def executor(task_obj: manifest.Task, attempt: int) -> None:
            order.append(task_obj.id)
            await asyncio.sleep(0.05 if task_obj.id == "AATM-slow" else 0.001)

        report = await scheduler.run_scheduler(tasks, executor=executor, max_concurrency=1)
        assert order == ["AATM-slow", "AATM-fast"]
        assert report.max_parallel_observed == 1


# ---------------------------------------------------------------------------
# 3. Dependency gating
# ---------------------------------------------------------------------------


class TestDependencyGating:
    async def test_no_task_starts_before_all_its_dependencies_complete(self) -> None:
        tasks = [
            task("AATM-a"),
            task("AATM-b"),
            task("AATM-c", dependencies=("AATM-a", "AATM-b")),
        ]
        tracker = Tracker(duration=0.01)
        run = scheduler.Scheduler(executor=tracker, max_concurrency=3)
        await run.run(tasks)
        assert tracker.started.index("AATM-c") == 2

    async def test_a_chain_runs_strictly_in_order(self) -> None:
        tasks = [
            task("AATM-1"),
            task("AATM-2", dependencies=("AATM-1",)),
            task("AATM-3", dependencies=("AATM-2",)),
        ]
        tracker = Tracker(duration=0.005)
        report = await scheduler.run_scheduler(tasks, executor=tracker, max_concurrency=8)
        assert tracker.started == ["AATM-1", "AATM-2", "AATM-3"]
        assert report.max_parallel_observed == 1

    async def test_diamond_graph_respects_the_join(self) -> None:
        tasks = [
            task("AATM-a"),
            task("AATM-b", dependencies=("AATM-a",)),
            task("AATM-c", dependencies=("AATM-a",)),
            task("AATM-d", dependencies=("AATM-b", "AATM-c")),
        ]
        tracker = Tracker(duration=0.01)
        report = await scheduler.run_scheduler(tasks, executor=tracker, max_concurrency=4)
        assert tracker.started[:1] == ["AATM-a"]
        assert sorted(tracker.started[1:3]) == ["AATM-b", "AATM-c"]
        assert tracker.started[3] == "AATM-d"
        assert report.max_parallel_observed == 2

    async def test_a_task_waiting_on_a_never_dispatched_dependency_is_not_started(self) -> None:
        tasks = [
            task("AATM-later", status="in_progress"),
            task("AATM-waits", dependencies=("AATM-later",)),
        ]
        tracker = Tracker()
        report = await scheduler.run_scheduler(tasks, executor=tracker)
        assert tracker.started == []
        assert report.waiting_on_dependencies == ["AATM-waits"]
        assert report.outcomes["AATM-waits"].state is state.TaskState.QUEUED

    async def test_blocked_tasks_are_not_dispatched(self) -> None:
        tasks = [task("AATM-blocked", status="blocked"), task("AATM-ready")]
        tracker = Tracker()
        report = await scheduler.run_scheduler(tasks, executor=tracker)
        assert tracker.started == ["AATM-ready"]
        assert report.outcomes["AATM-blocked"].state is state.TaskState.QUEUED

    async def test_dependents_of_a_terminally_failed_task_are_never_started(self) -> None:
        tasks = [
            task("AATM-bad"),
            task("AATM-child", dependencies=("AATM-bad",)),
        ]
        tracker = Tracker(fail_always={"AATM-bad"})
        report = await scheduler.run_scheduler(tasks, executor=tracker, max_retries=0)

        assert [task_id for task_id, _ in tracker.calls] == ["AATM-bad"]
        assert not report.outcomes["AATM-child"].attempts
        assert report.outcomes["AATM-child"].state is state.TaskState.FAILED
        assert "AATM-bad" in (report.outcomes["AATM-child"].error or "")

    async def test_a_failed_dependency_does_not_dispatch_the_ready_sibling_dependent(self) -> None:
        tasks = [
            task("AATM-good"),
            task("AATM-bad"),
            task("AATM-join", dependencies=("AATM-good", "AATM-bad")),
        ]
        tracker = Tracker(fail_always={"AATM-bad"})
        report = await scheduler.run_scheduler(tasks, executor=tracker, max_retries=0)
        assert report.outcomes["AATM-good"].state is state.TaskState.DONE
        assert report.outcomes["AATM-join"].state is state.TaskState.FAILED
        assert "AATM-join" not in tracker.started


# ---------------------------------------------------------------------------
# 4. Bounded concurrency
# ---------------------------------------------------------------------------


class TestMaxConcurrency:
    @pytest.mark.parametrize("limit", [1, 2, 3, 5])
    async def test_never_exceeds_the_configured_limit(self, limit: int) -> None:
        tasks = [task(f"AATM-{index}") for index in range(9)]
        tracker = Tracker(duration=0.01)
        report = await scheduler.run_scheduler(tasks, executor=tracker, max_concurrency=limit)
        assert tracker.peak == limit
        assert report.max_parallel_observed == limit
        assert report.counts["done"] == 9

    async def test_the_default_limit_is_four(self) -> None:
        tasks = [task(f"AATM-{index}") for index in range(8)]
        tracker = Tracker(duration=0.01)
        report = await scheduler.run_scheduler(tasks, executor=tracker)
        assert report.max_concurrency == 4
        assert tracker.peak == 4

    async def test_a_limit_larger_than_the_work_is_not_overshot(self) -> None:
        tasks = [task("AATM-1"), task("AATM-2")]
        tracker = Tracker(duration=0.01)
        report = await scheduler.run_scheduler(tasks, executor=tracker, max_concurrency=32)
        assert report.max_parallel_observed == 2

    @pytest.mark.parametrize("limit", [0, -3])
    def test_rejects_a_non_positive_limit(self, limit: int) -> None:
        with pytest.raises(scheduler.SchedulerError, match="must be at least 1"):
            scheduler.Scheduler(max_concurrency=limit)

    @pytest.mark.parametrize("limit", ["4", 2.5, True, None])
    def test_rejects_a_non_integer_limit(self, limit: Any) -> None:
        with pytest.raises(scheduler.SchedulerError, match="must be an integer"):
            scheduler.Scheduler(max_concurrency=limit)


# ---------------------------------------------------------------------------
# 5. State recording
# ---------------------------------------------------------------------------


class TestStateRecording:
    async def test_every_transition_of_every_ready_task_is_recorded(self) -> None:
        tasks = [task("AATM-a"), task("AATM-b", dependencies=("AATM-a",))]
        run = scheduler.Scheduler(executor=Tracker(), max_concurrency=2)
        await run.run(tasks)

        store = run.store
        assert store.task_ids() == ["AATM-a", "AATM-b"]
        for task_id in ("AATM-a", "AATM-b"):
            assert [
                (t.from_state.value if t.from_state else None, t.to_state.value)
                for t in store.history(task_id)
            ] == [(None, "queued"), ("queued", "running"), ("running", "done")]

    async def test_a_failed_task_records_queued_running_failed(self) -> None:
        run = scheduler.Scheduler(executor=Tracker(fail_always={"AATM-1"}), max_retries=0)
        await run.run([task("AATM-1")])
        assert [t.to_state.value for t in run.store.history("AATM-1")] == [
            "queued",
            "running",
            "failed",
        ]
        assert run.store.counts() == {"queued": 0, "running": 0, "done": 0, "failed": 1}

    async def test_a_retried_task_records_the_return_to_queued(self) -> None:
        run = scheduler.Scheduler(
            executor=Tracker(fail={"AATM-1": {1}}), max_retries=1, retry_delay=0.01
        )
        report = await run.run([task("AATM-1")])
        assert [t.to_state.value for t in run.store.history("AATM-1")] == [
            "queued",
            "running",
            "failed",
            "queued",
            "running",
            "done",
        ]
        assert report.outcomes["AATM-1"].state is state.TaskState.DONE
        assert report.outcomes["AATM-1"].attempts == 2

    async def test_register_statuses_are_mirrored_into_the_store(self) -> None:
        run = scheduler.Scheduler(executor=Tracker())
        await run.run(
            [
                task("AATM-ready"),
                task("AATM-done", status="done"),
                task("AATM-failed", status="failed"),
            ]
        )
        assert run.store.state_of("AATM-done") is state.TaskState.DONE
        assert run.store.state_of("AATM-failed") is state.TaskState.FAILED
        # A failed register entry is not retried: the engine does not resurrect it.
        assert [t.to_state.value for t in run.store.history("AATM-failed")] == ["failed"]

    async def test_a_shared_store_passed_in_is_the_one_recorded(self) -> None:
        shared = state.StateStore()
        run = scheduler.Scheduler(executor=Tracker(), store=shared)
        await run.run([task("AATM-1")])
        assert shared.state_of("AATM-1") is state.TaskState.DONE
        assert shared is run.store

    async def test_the_store_can_be_dumped_to_disk(self, tmp_path: Path) -> None:
        run = scheduler.Scheduler(executor=Tracker())
        await run.run([task("AATM-1")])
        written = json.loads(run.store.dump(tmp_path / "state.json").read_text("utf-8"))
        assert written["tasks"]["AATM-1"]["state"] == "done"
        assert written["counts"]["done"] == 1


# ---------------------------------------------------------------------------
# 6. Bounded automatic retries
# ---------------------------------------------------------------------------


class TestRetries:
    async def test_a_failed_task_is_retried_automatically_and_can_succeed(self) -> None:
        tracker = Tracker(fail={"AATM-1": {1}})
        report = await scheduler.run_scheduler(
            [task("AATM-1")], executor=tracker, max_retries=2, retry_delay=0.01
        )
        assert [attempt for _, attempt in tracker.calls] == [1, 2]
        assert report.outcomes["AATM-1"].state is state.TaskState.DONE

    async def test_retries_stop_at_the_bound(self) -> None:
        for max_retries in (0, 1, 3):
            tracker = Tracker(fail_always={"AATM-1"})
            report = await scheduler.run_scheduler(
                [task("AATM-1")],
                executor=tracker,
                max_retries=max_retries,
                retry_delay=0.001,
            )
            assert len(tracker.calls) == max_retries + 1
            assert report.outcomes["AATM-1"].attempts == max_retries + 1
            assert report.outcomes["AATM-1"].state is state.TaskState.FAILED
            assert "RuntimeError" in (report.outcomes["AATM-1"].error or "")

    async def test_retries_are_per_task_and_do_not_consume_other_tasks_budget(self) -> None:
        tasks = [task("AATM-bad"), task("AATM-good")]
        tracker = Tracker(fail_always={"AATM-bad"})
        report = await scheduler.run_scheduler(
            tasks, executor=tracker, max_retries=2, retry_delay=0.001
        )
        assert [task_id for task_id, _ in tracker.calls].count("AATM-bad") == 3
        assert [task_id for task_id, _ in tracker.calls].count("AATM-good") == 1
        assert report.outcomes["AATM-good"].state is state.TaskState.DONE

    async def test_a_retried_task_unblocks_its_dependent(self) -> None:
        tasks = [task("AATM-a"), task("AATM-b", dependencies=("AATM-a",))]
        tracker = Tracker(fail={"AATM-a": {1}})
        report = await scheduler.run_scheduler(
            tasks, executor=tracker, max_retries=1, retry_delay=0.001
        )
        assert report.outcomes["AATM-a"].state is state.TaskState.DONE
        assert report.outcomes["AATM-b"].state is state.TaskState.DONE

    def test_rejects_a_negative_retry_budget(self) -> None:
        with pytest.raises(scheduler.SchedulerError, match="must not be negative"):
            scheduler.Scheduler(max_retries=-1)

    def test_max_attempts_is_retries_plus_the_first_attempt(self) -> None:
        assert scheduler.Scheduler(max_retries=0).max_attempts == 1
        assert scheduler.Scheduler(max_retries=2).max_attempts == 3


# ---------------------------------------------------------------------------
# 7. Cancellation and reporting
# ---------------------------------------------------------------------------


class TestCancellationAndReport:
    async def test_report_is_json_serializable_and_names_the_contract(self) -> None:
        report = await scheduler.run_scheduler([task("AATM-1")], executor=Tracker())
        payload = report.to_dict()
        json.dumps(payload)
        assert payload["contract_path"] == "docs/ORCHESTRATION.md"
        assert payload["tasks"]["AATM-1"]["state"] == "done"

    async def test_an_empty_register_is_rejected(self) -> None:
        with pytest.raises(scheduler.SchedulerError, match="register is empty"):
            await scheduler.run_scheduler([], executor=Tracker())

    async def test_the_default_executor_completes_tasks(self) -> None:
        report = await scheduler.run_scheduler([task("AATM-1")], max_concurrency=1)
        assert report.outcomes["AATM-1"].state is state.TaskState.DONE

    async def test_unexpected_executor_exceptions_are_captured_not_raised(self) -> None:
        async def executor(task_obj: manifest.Task, attempt: int) -> None:
            raise ValueError(f"bad input for {task_obj.id} on {attempt}")

        report = await scheduler.run_scheduler([task("AATM-1")], executor=executor, max_retries=0)
        assert report.outcomes["AATM-1"].state is state.TaskState.FAILED
        assert "bad input for AATM-1" in (report.outcomes["AATM-1"].error or "")
