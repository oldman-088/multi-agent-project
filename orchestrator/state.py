"""Runtime task-state tracking for the orchestration scheduler.

The scheduler (:mod:`orchestrator.scheduler`) executes ready tasks from the
shared task-manifest contract (``docs/ORCHESTRATION.md``, see
:mod:`orchestrator.manifest`) and records **every** lifecycle transition of a
task through its :class:`StateLog`. The runtime states are the four scheduler
states named by the orchestration task — ``queued``, ``running``, ``done`` and
``failed`` — and this module is the single place where those transitions are
defined, validated and recorded.

State machine::

    queued  → running   (a concurrency slot opened and the runner started)
    queued  → failed    (a dependency failed; the task can never run)
    running → queued    (an attempt failed; the task is retried)
    running → done      (the runner completed the task)
    running → failed    (the last attempt failed; retry budget exhausted)

``done`` and ``failed`` are terminal: no transition may leave them. Every
recorded :class:`StateTransition` carries the task id, the from/to states, the
attempt number it belongs to, a human-readable reason, and a timestamp from the
(clock is injectable for deterministic tests).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

#: Runtime state: the task is waiting to run (initial state, or awaiting a
#: retry after a failed attempt).
QUEUED: Literal["queued"] = "queued"
#: Runtime state: an attempt is actively executing the task.
RUNNING: Literal["running"] = "running"
#: Runtime state: the task completed successfully. Terminal.
DONE: Literal["done"] = "done"
#: Runtime state: the task failed terminally. Terminal.
FAILED: Literal["failed"] = "failed"

#: One of the four scheduler runtime states.
TaskState = Literal["queued", "running", "done", "failed"]

#: All runtime states, in lifecycle order (docs/ORCHESTRATION.md maps the
#: manifest's statuses onto these runtime states).
VALID_STATES: tuple[TaskState, ...] = (QUEUED, RUNNING, DONE, FAILED)

#: States with no outgoing transitions.
TERMINAL_STATES: frozenset[TaskState] = frozenset({DONE, FAILED})

#: Every legal transition of the state machine. Anything else is a bug and
#: raises :class:`StateError`.
ALLOWED_TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    QUEUED: frozenset({RUNNING, FAILED}),
    RUNNING: frozenset({QUEUED, DONE, FAILED}),
    DONE: frozenset(),
    FAILED: frozenset(),
}


class StateError(RuntimeError):
    """Raised when an illegal or unknown state transition is attempted.

    The message names the task and the offending from/to states so the
    scheduler's state log can never silently record an impossible history.
    """


@dataclass(frozen=True)
class StateTransition:
    """One recorded state change of one task.

    ``from_state`` is ``None`` exactly for the initial enqueue (the task's
    first appearance in the log); every later transition names the state it
    leaves. ``attempt`` is the 1-based attempt number the transition belongs
    to (``0`` for the initial enqueue).
    """

    task_id: str
    from_state: TaskState | None
    to_state: TaskState
    attempt: int
    reason: str
    timestamp: float

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-serializable form of this transition."""
        return {
            "task_id": self.task_id,
            "from_state": self.from_state,
            "to_state": self.to_state,
            "attempt": self.attempt,
            "reason": self.reason,
            "timestamp": self.timestamp,
        }


class StateLog:
    """Append-only recorder of every task state transition of one run.

    The scheduler drives tasks through :meth:`enqueue` and :meth:`transition`;
    both validate the state machine and append a :class:`StateTransition`, so
    the log is a complete, in-order history of the run. Illegal moves
    (starting a finished task, retrying a terminal one, moving to an unknown
    state, …) raise :class:`StateError` instead of being recorded.
    """

    def __init__(self, *, clock: Callable[[], float] | None = None) -> None:
        self._clock: Callable[[], float] = clock if clock is not None else time.time
        self._transitions: list[StateTransition] = []
        self._current: dict[str, TaskState] = {}

    @property
    def transitions(self) -> tuple[StateTransition, ...]:
        """Every recorded transition, in order."""
        return tuple(self._transitions)

    def state_of(self, task_id: str) -> TaskState | None:
        """Return the current state of ``task_id``, or ``None`` if unknown."""
        return self._current.get(task_id)

    def current_states(self) -> dict[str, TaskState]:
        """Return the current state of every known task (insertion-ordered)."""
        return dict(self._current)

    def transitions_for(self, task_id: str) -> tuple[StateTransition, ...]:
        """Return the recorded transitions of one task, in order."""
        return tuple(t for t in self._transitions if t.task_id == task_id)

    def enqueue(
        self, task_id: str, *, attempt: int = 0, reason: str = "enqueued"
    ) -> StateTransition:
        """Record a task's first appearance: the initial ``queued`` state.

        ``from_state`` is ``None`` for this entry. Enqueuing a task that is
        already known raises :class:`StateError`.
        """
        if task_id in self._current:
            raise StateError(
                f"task {task_id!r} is already known (state {self._current[task_id]!r})"
            )
        return self._record(task_id, None, QUEUED, attempt, reason)

    def transition(
        self,
        task_id: str,
        to_state: TaskState,
        *,
        attempt: int,
        reason: str = "",
    ) -> StateTransition:
        """Record a legal state change of a known task.

        The move must be listed in :data:`ALLOWED_TRANSITIONS` for the task's
        current state; anything else raises :class:`StateError`.
        """
        current = self._current.get(task_id)
        if current is None:
            raise StateError(f"task {task_id!r} was never enqueued")
        if to_state not in VALID_STATES:
            raise StateError(
                f"task {task_id!r}: unknown state {to_state!r}; "
                f"expected one of {list(VALID_STATES)}"
            )
        allowed = ALLOWED_TRANSITIONS[current]
        if to_state not in allowed:
            raise StateError(
                f"task {task_id!r}: illegal transition {current!r} -> {to_state!r} "
                f"(allowed: {sorted(allowed) or 'none — terminal state'})"
            )
        return self._record(task_id, current, to_state, attempt, reason)

    def _record(
        self,
        task_id: str,
        from_state: TaskState | None,
        to_state: TaskState,
        attempt: int,
        reason: str,
    ) -> StateTransition:
        if not isinstance(attempt, int) or attempt < 0:
            raise StateError(
                f"task {task_id!r}: attempt must be a non-negative int, got {attempt!r}"
            )
        transition = StateTransition(
            task_id=task_id,
            from_state=from_state,
            to_state=to_state,
            attempt=attempt,
            reason=reason,
            timestamp=self._clock(),
        )
        self._transitions.append(transition)
        self._current[task_id] = to_state
        return transition

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-serializable form of the whole log."""
        return {
            "states": dict(self._current),
            "transitions": [t.to_dict() for t in self._transitions],
        }
