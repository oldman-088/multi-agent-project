"""Tests for ``backend.app.orchestrator.scheduler.schedule_tasks``.

Coverage:
* the four conflict-free guarantees — unique assignment, one task per worker
  per wave, dependencies in strictly earlier waves, pinned assignees honored —
  asserted via ``Schedule.violations()`` (always empty) and directly;
* determinism (same input → identical schedule, worker-pool order ignored);
* dispatch rules: only ``ready`` tasks, pinned deferral on a busy worker,
  unknown pin raises, least-loaded worker choice, empty pool with work raises;
* upstream handling: done dependencies do not block, in_progress dependencies
  act as a one-wave barrier, blocked/failed chains park dependents
  transitively with explicit reasons;
* the checker itself: hand-broken schedules are detected by ``violations()``.
"""

from __future__ import annotations

import pytest

from backend.app.orchestrator.dag import build_dag
from backend.app.orchestrator.scheduler import (
    Schedule,
    ScheduledWave,
    SchedulerError,
    TaskAssignment,
    schedule_tasks,
)
from orchestrator.manifest import Task


def make_task(
    task_id: str,
    dependencies: tuple[str, ...] = (),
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


def ids_by_wave(schedule: Schedule) -> list[list[str]]:
    return [[assignment.task_id for assignment in wave.assignments] for wave in schedule.waves]


class TestConflictFreeSchedules:
    def test_linear_chain_on_two_workers_stays_sequential(self) -> None:
        schedule = schedule_tasks(
            [
                make_task("A", assignee="worker-1"),
                make_task("B", ("A",), assignee="worker-2"),
                make_task("C", ("B",), assignee="worker-1"),
            ],
            workers=["worker-1", "worker-2"],
        )
        assert ids_by_wave(schedule) == [["A"], ["B"], ["C"]]
        assert schedule.violations() == ()

    def test_diamond_runs_independent_branches_on_different_workers(self) -> None:
        schedule = schedule_tasks(
            [
                make_task("A"),
                make_task("B", ("A",)),
                make_task("C", ("A",)),
                make_task("D", ("B", "C")),
            ],
            workers=["worker-1", "worker-2"],
        )
        assert ids_by_wave(schedule) == [["A"], ["B", "C"], ["D"]]
        wave1_workers = {a.worker_id for a in schedule.waves[1].assignments}
        assert len(wave1_workers) == 2, "B and C must not share a worker in wave 1"
        assert schedule.violations() == ()

    def test_single_worker_never_double_books(self) -> None:
        schedule = schedule_tasks(
            [make_task(f"T{index}") for index in range(4)],
            workers=["solo"],
        )
        assert ids_by_wave(schedule) == [["T0"], ["T1"], ["T2"], ["T3"]]
        assert all(len(wave.worker_ids()) == 1 for wave in schedule.waves)
        assert schedule.violations() == ()

    def test_more_tasks_than_workers_spread_over_waves(self) -> None:
        schedule = schedule_tasks(
            [make_task("A"), make_task("B"), make_task("C")],
            workers=["worker-2", "worker-1"],
        )
        assert ids_by_wave(schedule) == [["A", "B"], ["C"]]
        assert schedule.waves[0].assignments[0].worker_id == "worker-1"
        # Least-loaded tie in wave 1 breaks lexicographically.
        assert schedule.waves[1].assignments[0].worker_id == "worker-1"
        assert schedule.violations() == ()

    def test_worker_pool_order_does_not_change_the_schedule(self) -> None:
        tasks = [make_task("A"), make_task("B", ("A",)), make_task("C", ("A",))]
        first = schedule_tasks(tasks, workers=["worker-2", "worker-1"]).to_dict()
        second = schedule_tasks(tasks, workers=["worker-1", "worker-2"]).to_dict()
        assert first == second

    def test_same_input_yields_identical_schedules(self) -> None:
        tasks = [
            make_task("A"),
            make_task("B", ("A",), assignee="worker-2"),
            make_task("C", ("A",)),
            make_task("D", ("B", "C")),
        ]
        first = schedule_tasks(tasks, workers=["worker-1", "worker-2"]).to_dict()
        second = schedule_tasks(tasks, workers=["worker-1", "worker-2"]).to_dict()
        assert first == second


class TestPinnedAssignees:
    def test_pinned_task_runs_on_its_assignee(self) -> None:
        schedule = schedule_tasks(
            [make_task("A", assignee="worker-3")],
            workers=["worker-1", "worker-3"],
        )
        assert schedule.worker_of("A") == "worker-3"
        assert schedule.violations() == ()

    def test_pinned_task_defers_when_its_worker_is_busy(self) -> None:
        schedule = schedule_tasks(
            [
                make_task("A", assignee="worker-1"),
                make_task("B", assignee="worker-1"),
                make_task("C", assignee="worker-2"),
            ],
            workers=["worker-1", "worker-2"],
        )
        # Wave 0: A takes the pinned worker-1, C takes worker-2, B defers.
        assert ids_by_wave(schedule) == [["A", "C"], ["B"]]
        assert schedule.worker_of("A") == "worker-1"
        assert schedule.worker_of("B") == "worker-1"
        assert schedule.violations() == ()

    def test_pin_to_unknown_worker_raises(self) -> None:
        with pytest.raises(SchedulerError, match="not in the worker pool"):
            schedule_tasks(
                [make_task("A", assignee="worker-9")],
                workers=["worker-1"],
            )

    def test_unpinned_tasks_derive_the_pool_from_assignees(self) -> None:
        schedule = schedule_tasks(
            [
                make_task("A", assignee="worker-2"),
                make_task("B", ("A",), assignee="worker-1"),
            ]
        )
        assert schedule.worker_of("A") == "worker-2"
        assert schedule.worker_of("B") == "worker-1"
        assert schedule.violations() == ()


class TestDispatchRules:
    def test_done_dependencies_do_not_block(self) -> None:
        schedule = schedule_tasks(
            [
                make_task("A", status="done"),
                make_task("B", ("A",), status="done"),
                make_task("C", ("A", "B")),
            ],
            workers=["worker-1"],
        )
        assert ids_by_wave(schedule) == [["C"]]
        skipped_ids = {skipped.task_id for skipped in schedule.skipped}
        assert skipped_ids == {"A", "B"}

    def test_in_progress_dependency_is_a_one_wave_barrier(self) -> None:
        schedule = schedule_tasks(
            [
                make_task("A", status="in_progress"),
                make_task("B", ("A",)),
                make_task("C"),
            ],
            workers=["worker-1", "worker-2"],
        )
        # C can start immediately; B waits one wave behind its running upstream.
        assert ids_by_wave(schedule) == [["C"], ["B"]]
        assert schedule.violations() == ()

    def test_in_progress_only_work_still_schedules(self) -> None:
        schedule = schedule_tasks(
            [
                make_task("A", status="in_progress"),
                make_task("B", ("A",)),
            ],
            workers=["worker-1"],
        )
        assert ids_by_wave(schedule) == [["B"]]
        assert schedule.violations() == ()

    def test_blocked_and_failed_dependents_are_skipped_transitively(self) -> None:
        schedule = schedule_tasks(
            [
                make_task("A", status="failed"),
                make_task("B", ("A",)),
                make_task("C", ("B",)),
                make_task("D", status="blocked"),
                make_task("E"),
            ],
            workers=["worker-1", "worker-2"],
        )
        assert ids_by_wave(schedule) == [["E"]]
        reasons = {skipped.task_id: skipped.reason for skipped in schedule.skipped}
        assert set(reasons) == {"A", "B", "C", "D"}
        assert "status is 'failed'" in reasons["A"]
        assert "status is 'blocked'" in reasons["D"]
        assert "can never complete" in reasons["B"]
        assert "can never complete" in reasons["C"]

    def test_non_ready_tasks_are_never_dispatched(self) -> None:
        tasks = [
            make_task("A", status="in_progress"),
            make_task("B", status="done"),
        ]
        schedule = schedule_tasks(tasks, workers=["worker-1"])
        assert schedule.assignments() == ()
        assert {skipped.task_id for skipped in schedule.skipped} == {"A", "B"}
        assert schedule.violations() == ()


class TestPoolValidation:
    def test_empty_pool_with_dispatchable_tasks_raises(self) -> None:
        with pytest.raises(SchedulerError, match="no workers available"):
            schedule_tasks([make_task("A")], workers=[])

    def test_empty_pool_without_dispatchable_tasks_is_fine(self) -> None:
        schedule = schedule_tasks([make_task("A", status="done")], workers=[])
        assert schedule.waves == ()
        assert schedule.violations() == ()

    def test_empty_manifest_yields_an_empty_schedule(self) -> None:
        schedule = schedule_tasks({"tasks": []}, workers=["worker-1"])
        assert schedule.waves == ()
        assert schedule.skipped == ()
        assert schedule.violations() == ()

    def test_blank_worker_id_raises(self) -> None:
        with pytest.raises(SchedulerError, match="non-empty strings"):
            schedule_tasks([make_task("A")], workers=[" "])


class TestReuseAndIntegrity:
    def test_accepts_a_prebuilt_dag(self) -> None:
        dag = build_dag([make_task("A"), make_task("B", ("A",))])
        schedule = schedule_tasks(dag, workers=["worker-1"])
        assert ids_by_wave(schedule) == [["A"], ["B"]]
        assert schedule.dag is dag

    def test_to_dict_is_json_shaped_and_reports_conflict_free(self) -> None:
        schedule = schedule_tasks(
            [make_task("A"), make_task("B", ("A",))],
            workers=["worker-1", "worker-2"],
        )
        payload = schedule.to_dict()
        assert payload["conflict_free"] is True
        assert [wave["index"] for wave in payload["waves"]] == [0, 1]
        assert payload["skipped"] == []


class TestViolationsChecker:
    def _valid_schedule(self) -> Schedule:
        return schedule_tasks(
            [
                make_task("A", assignee="worker-1"),
                make_task("B", ("A",), assignee="worker-2"),
            ],
            workers=["worker-1", "worker-2"],
        )

    def test_checker_accepts_the_valid_schedule(self) -> None:
        assert self._valid_schedule().violations() == ()

    def test_checker_detects_a_double_booked_worker(self) -> None:
        schedule = self._valid_schedule()
        broken = Schedule(
            dag=schedule.dag,
            waves=(
                ScheduledWave(
                    index=0,
                    assignments=(
                        schedule.waves[0].assignments[0],
                        TaskAssignment("B", "worker-1", 0),
                    ),
                ),
            ),
            skipped=(),
        )
        violations = broken.violations()
        assert any("double-booked" in violation for violation in violations)
        assert any("strictly earlier wave" in violation for violation in violations)

    def test_checker_detects_a_violated_pin(self) -> None:
        schedule = self._valid_schedule()
        broken = Schedule(
            dag=schedule.dag,
            waves=(
                schedule.waves[0],
                ScheduledWave(index=1, assignments=(TaskAssignment("B", "worker-1", 1),)),
            ),
            skipped=(),
        )
        assert any("pinned to" in violation for violation in broken.violations())

    def test_checker_detects_an_unexplained_gap(self) -> None:
        schedule = self._valid_schedule()
        broken = Schedule(dag=schedule.dag, waves=(schedule.waves[0],), skipped=())
        violations = broken.violations()
        assert any("neither assigned nor skipped" in violation for violation in violations)

    def test_checker_detects_a_dispatched_non_ready_task(self) -> None:
        tasks = [
            make_task("A", status="done"),
            make_task("B", ("A",), status="done"),
        ]
        schedule = schedule_tasks(tasks, workers=["worker-1"])
        broken = Schedule(
            dag=schedule.dag,
            waves=(ScheduledWave(index=0, assignments=(TaskAssignment("B", "worker-1", 0),)),),
            skipped=(schedule.skipped[0],),
        )
        assert any("only 'ready'" in violation for violation in broken.violations())
