"""Runtime task-state store for the orchestration scheduler.

The orchestration engine (:mod:`orchestrator.scheduler`) dispatches the tasks of
the shared task register that the contract at exactly ``docs/ORCHESTRATION.md``
defines. This module is where every one of those dispatches is recorded: each
task starts ``queued``, becomes ``running`` when an executor picks it up, and
ends ``done`` or ``failed``. A failed task may be re-queued once more when the
scheduler retries it (``failed`` -> ``queued``), but ``done`` is terminal.

Contract mapping (``docs/ORCHESTRATION.md`` §3, "Informative mapping onto the
orchestration engine's runtime task states"): the register's ``ready`` maps to
``queued`` (contract: ``pending``), ``in_progress`` to ``running`` (contract:
``claimed``/``running``), ``done`` to ``done`` (contract: ``succeeded``) and
``failed`` to ``failed`` (contract: ``failed``/``cancelled``).

The store is deliberately independent of any executor and of any I/O: callers
register tasks, transition them, and read the recorded history. Everything is
timestamped with an injectable clock so the recorded transitions are
deterministic in tests. :meth:`StateStore.dump` optionally persists the whole
record as JSON (a caller-chosen path — never a tracked repository file).
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any


class TaskState(StrEnum):
    """The four runtime states a dispatched task can be in."""

    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


#: Every legal state change. A task is registered in one of
#: :data:`INITIAL_STATES`; from ``queued`` it can only start (``running``) or be
#: abandoned (``failed``) when a dependency failed terminally; a ``running`` task
#: ends ``done`` or ``failed``; a ``failed`` task is re-queued exactly by a retry;
#: ``done`` is terminal.
ALLOWED_TRANSITIONS: dict[TaskState, frozenset[TaskState]] = {
    TaskState.QUEUED: frozenset({TaskState.RUNNING, TaskState.FAILED}),
    TaskState.RUNNING: frozenset({TaskState.DONE, TaskState.FAILED}),
    TaskState.FAILED: frozenset({TaskState.QUEUED}),
    TaskState.DONE: frozenset(),
}

#: States a task may be registered in: the register's ``ready``/``in_progress``/
#: ``blocked`` tasks start ``queued``, its ``done``/``failed`` tasks are mirrored
#: as already terminal (``docs/ORCHESTRATION.md`` §3).
INITIAL_STATES: frozenset[TaskState] = frozenset(
    {TaskState.QUEUED, TaskState.DONE, TaskState.FAILED}
)

#: States with no outgoing transition.
TERMINAL_STATES: frozenset[TaskState] = frozenset({TaskState.DONE, TaskState.FAILED})


class StateError(ValueError):
    """Base error of the runtime state store."""


class UnknownTaskError(StateError):
    """Raised when a transition targets a task that was never registered."""


class IllegalTransitionError(StateError):
    """Raised when a state change violates :data:`ALLOWED_TRANSITIONS`."""


def _now_iso(clock: Callable[[], datetime]) -> str:
    moment = clock()
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    return moment.isoformat()


@dataclass(frozen=True)
class Transition:
    """One recorded state change of one task."""

    task_id: str
    from_state: TaskState | None
    to_state: TaskState
    at: str
    attempt: int
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "from": self.from_state.value if self.from_state is not None else None,
            "to": self.to_state.value,
            "at": self.at,
            "attempt": self.attempt,
            "reason": self.reason,
        }


@dataclass
class TaskStateRecord:
    """Current state plus the full transition history of one task."""

    task_id: str
    state: TaskState
    attempts: int = 0
    transitions: list[Transition] = field(default_factory=list)

    @property
    def retries(self) -> int:
        """Number of re-attempts after the first one (0 when never retried)."""
        return max(0, self.attempts - 1)

    @property
    def is_terminal(self) -> bool:
        return self.state in TERMINAL_STATES

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "state": self.state.value,
            "attempts": self.attempts,
            "retries": self.retries,
            "transitions": [transition.to_dict() for transition in self.transitions],
        }


class StateStore:
    """Thread-safe record of every task-state transition of one run.

    ``clock`` defaults to :func:`datetime.now` in UTC and exists so tests can pin
    the recorded timestamps.
    """

    def __init__(self, *, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(UTC))
        self._lock = threading.RLock()
        self._records: dict[str, TaskStateRecord] = {}
        self._order: list[str] = []

    # -- registration ------------------------------------------------------
    def register(
        self,
        task_id: str,
        *,
        initial_state: TaskState = TaskState.QUEUED,
        reason: str | None = None,
    ) -> TaskStateRecord:
        """Register ``task_id`` in ``initial_state`` and record that transition."""
        if not isinstance(task_id, str) or not task_id.strip():
            raise StateError("task_id: must be a non-empty string")
        state = TaskState(initial_state)
        if state not in INITIAL_STATES:
            raise StateError(
                f"task {task_id!r}: initial state must be one of "
                f"{sorted(item.value for item in INITIAL_STATES)}, got {state.value!r}"
            )
        with self._lock:
            if task_id in self._records:
                raise StateError(f"task {task_id!r} is already registered")
            record = TaskStateRecord(task_id=task_id, state=state)
            record.transitions.append(
                Transition(
                    task_id=task_id,
                    from_state=None,
                    to_state=state,
                    at=_now_iso(self._clock),
                    attempt=0,
                    reason=reason or "registered",
                )
            )
            self._records[task_id] = record
            self._order.append(task_id)
            return record

    # -- transitions -------------------------------------------------------
    def transition(
        self, task_id: str, to_state: TaskState, *, reason: str | None = None
    ) -> Transition:
        """Move ``task_id`` to ``to_state``, recording the change.

        Raises :class:`UnknownTaskError` for an unregistered task and
        :class:`IllegalTransitionError` for a change the state machine forbids, so
        a caller can never silently skip a state or revive a finished task.
        """
        with self._lock:
            record = self._require(task_id)
            target = TaskState(to_state)
            allowed = ALLOWED_TRANSITIONS[record.state]
            if target not in allowed:
                allowed_names = sorted(item.value for item in allowed)
                raise IllegalTransitionError(
                    f"task {task_id!r}: illegal transition "
                    f"{record.state.value} -> {target.value}; "
                    f"allowed from {record.state.value}: {allowed_names}"
                )
            if target is TaskState.RUNNING:
                record.attempts += 1
            transition = Transition(
                task_id=task_id,
                from_state=record.state,
                to_state=target,
                at=_now_iso(self._clock),
                attempt=record.attempts,
                reason=reason,
            )
            record.state = target
            record.transitions.append(transition)
            return transition

    # -- queries -----------------------------------------------------------
    def contains(self, task_id: str) -> bool:
        with self._lock:
            return task_id in self._records

    def state_of(self, task_id: str) -> TaskState:
        with self._lock:
            return self._require(task_id).state

    def record(self, task_id: str) -> TaskStateRecord:
        with self._lock:
            return self._require(task_id)

    def task_ids(self) -> list[str]:
        """Registered ids, in registration order."""
        with self._lock:
            return list(self._order)

    def history(self, task_id: str | None = None) -> list[Transition]:
        """Transitions of one task, or of every task in registration order."""
        with self._lock:
            if task_id is not None:
                return list(self._require(task_id).transitions)
            transitions: list[Transition] = []
            for registered in self._order:
                transitions.extend(self._records[registered].transitions)
            return transitions

    def counts(self) -> dict[str, int]:
        """How many tasks are currently in each state (all four keys present)."""
        with self._lock:
            counts = {state.value: 0 for state in TaskState}
            for record in self._records.values():
                counts[record.state.value] += 1
            return counts

    def snapshot(self) -> dict[str, Any]:
        """JSON-serializable view of the store: current states and transitions."""
        with self._lock:
            records = [self._records[task_id].to_dict() for task_id in self._order]
            return {
                "counts": self.counts(),
                "tasks": {record["task_id"]: record for record in records},
                "transitions": [transition.to_dict() for transition in self.history()],
            }

    def dump(self, path: str | Path) -> Path:
        """Write :meth:`snapshot` to ``path`` as JSON (atomically)."""
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.snapshot(), ensure_ascii=False, indent=2, sort_keys=True)
        descriptor, temporary = tempfile.mkstemp(dir=str(target.parent), prefix=".state-")
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(payload + "\n")
            os.replace(temporary, target)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        return target

    def _require(self, task_id: str) -> TaskStateRecord:
        try:
            return self._records[task_id]
        except KeyError:
            raise UnknownTaskError(
                f"task {task_id!r} is not registered in the state store"
            ) from None
