"""Task-register scheduler: dispatches the ready tasks of the shared contract.

The scheduler reads the project's task register from the one shared task-manifest
contract at exactly ``docs/ORCHESTRATION.md`` (:data:`orchestrator.manifest.CONTRACT_PATH`),
resolves each task's dependencies, and starts every task whose dependencies are
complete immediately — concurrently, never exceeding a configured maximum — while
recording every state change in :mod:`orchestrator.state`.

What the contract requires, and how it is implemented here:

* **Register source.** The register is read from ``docs/ORCHESTRATION.md`` only
  (never from a second file): :func:`read_register` takes the contract's full
  register snapshot (§5.1 of the contract) and validates it with the reference
  reader :func:`orchestrator.manifest.parse_manifest`, so the scheduler and the
  execution tasks always agree on the same schema. When the contract carries no
  full snapshot, the ready-only example (§5.2) is used.
* **Dependency resolution.** A `ready` task (contract §3; runtime state
  ``queued``) is dispatched only when *every* id in its ``dependencies`` has
  completed (``done``) — either already terminal in the register or completed by
  this run. A task that waits is never started early; if a dependency fails
  terminally, its dependents are recorded as failed instead of being started.
  `blocked` and `in_progress` tasks are not dispatched (contract §3), and neither
  is anything not `ready`.
* **Parallel dispatch.** All dispatchable tasks are started at once, and a freed
  slot is refilled the moment a task finishes — so independent tasks overlap and
  :attr:`SchedulerReport.max_parallel_observed` never exceeds ``max_concurrency``.
* **Bounded self-retry.** A failed task is re-queued and retried automatically up
  to ``max_retries`` times (``max_retries=1`` means at most two attempts in
  total); after that it stays `failed` and is not retried again. Retries are
  finite by construction: the count is per task and checked before each retry.
* **State recording.** Every transition (queued → running → done/failed, and
  failed → queued on a retry) is recorded by :class:`orchestrator.state.StateStore`
  with its timestamps, attempt number and reason.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from orchestrator.manifest import (
    CONTRACT_PATH,
    ManifestError,
    Task,
    parse_manifest,
)
from orchestrator.state import StateStore, TaskState

#: An executor runs one task attempt. It raises to report failure; returning
#: normally means the attempt succeeded.
Executor = Callable[[Task, int], Awaitable[None]]

#: Longest error text recorded for a failed attempt.
_MAX_ERROR_CHARS = 500


class SchedulerError(ValueError):
    """Raised when the scheduler cannot start a run (bad config or register)."""


# ---------------------------------------------------------------------------
# Contract register reading
# ---------------------------------------------------------------------------


def json_blocks(text: str) -> list[str]:
    """Return the content of every fenced ```json block of a markdown document."""
    blocks: list[str] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        if lines[index].strip() == "```json":
            index += 1
            start = index
            while index < len(lines) and lines[index].strip() != "```":
                index += 1
            blocks.append("\n".join(lines[start:index]))
        index += 1
    return blocks


def _manifest_blocks(document_text: str) -> list[list[Task]]:
    """Parse and validate every manifest-shaped JSON example of the contract."""
    manifests: list[list[Task]] = []
    for block in json_blocks(document_text):
        try:
            document = json.loads(block)
        except json.JSONDecodeError:
            continue
        if not isinstance(document, dict) or set(document) != {"tasks"}:
            continue
        try:
            manifests.append(parse_manifest(document))
        except ManifestError:
            # A non-manifest example in the contract, not the register.
            continue
    return manifests


def read_register(contract_path: str | Path | None = None) -> list[Task]:
    """Read and validate the task register embedded in ``docs/ORCHESTRATION.md``.

    ``contract_path`` defaults to the shared contract and must name it exactly;
    the contract is the only task-manifest source of truth in this project.
    The full register snapshot (§5.1 — the one whose tasks are not all `ready`,
    so it also carries `done`/`in_progress` dependencies) is preferred; the
    ready-only example (§5.2) is used when the contract has no full snapshot.
    """
    path = Path(contract_path) if contract_path is not None else Path(CONTRACT_PATH)
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SchedulerError(f"cannot read the task register {path}: {exc}") from exc

    manifests = _manifest_blocks(text)
    if not manifests:
        raise SchedulerError(f"{path} contains no valid task register (see its §5 examples)")

    full_snapshots = [tasks for tasks in manifests if any(task.status != "ready" for task in tasks)]
    if len(full_snapshots) > 1:
        raise SchedulerError(
            f"{path} contains {len(full_snapshots)} full register snapshots; "
            "the contract must carry exactly one"
        )
    if full_snapshots:
        return full_snapshots[0]
    ready_snapshots = [tasks for tasks in manifests if tasks]
    if not ready_snapshots:
        raise SchedulerError(f"{path} contains no non-empty task register")
    return ready_snapshots[0]


def load_ready_tasks(contract_path: str | Path | None = None) -> list[Task]:
    """Return only the `ready` tasks of the contract's register."""
    return [task for task in read_register(contract_path) if task.status == "ready"]


# ---------------------------------------------------------------------------
# Report types
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TaskOutcome:
    """Final outcome of one registered task in a scheduler run."""

    task_id: str
    assignee: str
    register_status: str
    state: TaskState
    attempts: int
    error: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.task_id,
            "assignee": self.assignee,
            "register_status": self.register_status,
            "state": self.state.value,
            "attempts": self.attempts,
            "error": self.error,
        }


@dataclass
class SchedulerReport:
    """What one :class:`Scheduler` run did."""

    contract_path: str
    max_concurrency: int
    max_parallel_observed: int
    outcomes: dict[str, TaskOutcome]
    started_order: list[str] = field(default_factory=list)
    waiting_on_dependencies: list[str] = field(default_factory=list)

    @property
    def done_ids(self) -> list[str]:
        return sorted(tid for tid, out in self.outcomes.items() if out.state is TaskState.DONE)

    @property
    def failed_ids(self) -> list[str]:
        return sorted(tid for tid, out in self.outcomes.items() if out.state is TaskState.FAILED)

    @property
    def counts(self) -> dict[str, int]:
        counts = {state.value: 0 for state in TaskState}
        for outcome in self.outcomes.values():
            counts[outcome.state.value] += 1
        return counts

    def to_dict(self) -> dict[str, Any]:
        return {
            "contract_path": self.contract_path,
            "max_concurrency": self.max_concurrency,
            "max_parallel_observed": self.max_parallel_observed,
            "counts": self.counts,
            "started_order": list(self.started_order),
            "waiting_on_dependencies": list(self.waiting_on_dependencies),
            "tasks": {tid: outcome.to_dict() for tid, outcome in self.outcomes.items()},
        }


async def _default_executor(task: Task, attempt: int) -> None:
    """Do nothing, successfully: the default executor used when none is supplied."""
    _ = (task, attempt)
    await asyncio.sleep(0)


def _initial_state_for(register_status: str) -> TaskState:
    """Map a contract status onto the runtime state a task is registered in."""
    if register_status == "done":
        return TaskState.DONE
    if register_status == "failed":
        return TaskState.FAILED
    # `ready`, `in_progress` and `blocked` are not terminal: they are recorded as
    # queued. Only `ready` tasks are ever dispatched (contract §3).
    return TaskState.QUEUED


# ---------------------------------------------------------------------------
# Scheduler
# ---------------------------------------------------------------------------


class Scheduler:
    """Dispatches the register's ready tasks with bounded concurrency and retries."""

    def __init__(
        self,
        *,
        executor: Executor | None = None,
        max_concurrency: int = 4,
        max_retries: int = 1,
        retry_delay: float = 0.0,
        store: StateStore | None = None,
    ) -> None:
        if not isinstance(max_concurrency, int) or isinstance(max_concurrency, bool):
            raise SchedulerError("max_concurrency: must be an integer")
        if max_concurrency < 1:
            raise SchedulerError(f"max_concurrency: must be at least 1, got {max_concurrency}")
        if not isinstance(max_retries, int) or isinstance(max_retries, bool):
            raise SchedulerError("max_retries: must be an integer")
        if max_retries < 0:
            raise SchedulerError(f"max_retries: must not be negative, got {max_retries}")
        if retry_delay < 0:
            raise SchedulerError(f"retry_delay: must not be negative, got {retry_delay}")

        self._executor: Executor = executor or _default_executor
        self._max_concurrency = max_concurrency
        self._max_retries = max_retries
        self._retry_delay = float(retry_delay)
        self.store = store if store is not None else StateStore()
        self._max_attempts = max_retries + 1

    @property
    def max_concurrency(self) -> int:
        return self._max_concurrency

    @property
    def max_retries(self) -> int:
        return self._max_retries

    @property
    def max_attempts(self) -> int:
        """Total attempts allowed per task (the first one plus the retries)."""
        return self._max_attempts

    async def run(
        self,
        tasks: Sequence[Task] | None = None,
        *,
        contract_path: str | Path | None = None,
    ) -> SchedulerReport:
        """Dispatch the tasks and return the recorded outcome of every one.

        ``tasks`` defaults to the register read from ``docs/ORCHESTRATION.md``.
        """
        register = list(tasks) if tasks is not None else read_register(contract_path)
        if not register:
            raise SchedulerError("the task register is empty; nothing to schedule")

        by_id: dict[str, Task] = {task.id: task for task in register}
        store = self.store
        for task in register:
            store.register(task.id, initial_state=_initial_state_for(task.status))

        # Only `ready` tasks are candidates for dispatch (contract §3).
        candidates: dict[str, Task] = {task.id: task for task in register if task.status == "ready"}
        not_before: dict[str, float] = {}
        started_order: list[str] = []
        errors: dict[str, str] = {}
        inflight: dict[asyncio.Task[None], str] = {}
        max_parallel_observed = 0

        def deps_satisfied(task: Task) -> bool:
            return all(store.state_of(dep) is TaskState.DONE for dep in task.dependencies)

        def failed_dependency(task: Task) -> str | None:
            for dep in task.dependencies:
                if store.state_of(dep) is TaskState.FAILED:
                    return dep
            return None

        async def run_one(task: Task) -> None:
            store.transition(task.id, TaskState.RUNNING, reason="dispatched")
            attempt = store.record(task.id).attempts
            try:
                await self._executor(task, attempt)
            except asyncio.CancelledError:
                store.transition(task.id, TaskState.FAILED, reason="cancelled")
                raise
            except Exception as exc:  # noqa: BLE001 - the executor is untrusted input
                message = f"{type(exc).__name__}: {exc}".strip()[:_MAX_ERROR_CHARS]
                store.transition(task.id, TaskState.FAILED, reason=message)
                errors[task.id] = message
                if attempt < self._max_attempts:
                    store.transition(
                        task.id,
                        TaskState.QUEUED,
                        reason=f"retry {attempt}/{self._max_retries} after failure",
                    )
                    # Re-arm the task so the dispatch loop starts it again once
                    # its retry delay has elapsed. The attempt budget above is
                    # what bounds this: after `max_attempts` no re-queue happens.
                    if self._retry_delay:
                        not_before[task.id] = time.monotonic() + self._retry_delay
                    candidates[task.id] = task
                return
            store.transition(task.id, TaskState.DONE, reason="executor succeeded")
            errors.pop(task.id, None)

        try:
            while True:
                # 1. Fail dependents of a terminally failed dependency; never start them.
                for task_id in list(candidates):
                    culprit = failed_dependency(by_id[task_id])
                    if culprit is None:
                        continue
                    reason = f"dependency {culprit} failed"
                    error = errors.get(culprit, reason)
                    store.transition(task_id, TaskState.FAILED, reason=reason)
                    errors[task_id] = f"{reason}: {error}"[:_MAX_ERROR_CHARS]
                    del candidates[task_id]

                # 2. Fill every free slot immediately with a dispatchable task.
                now = time.monotonic()
                for task_id in list(candidates):
                    if len(inflight) >= self._max_concurrency:
                        break
                    task = by_id[task_id]
                    if not deps_satisfied(task):
                        continue
                    if not_before.get(task_id, 0.0) > now:
                        continue
                    not_before.pop(task_id, None)
                    del candidates[task_id]
                    started_order.append(task_id)
                    inflight[asyncio.create_task(run_one(task))] = task_id
                    max_parallel_observed = max(max_parallel_observed, len(inflight))

                if not inflight:
                    # Nothing running: either every task is settled, or the rest
                    # wait on dependencies that will never complete here.
                    pending_retry = [not_before[tid] for tid in candidates if tid in not_before]
                    if pending_retry:
                        await asyncio.sleep(max(0.0, min(pending_retry) - time.monotonic()))
                        continue
                    break

                finished, _ = await asyncio.wait(set(inflight), return_when=asyncio.FIRST_COMPLETED)
                for done_task in finished:
                    inflight.pop(done_task, None)
                    done_task.result()
        except asyncio.CancelledError:
            pending = list(inflight)
            for running_task in pending:
                running_task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            raise

        waiting = sorted(tid for tid in candidates if store.state_of(tid) is TaskState.QUEUED)
        outcomes: dict[str, TaskOutcome] = {}
        for task in register:
            record = store.record(task.id)
            outcomes[task.id] = TaskOutcome(
                task_id=task.id,
                assignee=task.assignee,
                register_status=task.status,
                state=record.state,
                attempts=record.attempts,
                error=errors.get(task.id),
            )

        return SchedulerReport(
            contract_path=(str(contract_path) if contract_path is not None else CONTRACT_PATH),
            max_concurrency=self._max_concurrency,
            max_parallel_observed=max_parallel_observed,
            outcomes=outcomes,
            started_order=started_order,
            waiting_on_dependencies=waiting,
        )


async def run_scheduler(
    tasks: Sequence[Task] | None = None,
    *,
    executor: Executor | None = None,
    max_concurrency: int = 4,
    max_retries: int = 1,
    retry_delay: float = 0.0,
    store: StateStore | None = None,
    contract_path: str | Path | None = None,
) -> SchedulerReport:
    """One-shot helper: build a :class:`Scheduler`, run it, return its report."""
    scheduler = Scheduler(
        executor=executor,
        max_concurrency=max_concurrency,
        max_retries=max_retries,
        retry_delay=retry_delay,
        store=store,
    )
    return await scheduler.run(tasks, contract_path=contract_path)


__all__ = [
    "CONTRACT_PATH",
    "Executor",
    "Scheduler",
    "SchedulerError",
    "SchedulerReport",
    "TaskOutcome",
    "json_blocks",
    "load_ready_tasks",
    "read_register",
    "run_scheduler",
]
