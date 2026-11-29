"""Task-dispatch scheduling engine over the shared task-manifest contract.

This is the orchestration engine's dispatcher. It reads the project's
task-register (سجل المهام) from the shared contract at exactly
``docs/ORCHESTRATION.md`` (:data:`orchestrator.manifest.CONTRACT_PATH`, loaded
and validated with :func:`load_register`), resolves the tasks' dependencies,
and executes every ready task whose dependencies are satisfied — immediately
and concurrently, bounded by ``max_concurrency``. Every state change is
recorded through :mod:`orchestrator.state` (``queued``, ``running``, ``done``,
``failed``), and a failed attempt is retried automatically up to a bounded
``max_attempts`` budget (never an unlimited loop).

Guarantees:

* **Immediate dispatch** — every ready task whose dependencies are all
  ``done`` starts as soon as that holds (and a concurrency slot is free); the
  engine never waits for unrelated tasks or artificial batch rounds.
* **Dependency gating** — a task is never started before every task named in
  its ``dependencies`` has completed (manifest ``done``, or executed to
  ``done`` in this run). A ready task whose dependency fails terminally is
  marked ``failed`` without ever being started (and so on, transitively).
* **Concurrency cap** — at most ``max_concurrency`` runners execute at the
  same time; the run report's ``max_parallel_observed`` attests the peak.
* **Bounded retries** — a failing task is retried at most ``max_attempts - 1``
  times (``running`` → ``queued`` → ``running`` …), then ends ``failed``.

The register comes from the contract document's full snapshot (the ``tasks``
JSON block that carries the project's mixed lifecycle statuses); the engine
dispatches exactly its ``ready`` tasks, exactly as
docs/ORCHESTRATION.md §5.2 describes.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from orchestrator.manifest import CONTRACT_PATH, ManifestError, Task, parse_manifest
from orchestrator.state import (
    DONE,
    FAILED,
    QUEUED,
    RUNNING,
    StateLog,
    StateTransition,
    TaskState,
)

#: A runner executes one attempt of one task. It returns the task's result on
#: success and raises on failure (the scheduler then applies its retry budget).
TaskRunner = Callable[[Task, int], Awaitable[Any]]

#: The shared contract, resolved against this package's location (repo root).
_CONTRACT_FILE: Path = Path(__file__).resolve().parent.parent / CONTRACT_PATH


@dataclass(frozen=True)
class TaskRun:
    """The outcome of one scheduled (``ready``) task."""

    task_id: str
    title: str
    assignee: str
    state: TaskState
    attempts: int
    result: Any = None
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-serializable form of this run record."""
        return {
            "task_id": self.task_id,
            "title": self.title,
            "assignee": self.assignee,
            "state": self.state,
            "attempts": self.attempts,
            "result": self.result,
            "error": self.error,
        }


@dataclass(frozen=True)
class ScheduleRunReport:
    """The full report of one scheduler run over a task register."""

    contract_path: str
    max_concurrency: int
    max_attempts: int
    max_parallel_observed: int
    tasks: tuple[TaskRun, ...]
    transitions: tuple[StateTransition, ...]

    def run_of(self, task_id: str) -> TaskRun:
        """Return the :class:`TaskRun` of ``task_id`` (raises ``KeyError``)."""
        for run in self.tasks:
            if run.task_id == task_id:
                return run
        raise KeyError(task_id)

    @property
    def done_ids(self) -> tuple[str, ...]:
        """Ids of the tasks that completed successfully."""
        return tuple(r.task_id for r in self.tasks if r.state == DONE)

    @property
    def failed_ids(self) -> tuple[str, ...]:
        """Ids of the tasks that ended ``failed`` (executed or propagated)."""
        return tuple(r.task_id for r in self.tasks if r.state == FAILED)

    @property
    def waiting_ids(self) -> tuple[str, ...]:
        """Ids still ``queued`` at the end: waiting on incomplete dependencies."""
        return tuple(r.task_id for r in self.tasks if r.state == QUEUED)

    @property
    def ok(self) -> bool:
        """True when every scheduled task reached ``done``."""
        return all(r.state == DONE for r in self.tasks)

    def to_dict(self) -> dict[str, Any]:
        """Return the JSON-serializable form of this report."""
        return {
            "contract_path": self.contract_path,
            "max_concurrency": self.max_concurrency,
            "max_attempts": self.max_attempts,
            "max_parallel_observed": self.max_parallel_observed,
            "ok": self.ok,
            "tasks": [r.to_dict() for r in self.tasks],
            "transitions": [t.to_dict() for t in self.transitions],
        }


@dataclass
class _ScheduledRun:
    """Mutable working state of one scheduled task during a run."""

    task: Task
    started: bool = False
    attempts: int = 0
    result: Any = None
    error: str | None = None


def _json_blocks(text: str) -> list[str]:
    """Return the content of every fenced ```json block in a markdown document."""
    blocks: list[str] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        if lines[index].strip() == "```json":
            start = index + 1
            index = start
            while index < len(lines) and lines[index].strip() != "```":
                index += 1
            blocks.append("\n".join(lines[start:index]))
        index += 1
    return blocks


def load_register(contract_path: str | Path | None = None) -> list[Task]:
    """Read the project's task register from the shared contract document.

    The contract (``docs/ORCHESTRATION.md`` by default) embeds the register as
    the full snapshot — the ``{"tasks": [...]}`` JSON block that carries at
    least one non-``ready`` status. That snapshot is validated with the
    reference validator (:func:`orchestrator.manifest.parse_manifest`), so the
    engine always runs exactly the schema the contract defines.
    """
    path = Path(contract_path) if contract_path is not None else _CONTRACT_FILE
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ManifestError(f"cannot read contract {path}: {exc}") from exc

    registers: list[object] = []
    for block in _json_blocks(text):
        try:
            document = json.loads(block)
        except json.JSONDecodeError as exc:
            raise ManifestError(f"{path}: invalid JSON in contract block: {exc}") from exc
        if not isinstance(document, dict) or set(document) != {"tasks"}:
            continue
        raw_tasks = document["tasks"]
        if not isinstance(raw_tasks, list) or not raw_tasks:
            continue
        if any(isinstance(task, dict) and task.get("status") != "ready" for task in raw_tasks):
            registers.append(document)

    if len(registers) != 1:
        raise ManifestError(
            f"{path}: expected exactly one full task-register snapshot (a 'tasks' document "
            f"with at least one non-ready status), found {len(registers)}"
        )
    return parse_manifest(registers[0])


class Scheduler:
    """Executes the register's ready tasks concurrently with bounded retries.

    ``runner`` performs one attempt of one task (``runner(task, attempt)``);
    raising marks the attempt failed. At most ``max_concurrency`` attempts
    execute at any moment, and each task gets at most ``max_attempts`` attempts
    in total. Every state change is appended to ``state_log`` (a fresh
    :class:`orchestrator.state.StateLog` is created when none is given).
    """

    def __init__(
        self,
        *,
        runner: TaskRunner,
        max_concurrency: int = 4,
        max_attempts: int = 3,
        state_log: StateLog | None = None,
    ) -> None:
        if max_concurrency < 1:
            raise ValueError(f"max_concurrency must be >= 1, got {max_concurrency}")
        if max_attempts < 1:
            raise ValueError(f"max_attempts must be >= 1, got {max_attempts}")
        self._runner = runner
        self._max_concurrency = max_concurrency
        self._max_attempts = max_attempts
        self._state = state_log if state_log is not None else StateLog()

    @property
    def state_log(self) -> StateLog:
        """The transition log backing this scheduler."""
        return self._state

    async def run(
        self,
        tasks: Sequence[Task] | None = None,
        *,
        contract_path: str | Path | None = None,
    ) -> ScheduleRunReport:
        """Run one scheduling pass and return its report.

        With ``tasks`` omitted, the register is read from the shared contract
        (``docs/ORCHESTRATION.md``, or ``contract_path``). Explicit tasks are
        re-validated against the contract schema first. Only the register's
        ``ready`` tasks are scheduled; ``done`` tasks count as completed
        dependencies, ``failed`` tasks as terminal ones, and ``blocked`` /
        ``in_progress`` tasks are waited on (their dependents stay queued).
        """
        if tasks is None:
            register = load_register(contract_path)
        else:
            register = parse_manifest({"tasks": [task.to_dict() for task in tasks]})

        complete: set[str] = {t.id for t in register if t.status == "done"}
        unrunnable: set[str] = {t.id for t in register if t.status == "failed"}
        runs: dict[str, _ScheduledRun] = {}
        for task in register:
            if task.status == "ready":
                runs[task.id] = _ScheduledRun(task=task)
                self._state.enqueue(task.id, attempt=0, reason="ready task queued for dispatch")

        sem = asyncio.Semaphore(self._max_concurrency)
        in_flight = 0
        max_parallel = 0

        async def execute(rec: _ScheduledRun) -> None:
            nonlocal in_flight, max_parallel
            while True:
                async with sem:
                    rec.attempts += 1
                    self._state.transition(
                        rec.task.id,
                        RUNNING,
                        attempt=rec.attempts,
                        reason=f"attempt {rec.attempts}/{self._max_attempts} started",
                    )
                    in_flight += 1
                    max_parallel = max(max_parallel, in_flight)
                    try:
                        rec.result = await self._runner(rec.task, rec.attempts)
                    except Exception as exc:  # failure is data here, not control flow
                        rec.error = f"{type(exc).__name__}: {exc}"
                    else:
                        rec.error = None
                    finally:
                        in_flight -= 1
                if rec.error is None:
                    self._state.transition(
                        rec.task.id, DONE, attempt=rec.attempts, reason="task completed"
                    )
                    complete.add(rec.task.id)
                    return
                if rec.attempts < self._max_attempts:
                    self._state.transition(
                        rec.task.id,
                        QUEUED,
                        attempt=rec.attempts,
                        reason=f"attempt {rec.attempts} failed ({rec.error}); retrying",
                    )
                    continue
                last_error = rec.error
                rec.error = (
                    f"attempt {rec.attempts} failed ({last_error}); "
                    f"retry budget of {self._max_attempts} attempt(s) exhausted"
                )
                self._state.transition(rec.task.id, FAILED, attempt=rec.attempts, reason=rec.error)
                unrunnable.add(rec.task.id)
                return

        running: dict[str, asyncio.Task[None]] = {}
        while True:
            # Dispatch fixpoint: start every startable task now, and propagate
            # terminal dependency failures transitively, before waiting again.
            while True:
                progressed = False
                for rec in runs.values():
                    if rec.started or self._state.state_of(rec.task.id) in (DONE, FAILED):
                        continue
                    blocked_by = next(
                        (dep for dep in rec.task.dependencies if dep in unrunnable), None
                    )
                    if blocked_by is not None:
                        rec.error = f"dependency {blocked_by!r} failed; task can never run"
                        self._state.transition(
                            rec.task.id, FAILED, attempt=rec.attempts, reason=rec.error
                        )
                        unrunnable.add(rec.task.id)
                        progressed = True
                        continue
                    if all(dep in complete for dep in rec.task.dependencies):
                        rec.started = True
                        running[rec.task.id] = asyncio.create_task(execute(rec))
                        progressed = True
                if not progressed:
                    break
            if not running:
                break
            await asyncio.wait(running.values(), return_when=asyncio.FIRST_COMPLETED)
            for finished in [task for task in running.values() if task.done()]:
                finished.result()  # surface unexpected crashes loudly
            running = {tid: task for tid, task in running.items() if not task.done()}

        runs_report = tuple(
            TaskRun(
                task_id=rec.task.id,
                title=rec.task.title,
                assignee=rec.task.assignee,
                state=self._state.state_of(rec.task.id) or QUEUED,
                attempts=rec.attempts,
                result=rec.result,
                error=rec.error,
            )
            for rec in runs.values()
        )
        return ScheduleRunReport(
            contract_path=CONTRACT_PATH,
            max_concurrency=self._max_concurrency,
            max_attempts=self._max_attempts,
            max_parallel_observed=max_parallel,
            tasks=runs_report,
            transitions=self._state.transitions,
        )
