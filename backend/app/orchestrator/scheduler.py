"""Conflict-free scheduling of manifest tasks onto the worker pool.

:func:`schedule_tasks` consumes a validated manifest (or a prebuilt
:class:`backend.app.orchestrator.dag.TaskDAG`) and assigns every *dispatchable*
task to exactly one worker. Its guarantees — the "scheduling without conflict"
property of the merge gate — are:

* only ``ready`` tasks are dispatched; ``in_progress``, ``blocked``, ``done``
  and ``failed`` tasks are never re-claimed (the engine's dispatch rule);
* a ready task whose upstream chain contains a ``blocked`` or ``failed`` task
  can never run and is skipped with an explicit reason;
* a task is never placed in the same wave as any of its unscheduled ready
  dependencies — wave order is a total order over the schedulable sub-graph;
* each worker carries at most one task per wave (the AATM worker model: one
  worker executes one task in its own git worktree at a time) — no worker is
  double-booked;
* a task pinned through the manifest ``assignee`` runs on that worker,
  deferring to a later wave when the worker is busy; a pin to a worker outside
  the pool is a hard :class:`SchedulerError`;
* unpinned tasks go to the free worker with the least total load, ties broken
  lexicographically, which keeps the schedule balanced and deterministic;
* the result is fully deterministic: identical input always yields an
  identical schedule.

Every :class:`Schedule` can be re-checked with :meth:`Schedule.violations`,
which returns an empty tuple exactly when the schedule is conflict-free.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from backend.app.orchestrator.dag import TaskDAG, build_dag
from orchestrator.manifest import UNASSIGNED, Task

__all__ = [
    "ScheduledWave",
    "SchedulerError",
    "Schedule",
    "SkippedTask",
    "TaskAssignment",
    "schedule_tasks",
]

#: Statuses that can never complete, so anything depending on them is parked.
#: Mirrors the engine's "blocked by upstream parked/failed dependency" rule.
_UNRUNNABLE_STATUSES: frozenset[str] = frozenset({"blocked", "failed"})


class SchedulerError(ValueError):
    """Raised when a conflict-free schedule cannot be produced."""


@dataclass(frozen=True)
class TaskAssignment:
    """One task handed to one worker in one wave."""

    task_id: str
    worker_id: str
    wave: int

    def to_dict(self) -> dict[str, Any]:
        return {"task_id": self.task_id, "worker_id": self.worker_id, "wave": self.wave}


@dataclass(frozen=True)
class ScheduledWave:
    """One dispatch round; each worker appears at most once among the assignments."""

    index: int
    assignments: tuple[TaskAssignment, ...]

    def worker_ids(self) -> tuple[str, ...]:
        return tuple(assignment.worker_id for assignment in self.assignments)

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "assignments": [assignment.to_dict() for assignment in self.assignments],
        }


@dataclass(frozen=True)
class SkippedTask:
    """A task the scheduler deliberately did not dispatch, with the reason."""

    task_id: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {"task_id": self.task_id, "reason": self.reason}


@dataclass(frozen=True)
class Schedule:
    """The deterministic, conflict-free assignment plan for a manifest."""

    dag: TaskDAG
    waves: tuple[ScheduledWave, ...]
    skipped: tuple[SkippedTask, ...]

    def assignments(self) -> tuple[TaskAssignment, ...]:
        """Every assignment, flattened in wave order."""
        return tuple(assignment for wave in self.waves for assignment in wave.assignments)

    def worker_of(self, task_id: str) -> str | None:
        """Return the worker a task was assigned to, or ``None`` if skipped."""
        for assignment in self.assignments():
            if assignment.task_id == task_id:
                return assignment.worker_id
        return None

    def violations(self) -> tuple[str, ...]:
        """Return every conflict found in this schedule (empty when conflict-free).

        Re-checks the four guarantees from the module docstring — unique task
        assignment, one task per worker per wave, dependencies in strictly
        earlier waves, and pinned assignees honored — plus completeness: every
        manifest task is either assigned or explicitly skipped.
        """
        problems: list[str] = []
        wave_of_task: dict[str, int] = {}
        for wave in self.waves:
            seen_workers: set[str] = set()
            for assignment in wave.assignments:
                if assignment.worker_id in seen_workers:
                    problems.append(
                        f"wave {wave.index}: worker {assignment.worker_id!r} is double-booked"
                    )
                seen_workers.add(assignment.worker_id)
                if assignment.task_id in wave_of_task:
                    problems.append(f"task {assignment.task_id!r} is assigned more than once")
                wave_of_task[assignment.task_id] = wave.index
                try:
                    task = self.dag.task(assignment.task_id)
                except StopIteration:
                    problems.append(f"task {assignment.task_id!r} is not in the manifest")
                    continue
                if task.status != "ready":
                    problems.append(
                        f"task {assignment.task_id!r} has status {task.status!r}; "
                        "only 'ready' tasks may be dispatched"
                    )
                if task.assignee != UNASSIGNED and task.assignee != assignment.worker_id:
                    problems.append(
                        f"task {assignment.task_id!r} is pinned to {task.assignee!r} "
                        f"but was assigned to {assignment.worker_id!r}"
                    )

        for assignment in self.assignments():
            for dep in self.dag.dependencies_of(assignment.task_id):
                dep_wave = wave_of_task.get(dep)
                if dep_wave is not None and dep_wave >= wave_of_task[assignment.task_id]:
                    problems.append(
                        f"dependency {dep!r} of task {assignment.task_id!r} is not in "
                        "a strictly earlier wave"
                    )

        assigned_ids = set(wave_of_task)
        skipped_ids = {skipped.task_id for skipped in self.skipped}
        overlap = sorted(assigned_ids & skipped_ids)
        if overlap:
            problems.append(f"tasks both assigned and skipped: {overlap}")
        missing = sorted({task.id for task in self.dag.tasks} - assigned_ids - skipped_ids)
        if missing:
            problems.append(f"tasks neither assigned nor skipped: {missing}")
        return tuple(problems)

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-serializable form of the schedule."""
        return {
            "dag": self.dag.to_dict(),
            "waves": [wave.to_dict() for wave in self.waves],
            "skipped": [skipped.to_dict() for skipped in self.skipped],
            "conflict_free": not self.violations(),
        }


def _worker_pool(dag: TaskDAG, workers: Sequence[str] | None) -> tuple[str, ...]:
    """Resolve and validate the worker pool (sorted, de-duplicated, non-empty)."""
    if workers is None:
        pool_set = {task.assignee for task in dag.tasks if task.assignee != UNASSIGNED}
    else:
        pool_set = set(workers)
    for worker in pool_set:
        if not isinstance(worker, str) or not worker.strip():
            raise SchedulerError(f"worker ids must be non-empty strings, got {worker!r}")
    pool = tuple(sorted(pool_set))
    if not pool:
        ready_count = sum(1 for task in dag.tasks if task.status == "ready")
        if ready_count:
            raise SchedulerError(
                f"no workers available to schedule {ready_count} ready task(s); "
                "pass a workers list or set manifest assignees"
            )
    return pool


def schedule_tasks(
    tasks: TaskDAG | Mapping[str, Any] | Sequence[Task | Mapping[str, Any]],
    *,
    workers: Sequence[str] | None = None,
) -> Schedule:
    """Produce the deterministic, conflict-free schedule for ``tasks``.

    ``tasks`` may be a prebuilt :class:`TaskDAG` (reused as-is), a manifest
    document (``{"tasks": [...]}``) or a sequence of task mappings /
    :class:`orchestrator.manifest.Task` objects — everything not already a DAG
    is validated through :func:`backend.app.orchestrator.dag.build_dag`.

    ``workers`` is the worker pool; when omitted, the pool is derived from the
    manifest's non-``unassigned`` assignees. Raises :class:`SchedulerError`
    when no conflict-free assignment can exist (empty pool with dispatchable
    tasks, or a task pinned to a worker outside the pool).
    """
    dag = tasks if isinstance(tasks, TaskDAG) else build_dag(tasks)
    pool = _worker_pool(dag, workers)

    status = {task.id: task.status for task in dag.tasks}

    # Tasks that can never complete: blocked/failed, and everything that
    # (transitively) depends on them. Computed over the topological order so a
    # dependency's verdict is known before its dependents'.
    unrunnable: dict[str, bool] = {}
    for task_id in dag.order:
        if status[task_id] in _UNRUNNABLE_STATUSES:
            unrunnable[task_id] = True
        else:
            unrunnable[task_id] = any(unrunnable[dep] for dep in dag.dependencies_of(task_id))

    skipped: list[SkippedTask] = []
    for task in dag.tasks:  # manifest order — deterministic skip reasons
        if task.status != "ready":
            skipped.append(
                SkippedTask(
                    task_id=task.id,
                    reason=f"status is {task.status!r}; only 'ready' tasks are dispatched",
                )
            )
        elif unrunnable[task.id]:
            culprit = next(dep for dep in dag.dependencies_of(task.id) if unrunnable[dep])
            skipped.append(
                SkippedTask(
                    task_id=task.id,
                    reason=(
                        f"upstream dependency {culprit!r} can never complete (blocked/failed chain)"
                    ),
                )
            )

    schedulable = {
        task.id for task in dag.tasks if task.status == "ready" and not unrunnable[task.id]
    }

    # Earliest wave each schedulable task may start in. Done dependencies are
    # already satisfied; every unresolved dependency pushes the task one wave
    # past the deepest one. An unresolved dependency that is not schedulable
    # (for example one that is currently in_progress) acts as a one-wave
    # barrier: the dependent can start no earlier than the next wave.
    depth: dict[str, int] = {}
    for task_id in dag.order:
        if task_id not in schedulable:
            continue
        unresolved = [dep for dep in dag.dependencies_of(task_id) if status[dep] != "done"]
        depth[task_id] = 0 if not unresolved else 1 + max(depth.get(dep, 0) for dep in unresolved)

    pending = sorted(schedulable, key=lambda task_id: (depth[task_id], task_id))
    load: dict[str, int] = {worker: 0 for worker in pool}
    placed: dict[str, int] = {}
    waves: list[ScheduledWave] = []
    round_index = 0
    # Progress guarantee: every deferral resolves in a later round (the busy set
    # resets, wave_index advances past every depth barrier, and dependencies
    # eventually place), so at least one task places per round once its depth
    # is reached. The bound is the defensive deadlock guard.
    stall_bound = max(depth.values(), default=0) + len(pending) + 1

    while pending:
        busy: set[str] = set()
        placed_now: list[tuple[str, str]] = []
        deferred: list[str] = []
        for task_id in pending:
            if round_index < depth[task_id]:
                deferred.append(task_id)
                continue
            # Dependency ordering is checked against the round the dependency was
            # *actually* placed in, not merely against the current round: a
            # dependency that could not be placed yet (its pinned worker was busy,
            # or no worker was free) must not let its dependent overtake it. An
            # unplaced dependency therefore blocks the dependent outright
            # (``placed.get`` defaults to the current round), which keeps every
            # dependency in a strictly earlier wave than its dependents.
            blocked_by_dependency = any(
                dep in schedulable and placed.get(dep, round_index) >= round_index
                for dep in dag.dependencies_of(task_id)
            )
            if blocked_by_dependency:
                deferred.append(task_id)
                continue

            pinned = dag.task(task_id).assignee
            if pinned != UNASSIGNED:
                if pinned not in load:
                    raise SchedulerError(
                        f"task {task_id!r} is pinned to worker {pinned!r}, "
                        f"which is not in the worker pool {list(pool)}"
                    )
                if pinned in busy:
                    deferred.append(task_id)
                    continue
                worker = pinned
            else:
                free = [candidate for candidate in pool if candidate not in busy]
                if not free:
                    deferred.append(task_id)
                    continue
                worker = min(free, key=lambda candidate: (load[candidate], candidate))

            busy.add(worker)
            load[worker] += 1
            placed[task_id] = round_index
            placed_now.append((task_id, worker))

        if placed_now:
            # Empty rounds are skipped and wave indices stay contiguous, so a
            # consumer reading wave k sees exactly the tasks dispatchable in
            # dispatch round k of the emitted schedule.
            wave_position = len(waves)
            waves.append(
                ScheduledWave(
                    index=wave_position,
                    assignments=tuple(
                        TaskAssignment(task_id, worker, wave_position)
                        for task_id, worker in placed_now
                    ),
                )
            )
        elif round_index > stall_bound:  # pragma: no cover - defensive guard
            raise SchedulerError(
                f"scheduling stalled in round {round_index}: no task could be "
                f"placed among {deferred!r}"
            )
        pending = sorted(deferred, key=lambda task_id: (depth[task_id], task_id))
        round_index += 1

    schedule = Schedule(dag=dag, waves=tuple(waves), skipped=tuple(skipped))
    residual = schedule.violations()
    if residual:  # pragma: no cover - defensive, the algorithm maintains the invariants
        raise SchedulerError(
            "internal error: produced schedule violates its own invariants: " + "; ".join(residual)
        )
    return schedule
