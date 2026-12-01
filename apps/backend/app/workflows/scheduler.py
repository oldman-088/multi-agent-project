"""Bounded parallel workflow scheduling: dispatch, retries, replans, hard limits.

Implements the workforce-engine contract from docs/SPEC.md (Phase 3): "runs
independent tasks concurrently within limits, retries failed tasks, replans on
repeated failure, and aggregates results.  Hard caps on workers, concurrency,
time and steps."

Guarantees enforced at run time (tested in ``apps/backend/tests``):

- at most ``limits.max_workers`` worker slots exist and at most
  ``limits.max_concurrency`` attempts run at the same time;
- a task runs on a worker that holds the required role and capabilities
  (docs/SPEC.md Phase 3: "assigns workers by role and capability");
- no more than ``limits.max_tasks`` tasks ever exist (replans included);
- no new attempt is dispatched after ``limits.max_seconds`` (in-flight
  attempts are drained — Python threads cannot be killed);
- every dispatched attempt and every replan consumes one step; the run stops
  at ``limits.max_steps``;
- a task is retried per the :class:`~app.workflows.limits.RetryPolicy`, then
  fails permanently; on permanent failure the plan is replanned (replacement
  tasks, dependents rewired) while the **replan budget**
  (``limits.max_replans``) lasts.  When the budget is spent the task is
  *parked*: the run continues with every other task and the parked task is
  listed in ``RunReport.parked`` (docs/SPEC.md §14.4).
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field, replace
from typing import Any

from .circuit import CircuitBreaker
from .claims import Claim
from .contracts import ContractWarning, contract_warnings
from .dag import TaskSpec, dependency_map, validate_dag
from .errors import DAGValidationError, LimitExceededError
from .limits import HardLimits, RetryPolicy
from .status import RunStatus, TaskStatus
from .store import TaskStore
from .workers import WorkerSpec

Executor = Callable[[TaskSpec], Any]
ReplanFn = Callable[["ReplanContext"], Sequence[TaskSpec]]


@dataclass(frozen=True, slots=True)
class TaskOutcome:
    """Terminal result of one task."""

    task_id: str
    status: TaskStatus
    attempts: int
    result: Any = None
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ReplanContext:
    """Handed to the replan callback after a task failed permanently."""

    failed_task: TaskSpec
    attempts: int
    error: str | None
    outcomes: Mapping[str, TaskOutcome]


@dataclass(frozen=True, slots=True)
class RunReport:
    """Aggregated result of one workflow run.

    Attributes:
        status: The verdict of the run.
        outcomes: Every task of the plan with its terminal state.
        steps_used: Dispatched attempts plus replans.
        replans: How often the replan callback was invoked.
        elapsed_seconds: Wall-clock duration of the run.
        parked: Tasks that were parked because the replan budget was spent
            (task id -> reason).
        warnings: Non-fatal plan warnings (e.g. a missing shared contract).
    """

    status: RunStatus
    outcomes: Mapping[str, TaskOutcome]
    steps_used: int
    replans: int
    elapsed_seconds: float
    parked: Mapping[str, str] = field(default_factory=dict)
    warnings: tuple[ContractWarning, ...] = ()

    def outcome(self, task_id: str) -> TaskOutcome:
        """The outcome of one task (KeyError when the task is unknown)."""
        return self.outcomes[task_id]

    @property
    def succeeded(self) -> bool:
        """True only when the run completed without an unrecovered failure."""
        return self.status is RunStatus.COMPLETED


@dataclass(frozen=True, slots=True)
class _InFlight:
    spec: TaskSpec
    worker_id: str
    attempt: int
    claim: Claim | None


@dataclass(slots=True)
class _WorkerState:
    """Mutable bookkeeping for one worker slot."""

    spec: WorkerSpec
    attempts: int = 0
    busy: bool = False

    @property
    def exhausted(self) -> bool:
        """Whether the worker used up its own attempt budget."""
        return self.spec.max_attempts is not None and self.attempts >= self.spec.max_attempts


def effective_max_attempts(spec: TaskSpec, retry: RetryPolicy) -> int:
    """Per-task attempt cap, falling back to the run's retry policy."""
    return spec.max_attempts if spec.max_attempts is not None else retry.max_attempts


def _build_roster(
    workers: Sequence[WorkerSpec] | None,
    worker_ids: Sequence[str] | None,
    limits: HardLimits,
) -> list[WorkerSpec]:
    """Normalize the roster and apply the hard worker cap."""
    if workers is not None and worker_ids is not None:
        raise ValueError("pass either workers or worker_ids, not both")
    if workers is not None:
        roster = list(workers)
    elif worker_ids is not None:
        roster = [WorkerSpec(worker_id=worker_id) for worker_id in worker_ids]
    else:
        roster = [WorkerSpec(worker_id=f"worker-{index}") for index in range(limits.max_workers)]
    if not roster:
        raise ValueError("the worker roster must not be empty")
    seen: set[str] = set()
    for worker in roster:
        if worker.worker_id in seen:
            raise ValueError(f"duplicate worker id: {worker.worker_id!r}")
        seen.add(worker.worker_id)
    return roster[: limits.max_workers]  # hard cap on workers


def run_workflow(
    tasks: Sequence[TaskSpec],
    execute: Executor,
    *,
    limits: HardLimits | None = None,
    retry: RetryPolicy | None = None,
    replan: ReplanFn | None = None,
    store: TaskStore | None = None,
    circuit_breaker: CircuitBreaker | None = None,
    circuit_breakers: Mapping[str, CircuitBreaker] | None = None,
    workers: Sequence[WorkerSpec] | None = None,
    worker_ids: Sequence[str] | None = None,
    on_assign: Callable[[TaskSpec, str], None] | None = None,
    workflow_id: str = "workflow",
    clock: Callable[[], float] = time.monotonic,
    sleeper: Callable[[float], None] = time.sleep,
) -> RunReport:
    """Run a task DAG to completion under hard limits.

    Args:
        tasks: The plan; dependency cycles and duplicate ids are rejected.
        execute: Runs one task; exceptions count as failed attempts.
        limits: Hard caps (workers, concurrency, tasks, seconds, steps, replans).
        retry: Retry policy for failed attempts.
        replan: Called after a task fails permanently; returns replacement
            tasks.  Dependents of the failed task are rewired onto the
            replacements.  Every invocation consumes one step and one unit of
            the replan budget, and may not push the plan past
            ``limits.max_tasks``.
        store: Optional durable store; when given, every dispatch goes through
            an atomic claim and outcomes are persisted.
        circuit_breaker: Breaker wrapping every execution (per-kind overrides
            via ``circuit_breakers``).
        workers: The roster (roles and capabilities).  Mutually exclusive with
            ``worker_ids``.
        worker_ids: Worker slot names; truncated to ``limits.max_workers``.
        on_assign: Optional hook called with the task and the worker id every
            time a task is dispatched (observability for the platform layer).
        workflow_id: Identifies the run inside ``store``.
        clock: Monotonic time source (injectable for tests).
        sleeper: Backoff sleep (injectable for tests).

    Returns:
        A :class:`RunReport` aggregating every task outcome.

    Raises:
        LimitExceededError: The plan (not a replan) exceeds ``limits.max_tasks``.
        DAGValidationError: The plan is not a valid DAG.
        ValueError: Empty roster or an invalid argument.
    """
    limits = limits or HardLimits()
    retry = retry or RetryPolicy()
    specs_list = list(tasks)
    if len(specs_list) > limits.max_tasks:
        raise LimitExceededError("max_tasks", len(specs_list), limits.max_tasks)

    graph: dict[str, tuple[str, ...]] = dependency_map(specs_list)
    validate_dag(graph)
    specs: dict[str, TaskSpec] = {spec.task_id: spec for spec in specs_list}
    warnings = contract_warnings(specs_list)

    roster = _build_roster(workers, worker_ids, limits)
    worker_states = [_WorkerState(spec=worker) for worker in roster]
    max_concurrent = max(1, min(len(roster), limits.concurrency))

    outcomes: dict[str, TaskOutcome] = {}
    attempts: dict[str, int] = {}
    recovered_from: dict[str, tuple[str, ...]] = {}
    in_flight: dict[Future[tuple[bool, object]], _InFlight] = {}
    steps_used = 0
    replans = 0
    timed_out = False
    steps_exhausted = False
    parked: dict[str, str] = {}

    def max_attempts_of(spec: TaskSpec) -> int:
        return effective_max_attempts(spec, retry)

    def breaker_for(spec: TaskSpec) -> CircuitBreaker | None:
        if circuit_breakers is not None and spec.kind in circuit_breakers:
            return circuit_breakers[spec.kind]
        return circuit_breaker

    def attempt(spec: TaskSpec, attempt_no: int) -> tuple[bool, object]:
        breaker = breaker_for(spec)

        def run() -> Any:
            return execute(spec)

        try:
            result = breaker.call(run) if breaker is not None else run()
        except Exception as exc:  # noqa: BLE001 - failure is data, not control flow
            delay = retry.delay_before_retry(attempt_no)
            if attempt_no < max_attempts_of(spec) and delay > 0:
                sleeper(delay)  # backoff before the retry becomes dispatchable
            return (False, f"{type(exc).__name__}: {exc}")
        return (True, result)

    def park(task_id: str, reason: str) -> None:
        """Park a task: the run continues, the task is listed in the report."""
        parked[task_id] = reason

    def prune_blocked() -> bool:
        """Cancel every task whose dependencies cannot succeed any more.

        Runs to a fixed point (one cancellation can block its own dependents),
        so a whole dead subtree is cancelled in one call.  Returns whether
        anything changed.
        """
        changed = False
        for task_id in sorted(specs):
            if task_id in outcomes or any(
                record.spec.task_id == task_id for record in in_flight.values()
            ):
                continue
            for dep in graph[task_id]:
                outcome = outcomes.get(dep)
                if outcome is not None and outcome.status is not TaskStatus.SUCCEEDED:
                    outcomes[task_id] = TaskOutcome(
                        task_id=task_id,
                        status=TaskStatus.CANCELLED,
                        attempts=attempts.get(task_id, 0),
                        error=f"dependency {dep!r} did not succeed",
                    )
                    if store is not None:
                        store.cancel(task_id, f"dependency {dep!r} did not succeed")
                    changed = True
                    break
        return changed

    def ready_now() -> list[str]:
        active = {record.spec.task_id for record in in_flight.values()}
        return [
            task_id
            for task_id in sorted(specs)
            if task_id not in outcomes
            and task_id not in active
            and all(
                dep in outcomes and outcomes[dep].status is TaskStatus.SUCCEEDED
                for dep in graph[task_id]
            )
        ]

    def assign(spec: TaskSpec) -> tuple[_WorkerState | None, str | None]:
        """Pick a worker for ``spec``.

        Returns:
            ``(worker, None)`` when a worker was found, ``(None, reason)``
            when the task can never run (nobody in the roster qualifies or
            every candidate used up its attempt budget) and ``(None, None)``
            when every candidate is merely busy right now.
        """
        eligible = [state for state in worker_states if state.spec.matches(spec)]
        if not eligible:
            return None, (
                "no worker in the roster satisfies the task requirements "
                f"(roles={list(spec.required_roles)}, "
                f"capabilities={list(spec.required_capabilities)})"
            )
        free = [state for state in eligible if not state.busy and not state.exhausted]
        if free:
            return free[0], None
        if all(state.exhausted for state in eligible):
            return None, "no worker with a remaining attempt budget"
        return None, None

    def apply_replacements(failed: TaskSpec, replacements: Sequence[TaskSpec]) -> None:
        new_total = len(specs) + len(replacements)
        if new_total > limits.max_tasks:
            raise LimitExceededError("max_tasks", new_total, limits.max_tasks)
        seen: set[str] = set()
        for replacement in replacements:
            if not isinstance(replacement, TaskSpec):
                raise DAGValidationError(
                    f"replan must return TaskSpec instances, got {type(replacement).__name__}"
                )
            if replacement.task_id in specs or replacement.task_id in seen:
                raise DAGValidationError(
                    f"replan produced duplicate task id {replacement.task_id!r}"
                )
            if failed.task_id in replacement.depends_on:
                raise DAGValidationError(
                    f"replacement task {replacement.task_id!r} may not depend on the failed task"
                )
            seen.add(replacement.task_id)
        # Build the rewired plan in a copy and validate it BEFORE the live
        # state is touched, so a rejected replan cannot corrupt the run.
        candidate_specs = dict(specs)
        candidate_graph = dict(graph)
        for task_id, spec in specs.items():
            if task_id in outcomes or failed.task_id not in spec.depends_on:
                continue
            rewired = tuple(d for d in spec.depends_on if d != failed.task_id) + tuple(
                replacement.task_id for replacement in replacements
            )
            candidate_specs[task_id] = replace(spec, depends_on=rewired)
            candidate_graph[task_id] = rewired
        for replacement in replacements:
            candidate_specs[replacement.task_id] = replacement
            candidate_graph[replacement.task_id] = tuple(replacement.depends_on)
        validate_dag(candidate_graph)  # a bad replan raises before it is applied
        specs.update(candidate_specs)
        graph.update(candidate_graph)
        recovered_from[failed.task_id] = tuple(r.task_id for r in replacements)
        for replacement in replacements:
            attempts.setdefault(replacement.task_id, 0)
        if store is not None:
            store.register(
                [
                    replace(replacement, max_attempts=max_attempts_of(replacement))
                    for replacement in replacements
                ]
            )

    def handle_permanent_failure(spec: TaskSpec, error: str) -> None:
        nonlocal replans, steps_used
        if replan is None:
            park(spec.task_id, "no replan strategy was provided")
            return
        if replans >= limits.max_replans:
            park(
                spec.task_id,
                f"replan budget exhausted after {replans} replan(s)",
            )
            return
        if steps_used >= limits.max_steps:
            park(spec.task_id, "step limit reached before the replan could run")
            return
        steps_used += 1
        replans += 1
        context = ReplanContext(
            failed_task=spec,
            attempts=attempts.get(spec.task_id, 0),
            error=error,
            outcomes=dict(outcomes),
        )
        try:
            replacements = tuple(replan(context))
        except Exception as exc:  # noqa: BLE001 - a broken strategy must not kill the run
            park(spec.task_id, f"replan raised {type(exc).__name__}: {exc}")
            return
        if not replacements:
            park(spec.task_id, "replan returned no replacement task")
            return
        try:
            apply_replacements(spec, replacements)
        except (DAGValidationError, LimitExceededError) as exc:
            park(spec.task_id, f"replan rejected: {exc}")
            return

    def process(future: Future[tuple[bool, object]]) -> None:
        record = in_flight.pop(future)
        for state in worker_states:
            if state.spec.worker_id == record.worker_id:
                state.busy = False
                break
        ok, payload = future.result()
        task_id = record.spec.task_id
        if ok:
            outcomes[task_id] = TaskOutcome(
                task_id=task_id,
                status=TaskStatus.SUCCEEDED,
                attempts=record.attempt,
                result=payload,
            )
            if store is not None and record.claim is not None:
                store.succeed(record.claim, payload)
            return
        error = str(payload)
        if record.attempt < max_attempts_of(record.spec):
            if store is not None and record.claim is not None:
                store.fail(record.claim, error, requeue=True)
            return  # the task becomes ready again for a retry
        outcomes[task_id] = TaskOutcome(
            task_id=task_id,
            status=TaskStatus.FAILED,
            attempts=record.attempt,
            error=error,
        )
        if store is not None and record.claim is not None:
            store.fail(record.claim, error, requeue=False)
        handle_permanent_failure(record.spec, error)

    start = clock()
    deadline = start + limits.max_seconds
    pool = ThreadPoolExecutor(max_workers=max_concurrent, thread_name_prefix="workflow")
    try:
        if store is not None:
            store.register(
                [replace(spec, max_attempts=max_attempts_of(spec)) for spec in specs_list]
            )
        while True:
            while prune_blocked():
                pass
            queue = ready_now()
            for task_id in queue:
                if len(in_flight) >= max_concurrent:
                    break
                if steps_used >= limits.max_steps or clock() >= deadline:
                    break
                spec = specs[task_id]
                worker, reason = assign(spec)
                if worker is None:
                    if reason is None:
                        continue  # every candidate is busy: try again after a completion
                    outcomes[task_id] = TaskOutcome(
                        task_id=task_id,
                        status=TaskStatus.CANCELLED,
                        attempts=attempts.get(task_id, 0),
                        error=reason,
                    )
                    if store is not None:
                        store.cancel(task_id, reason)
                    continue
                worker_id = worker.spec.worker_id
                claim = store.claim(task_id, worker_id) if store is not None else None
                if store is not None and claim is None:
                    outcomes[task_id] = TaskOutcome(
                        task_id=task_id,
                        status=TaskStatus.CANCELLED,
                        attempts=attempts.get(task_id, 0),
                        error="task could not be claimed (taken elsewhere or out of attempts)",
                    )
                    continue
                steps_used += 1
                attempt_no = attempts.get(task_id, 0) + 1
                attempts[task_id] = attempt_no
                worker.attempts += 1
                worker.busy = True
                if on_assign is not None:
                    on_assign(spec, worker_id)
                if store is not None and claim is not None:
                    store.start(claim)
                future = pool.submit(attempt, spec, attempt_no)
                in_flight[future] = _InFlight(spec, worker_id, attempt_no, claim)

            if in_flight:
                timeout = None if timed_out else max(0.0, deadline - clock())
                done, _ = wait(set(in_flight), return_when=FIRST_COMPLETED, timeout=timeout)
                if not done:
                    timed_out = True  # deadline reached with attempts still running
                    continue  # drain in-flight attempts without a timeout
                for future in done:
                    process(future)
                continue

            if not any(task_id not in outcomes for task_id in specs):
                break  # everything finished
            if clock() >= deadline:
                timed_out = True
                break
            if steps_used >= limits.max_steps:
                steps_exhausted = True
                break
            # Safety net (unreachable for a valid DAG): no work running or
            # ready, yet tasks remain — cancel them so every task has an outcome.
            break
    finally:
        pool.shutdown(wait=True)

    if timed_out:
        reason = "time limit exceeded"
    elif steps_exhausted:
        reason = "step limit reached"
    else:
        reason = "run stopped"
    for task_id in sorted(specs):
        if task_id not in outcomes and not any(
            record.spec.task_id == task_id for record in in_flight.values()
        ):
            outcomes[task_id] = TaskOutcome(
                task_id=task_id,
                status=TaskStatus.CANCELLED,
                attempts=attempts.get(task_id, 0),
                error=reason,
            )
            if store is not None:
                store.cancel(task_id, reason)

    if timed_out:
        status = RunStatus.TIMED_OUT
    elif steps_exhausted:
        status = RunStatus.STEP_LIMIT_REACHED
    else:

        def recovered(task_id: str) -> bool:
            """A failure is recovered when its replacements all succeeded,
            possibly through a chain of replans (a -> a2 -> a3)."""
            replacement_ids = recovered_from.get(task_id, ())
            if not replacement_ids:
                return False
            for replacement_id in replacement_ids:
                outcome = outcomes.get(replacement_id)
                if outcome is None:
                    return False
                if outcome.status is TaskStatus.FAILED and recovered(replacement_id):
                    continue
                if outcome.status is not TaskStatus.SUCCEEDED:
                    return False
            return True

        status = RunStatus.COMPLETED
        for task_id, outcome in outcomes.items():
            if outcome.status is TaskStatus.SUCCEEDED or (
                outcome.status is TaskStatus.FAILED and recovered(task_id)
            ):
                continue
            status = RunStatus.FAILED
            break

    return RunReport(
        status=status,
        outcomes=dict(outcomes),
        steps_used=steps_used,
        replans=replans,
        elapsed_seconds=clock() - start,
        parked=dict(sorted(parked.items())),
        warnings=warnings,
    )
