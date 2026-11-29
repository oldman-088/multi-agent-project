"""Conflict-free task-DAG construction over the shared task-manifest contract.

This module is the backend orchestrator's DAG builder. It reuses the single
task-manifest contract at exactly ``docs/ORCHESTRATION.md`` — implemented by
:mod:`orchestrator.manifest` — instead of defining a second task schema, so the
backend, the top-level orchestration engine and the reference validator always
agree on the same task data and the same error type
(:class:`orchestrator.manifest.ManifestError`).

:func:`build_dag` turns validated manifest tasks into a :class:`TaskDAG`:

* a deterministic topological ``order`` (lexicographic Kahn's algorithm —
  identical input always yields an identical order);
* parallel execution ``waves`` — a task's wave is one past the deepest wave of
  its dependencies, so every dependency of a wave-``k`` task lives in a
  strictly earlier wave. That "no conflict" property is what
  :mod:`backend.app.orchestrator.scheduler` relies on.

The DAG is pure structure over the whole manifest: tasks of every status
(``done``, ``blocked``, …) appear in it, and :func:`build_dag` performs no
dispatch decisions. Dispatch/assignment is the scheduler's job.
"""

from __future__ import annotations

import heapq
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from orchestrator.manifest import ManifestError, Task, parse_manifest, parse_task

__all__ = ["TaskDAG", "build_dag"]


@dataclass(frozen=True)
class TaskDAG:
    """A validated, acyclic task graph with a deterministic execution order.

    Attributes:
        tasks: Every task of the manifest, in manifest order.
        order: Deterministic topological order of the task ids.
        waves: Parallel execution waves; ``waves[k]`` lists the task ids whose
            dependencies all live in waves ``< k`` (each wave is sorted).
    """

    tasks: tuple[Task, ...]
    order: tuple[str, ...]
    waves: tuple[tuple[str, ...], ...]
    _dependencies: Mapping[str, tuple[str, ...]] = field(repr=False, compare=False)
    _dependents: Mapping[str, tuple[str, ...]] = field(repr=False, compare=False)
    _wave_of: Mapping[str, int] = field(repr=False, compare=False)

    def task(self, task_id: str) -> Task:
        """Return the task record for ``task_id`` (KeyError when unknown)."""
        return next(task for task in self.tasks if task.id == task_id)

    def dependencies_of(self, task_id: str) -> tuple[str, ...]:
        """Return the ids ``task_id`` depends on (must complete before it)."""
        return self._dependencies[task_id]

    def dependents_of(self, task_id: str) -> tuple[str, ...]:
        """Return the ids that depend on ``task_id``."""
        return self._dependents[task_id]

    def wave_of(self, task_id: str) -> int:
        """Return the execution-wave index of ``task_id``."""
        return self._wave_of[task_id]

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-serializable form of the DAG."""
        return {
            "tasks": [task.to_dict() for task in self.tasks],
            "order": list(self.order),
            "waves": [list(wave) for wave in self.waves],
        }


def _normalize_tasks(
    source: Mapping[str, Any] | Sequence[Task | Mapping[str, Any]],
) -> list[Task]:
    """Accept a manifest document or a sequence of task records/Task objects."""
    if isinstance(source, Mapping):
        return list(parse_manifest(source))
    if isinstance(source, Sequence) and not isinstance(source, (str, bytes)):
        tasks: list[Task] = []
        for index, item in enumerate(source):
            if isinstance(item, Task):
                tasks.append(item)
            elif isinstance(item, Mapping):
                tasks.append(parse_task(item, context=f"tasks[{index}]"))
            else:
                raise ManifestError(
                    f"tasks[{index}]: must be a task mapping or an "
                    f"orchestrator.manifest.Task, got {type(item).__name__}"
                )
        return tasks
    raise ManifestError(
        "manifest: must be a manifest document mapping or a sequence of tasks, "
        f"got {type(source).__name__}"
    )


def build_dag(
    source: Mapping[str, Any] | Sequence[Task | Mapping[str, Any]],
) -> TaskDAG:
    """Validate ``source`` against the shared contract and build its TaskDAG.

    ``source`` may be a manifest document (``{"tasks": [...]}``), a sequence of
    task mappings, or a sequence of already-constructed
    :class:`orchestrator.manifest.Task` objects. Everything is re-validated
    through :func:`orchestrator.manifest.parse_manifest`, so duplicate ids,
    unknown or self dependencies and dependency cycles raise
    :class:`orchestrator.manifest.ManifestError` even for hand-built objects.
    """
    candidates = _normalize_tasks(source)
    # Round-trip through the reference validator: one validation path for every
    # input shape, including Task objects built by hand (which may carry cycles
    # or unknown dependency ids that no document parser would have accepted).
    tasks = list(parse_manifest({"tasks": [task.to_dict() for task in candidates]}))

    dependencies: dict[str, tuple[str, ...]] = {task.id: task.dependencies for task in tasks}
    dependents: dict[str, list[str]] = {task.id: [] for task in tasks}
    for task in tasks:
        for dep in task.dependencies:
            dependents[dep].append(task.id)

    # Deterministic topological order: lexicographic Kahn's algorithm.
    remaining = {task.id: len(task.dependencies) for task in tasks}
    frontier = [task.id for task in tasks if not task.dependencies]
    heapq.heapify(frontier)
    order: list[str] = []
    while frontier:
        current = heapq.heappop(frontier)
        order.append(current)
        for dependent in dependents[current]:
            remaining[dependent] -= 1
            if remaining[dependent] == 0:
                heapq.heappush(frontier, dependent)
    # parse_manifest rejected cycles, so the walk covers every task exactly once.
    if len(order) != len(tasks):  # pragma: no cover - defensive, validator-guaranteed
        raise ManifestError(
            "dependencies form a cycle; the manifest validator must have accepted an invalid graph"
        )

    # Waves: longest-path depth over the DAG. Iterating the topological order
    # guarantees every dependency's depth is known before its dependents'.
    depth: dict[str, int] = {}
    for task_id in order:
        deps = dependencies[task_id]
        depth[task_id] = 0 if not deps else 1 + max(depth[dep] for dep in deps)
    wave_count = max(depth.values(), default=-1) + 1
    waves: list[list[str]] = [[] for _ in range(wave_count)]
    for task_id in order:
        waves[depth[task_id]].append(task_id)
    frozen_waves = tuple(tuple(sorted(wave)) for wave in waves)

    wave_of = {
        task_id: wave_index for wave_index, wave in enumerate(frozen_waves) for task_id in wave
    }
    return TaskDAG(
        tasks=tuple(tasks),
        order=tuple(order),
        waves=frozen_waves,
        _dependencies={task_id: tuple(deps) for task_id, deps in dependencies.items()},
        _dependents={task_id: tuple(ids) for task_id, ids in dependents.items()},
        _wave_of=wave_of,
    )
