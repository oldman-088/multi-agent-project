"""Worker roster: roles, capabilities and assignment.

docs/SPEC.md (Phase 3, workforce engine) requires the engine to "assign
workers by role and capability".  A :class:`WorkerSpec` is one member of the
roster; a task declares what it needs through ``TaskSpec.required_roles`` and
``TaskSpec.required_capabilities``:

* **roles** are alternatives — a worker qualifies when it holds *one* of the
  required roles (an empty requirement matches every worker);
* **capabilities** are cumulative — a worker qualifies only when it holds
  *all* of them (an empty requirement matches every worker).

The scheduler (:mod:`app.workflows.scheduler`) uses these helpers to pick a
worker for a task; a task nobody in the roster can take is reported instead of
being silently executed by the wrong worker.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .dag import TaskSpec


@dataclass(frozen=True, slots=True)
class WorkerSpec:
    """One worker of the roster.

    Attributes:
        worker_id: Stable name of the worker slot (audit field of the claim).
        roles: Roles this worker holds, e.g. ``("backend", "reviewer")``.
        capabilities: Capabilities this worker holds, e.g. ``("python",)``.
        max_attempts: Optional per-worker attempt budget: how many attempts
            this worker may run in one workflow run.  ``None`` means "no
            per-worker cap" (the run's global limits still apply).
    """

    worker_id: str
    roles: tuple[str, ...] = ()
    capabilities: tuple[str, ...] = ()
    max_attempts: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.worker_id, str) or not self.worker_id:
            raise ValueError("worker_id must be a non-empty string")
        for value in self.roles:
            if not isinstance(value, str) or not value:
                raise ValueError(f"roles entries must be non-empty strings: {value!r}")
        for value in self.capabilities:
            if not isinstance(value, str) or not value:
                raise ValueError(f"capabilities entries must be non-empty strings: {value!r}")
        if self.max_attempts is not None and (
            isinstance(self.max_attempts, bool)
            or not isinstance(self.max_attempts, int)
            or self.max_attempts < 1
        ):
            raise ValueError(f"max_attempts must be None or an int >= 1, got {self.max_attempts!r}")

    def matches(self, task: TaskSpec) -> bool:
        """Whether this worker may run ``task`` (role and capability rules)."""
        role_ok = not task.required_roles or bool(set(task.required_roles) & set(self.roles))
        capability_ok = not task.required_capabilities or set(task.required_capabilities) <= set(
            self.capabilities
        )
        return role_ok and capability_ok


def eligible_workers(task: TaskSpec, workers: Iterable[WorkerSpec]) -> tuple[WorkerSpec, ...]:
    """Every worker of the roster that may run ``task`` (roster order)."""
    return tuple(worker for worker in workers if worker.matches(task))


def select_worker(
    task: TaskSpec,
    workers: Sequence[WorkerSpec],
    *,
    busy: Iterable[str] = (),
    exhausted: Iterable[str] = (),
) -> WorkerSpec | None:
    """Pick the first free worker that may run ``task``.

    Args:
        task: The task to assign.
        workers: The roster, in preference order.
        busy: Ids of the workers that are currently executing an attempt.
        exhausted: Ids of the workers that used up their attempt budget.

    Returns:
        The chosen worker, or ``None`` when no roster member is free *and*
        eligible right now (either every candidate is busy or nobody matches).
    """
    busy_ids = set(busy)
    exhausted_ids = set(exhausted)
    for worker in workers:
        if worker.worker_id in busy_ids or worker.worker_id in exhausted_ids:
            continue
        if worker.matches(task):
            return worker
    return None
