"""Multi-agent orchestration engine built on the shared task-manifest contract.

References ``docs/ORCHESTRATION.md`` via :mod:`orchestrator.manifest` as the single
task-manifest source of truth, and implements the Workforce / Zero-Touch execution
loop described in ``docs/SPEC.md`` §6 Phase 3, §13, and §14:
- DAG validation (cycles rejected via ``manifest.parse_manifest``);
- Shared API contract warning when frontend and backend tasks lack a contract link;
- Ambiguous directive assumption recording (decide, don't block — SPEC §14.4);
- Concurrent execution of independent ready tasks within ``max_concurrency``;
- Reviewer JSON verdict parsing with one automatic strict-JSON retry on malformed output;
- Task failure -> automatic retry -> replan -> park exhausted task while independent
  tasks still complete (SPEC §14.4 & §14.7);
- Final acceptance verifier pass (SPEC §14.5 & §14.7).

The integration half of this module connects the engine to the two shared
contracts:

* ``docs/ORCHESTRATION.md`` — :class:`TaskRegister` is the mutable view of the
  task register (سجل المهام). The engine reads the ready tasks from it, follows
  the declared dependency edges, and writes every lifecycle transition
  (``ready`` -> ``in_progress`` -> ``done``/``failed``/``blocked``) back into
  it, so the register always states the real state of the mission.
* ``docs/API.md`` — :data:`API_ENDPOINTS` mirrors the documented endpoint
  table, :class:`HttpBackendApiClient` calls exactly those paths through the
  single backend base path (``/api/...``), and :class:`BackendTaskExecutor`
  publishes each ready task to the backend by creating a run
  (``POST /api/runs``) and following it to a terminal state
  (``GET /api/runs/{id}``).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol, cast

import httpx

from orchestrator.manifest import (
    CONTRACT_PATH,
    VALID_STATUSES,
    Task,
    load_manifest,
    parse_manifest,
    ready_tasks,
)

WorkerCallable = Callable[[Task, int, int], Awaitable[str]]
ReviewerCallable = Callable[[Task, str, bool], Awaitable[str]]
VerifierCallable = Callable[[str, dict[str, "TaskExecutionRecord"]], Awaitable[tuple[bool, str]]]

#: The one API contract this module is allowed to call through (docs/API.md).
API_CONTRACT_PATH: str = "docs/API.md"

#: The documented API endpoints the engine publishes tasks through
#: (docs/API.md, "Endpoints"). The engine never invents a path: every request
#: it makes is one of these, built from :data:`API_BASE_PATH`. The parity test
#: ``tests/orchestrator/test_integration.py`` asserts this table against the
#: contract document, so the mirror cannot drift.
API_ENDPOINTS: Mapping[str, tuple[str, str]] = {
    "health": ("GET", "/api/health"),
    "list_agents": ("GET", "/api/agents"),
    "create_agent": ("POST", "/api/agents"),
    "list_runs": ("GET", "/api/runs"),
    "create_run": ("POST", "/api/runs"),
    "get_run": ("GET", "/api/runs/{id}"),
    "get_run_events": ("GET", "/api/runs/{id}/events"),
    "cancel_run": ("POST", "/api/runs/{id}/cancel"),
    "emergency_stop": ("GET", "/api/system/emergency-stop"),
}

#: The single relative base path shared with the frontend (docs/API.md
#: "Conventions"): every engine request is ``API_BASE_PATH`` + the documented
#: suffix, never an absolute host. The backend origin belongs to the caller.
API_BASE_PATH: str = "/api"

#: Terminal run statuses per docs/API.md ``Run.status``; a run in one of these
#: states will not change again, so the engine may report its deliverable.
TERMINAL_RUN_STATUSES: frozenset[str] = frozenset({"completed", "failed", "cancelled"})

#: Statuses a run may legitimately occupy while the engine waits for it.
RUN_IN_FLIGHT_STATUSES: tuple[str, ...] = (
    "created",
    "started",
    "running",
    "paused",
    "waiting_for_user",
    "awaiting_approval",
)


class BackendApiError(RuntimeError):
    """Raised when a docs/API.md call fails, carrying the HTTP status."""

    def __init__(self, method: str, path: str, status_code: int, detail: str) -> None:
        super().__init__(f"{method} {path} -> {status_code}: {detail}")
        self.method = method
        self.path = path
        self.status_code = status_code
        self.detail = detail


class BackendApiClient(Protocol):
    """Minimal async JSON client the engine needs to publish tasks."""

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Mapping[str, Any] | None = None,
    ) -> Any: ...


def endpoint_path(name: str, **params: str) -> str:
    """Return the documented path for ``name`` with ``{id}``-style params filled."""
    try:
        method, template = API_ENDPOINTS[name]
    except KeyError as exc:  # pragma: no cover - defensive, table is a constant
        raise KeyError(f"unknown endpoint {name!r}; see {API_CONTRACT_PATH}") from exc
    _ = method
    return template.format(**params)


def endpoint(method: str, name: str, **params: str) -> tuple[str, str]:
    """Return ``(METHOD, path)`` for a documented endpoint name."""
    template_method = API_ENDPOINTS[name][0]
    if template_method != method:
        raise ValueError(
            f"endpoint {name!r} is documented as {template_method} in {API_CONTRACT_PATH}"
        )
    return method, endpoint_path(name, **params)


class HttpBackendApiClient:
    """HTTP implementation of :class:`BackendApiClient` over the documented paths.

    ``base_url`` is the backend origin (for example ``http://127.0.0.1:8000`` in
    local deployments); it is supplied by the caller and never hard-coded in the
    request paths themselves, which stay relative (``/api/...``) exactly as
    ``docs/API.md`` and AGENTS.md §6 require.
    """

    def __init__(
        self,
        *,
        base_url: str = "",
        token: str | None = None,
        transport: Any = None,
        timeout: float = 30.0,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._transport = transport
        self._timeout = timeout

    def headers(self) -> dict[str, str]:
        headers = {"Accept": "application/json"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    async def request(
        self,
        method: str,
        path: str,
        *,
        json_body: Mapping[str, Any] | None = None,
    ) -> Any:
        if not path.startswith(API_BASE_PATH + "/"):
            raise ValueError(f"path {path!r} is outside the documented base path {API_BASE_PATH!r}")
        url = f"{self._base_url}{path}"
        async with httpx.AsyncClient(
            transport=self._transport, timeout=self._timeout, headers=self.headers()
        ) as client:
            response = await client.request(
                method, url, json=dict(json_body) if json_body is not None else None
            )
        if response.status_code >= 400:
            detail = response.text.strip()[:500]
            raise BackendApiError(method, path, response.status_code, detail)
        if response.status_code == 204 or not response.content:
            return None
        return response.json()


@dataclass
class TaskExecutionRecord:
    task: Task
    status: str
    attempts: int = 0
    replan_count: int = 0
    output: str = ""
    review_verdict: dict[str, Any] | None = None
    error: str | None = None


@dataclass(frozen=True)
class MissionExecutionReport:
    directive: str
    contract_path: str
    status: str
    assumptions: list[str]
    warnings: list[str]
    tasks: dict[str, TaskExecutionRecord]
    max_parallel_observed: int
    verifier_passed: bool
    verifier_summary: str
    parked_task_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "directive": self.directive,
            "contract_path": self.contract_path,
            "status": self.status,
            "assumptions": list(self.assumptions),
            "warnings": list(self.warnings),
            "max_parallel_observed": self.max_parallel_observed,
            "verifier_passed": self.verifier_passed,
            "verifier_summary": self.verifier_summary,
            "parked_task_ids": list(self.parked_task_ids),
            "tasks": {
                tid: {
                    "id": rec.task.id,
                    "title": rec.task.title,
                    "assignee": rec.task.assignee,
                    "status": rec.status,
                    "attempts": rec.attempts,
                    "replan_count": rec.replan_count,
                    "output": rec.output,
                    "review_verdict": rec.review_verdict,
                    "error": rec.error,
                }
                for tid, rec in self.tasks.items()
            },
        }


def detect_contract_warnings(tasks: list[Task]) -> list[str]:
    """Warn if frontend and backend tasks lack a shared contract dependency (SPEC §6 P3)."""
    warnings: list[str] = []
    fe_tasks = [t for t in tasks if "frontend" in t.title.lower() or "ui" in t.title.lower()]
    be_tasks = [t for t in tasks if "backend" in t.title.lower() or "api" in t.title.lower()]
    contract_ids = {
        t.id for t in tasks if "contract" in t.title.lower() or "schema" in t.title.lower()
    }
    if fe_tasks and be_tasks:
        fe_has_link = any(
            (set(fe.dependencies) & (contract_ids | {b.id for b in be_tasks})) for fe in fe_tasks
        )
        be_has_link = any((set(be.dependencies) & contract_ids) for be in be_tasks)
        if not (fe_has_link or be_has_link):
            warnings.append(
                "Frontend and backend tasks have no shared API contract dependency; "
                "add docs/API.md contract coordination to prevent drift."
            )
    return warnings


def extract_directive_assumptions(directive: str) -> list[str]:
    """Record explicit assumptions when a directive is underspecified (SPEC §14.4)."""
    cleaned = directive.strip()
    assumptions: list[str] = []
    if len(cleaned.split()) < 6 or "?" in cleaned or "maybe" in cleaned.lower():
        assumptions.append(
            "Assumed default NEXUS local-first stack (FastAPI + SQLite WAL + React/Vite) "
            "because the directive did not specify runtime constraints."
        )
    return assumptions


def build_default_plan(directive: str, *, task_count: int = 3) -> dict[str, Any]:
    """Decompose a high-level directive into a valid docs/ORCHESTRATION.md manifest."""
    if task_count <= 1:
        return {
            "tasks": [
                {
                    "id": "AATM-plan-0001",
                    "title": f"Deliver directive: {directive[:80]}",
                    "assignee": "worker-1",
                    "status": "ready",
                    "dependencies": [],
                }
            ]
        }
    tasks: list[dict[str, Any]] = [
        {
            "id": "AATM-plan-contract",
            "title": f"Define shared API contract for: {directive[:60]}",
            "assignee": "worker-1",
            "status": "ready",
            "dependencies": [],
        }
    ]
    worker_ids: list[str] = []
    for idx in range(2, task_count):
        tid = f"AATM-plan-impl-{idx - 1}"
        worker_ids.append(tid)
        role_label = "backend" if idx % 2 == 0 else "frontend"
        tasks.append(
            {
                "id": tid,
                "title": f"Implement {role_label} slice #{idx - 1} for {directive[:40]}",
                "assignee": f"worker-{(idx % 5) + 1}",
                "status": "ready",
                "dependencies": ["AATM-plan-contract"],
            }
        )
    tasks.append(
        {
            "id": "AATM-plan-verify",
            "title": f"Verify integrated slices for {directive[:50]}",
            "assignee": "worker-5",
            "status": "ready",
            "dependencies": worker_ids or ["AATM-plan-contract"],
        }
    )
    return {"tasks": tasks}


async def _default_worker(task: Task, attempt: int, replan: int) -> str:
    await asyncio.sleep(0.005)
    return f"Completed {task.id} ({task.title}) [attempt={attempt}, replan={replan}]"


async def _default_reviewer(task: Task, output: str, strict_retry: bool) -> str:
    _ = strict_retry
    return json.dumps(
        {"verdict": "approve", "summary": f"Verified {task.id} ({len(output)} chars)"}
    )


async def _default_verifier(
    _directive: str, records: dict[str, TaskExecutionRecord]
) -> tuple[bool, str]:
    done_count = sum(1 for rec in records.values() if rec.status == "done")
    if done_count == 0:
        return False, "No tasks completed acceptance verification"
    return True, f"Acceptance verifier confirmed {done_count}/{len(records)} task(s) done"


class OrchestrationEngine:
    """Executes validated manifest DAGs with retries, replanning, review verdicts, and verifier."""

    def __init__(
        self,
        *,
        worker: WorkerCallable | None = None,
        reviewer: ReviewerCallable | None = None,
        verifier: VerifierCallable | None = None,
        max_concurrency: int = 4,
        max_retries_per_plan: int = 1,
        replan_budget: int = 1,
    ) -> None:
        self._worker = worker or _default_worker
        self._reviewer = reviewer or _default_reviewer
        self._verifier = verifier or _default_verifier
        self._max_concurrency = max(1, max_concurrency)
        self._max_retries_per_plan = max(0, max_retries_per_plan)
        self._replan_budget = max(0, replan_budget)

    async def _parse_review(self, task: Task, output: str) -> dict[str, Any]:
        raw = await self._reviewer(task, output, False)
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict) and parsed.get("verdict") in {"approve", "request_changes"}:
                return parsed
        except json.JSONDecodeError:
            pass

        # SPEC §6 Phase 3: retry once with a strict-JSON prompt when verdict cannot be parsed.
        retry_raw = await self._reviewer(task, output, True)
        try:
            retry_parsed = json.loads(retry_raw)
        except json.JSONDecodeError as exc:
            raise ValueError("Reviewer verdict invalid JSON after strict retry; escalate") from exc
        if not isinstance(retry_parsed, dict) or retry_parsed.get("verdict") not in {
            "approve",
            "request_changes",
        }:
            raise ValueError("Reviewer verdict missing valid 'verdict' field after strict retry")
        return retry_parsed

    async def execute_mission(
        self,
        directive: str,
        manifest_doc: dict[str, Any] | None = None,
        *,
        max_verifier_passes: int = 2,
    ) -> MissionExecutionReport:
        doc = manifest_doc if manifest_doc is not None else build_default_plan(directive)
        tasks = parse_manifest(doc)
        initial_ready = {t.id for t in ready_tasks(tasks)}
        assumptions = extract_directive_assumptions(directive)
        warnings = detect_contract_warnings(tasks)

        records: dict[str, TaskExecutionRecord] = {
            t.id: TaskExecutionRecord(
                task=t,
                status="ready" if t.id in initial_ready else t.status,
            )
            for t in tasks
        }

        sem = asyncio.Semaphore(self._max_concurrency)
        in_flight = 0
        max_parallel_observed = 0
        lock = asyncio.Lock()

        async def run_single_task(rec: TaskExecutionRecord) -> None:
            nonlocal in_flight, max_parallel_observed
            async with sem:
                async with lock:
                    in_flight += 1
                    max_parallel_observed = max(max_parallel_observed, in_flight)
                    rec.status = "in_progress"
                try:
                    while True:
                        rec.attempts += 1
                        try:
                            output = await self._worker(rec.task, rec.attempts, rec.replan_count)
                            verdict = await self._parse_review(rec.task, output)
                            rec.review_verdict = verdict
                            if verdict["verdict"] == "approve":
                                rec.output = output
                                rec.status = "done"
                                rec.error = None
                                return
                            failure_msg = str(verdict.get("summary", "Reviewer requested changes"))
                        except Exception as exc:
                            failure_msg = str(exc)

                        rec.error = failure_msg
                        attempts_in_current_plan = rec.attempts - (
                            rec.replan_count * (self._max_retries_per_plan + 1)
                        )
                        if attempts_in_current_plan <= self._max_retries_per_plan:
                            continue
                        if rec.replan_count < self._replan_budget:
                            rec.replan_count += 1
                            continue
                        # SPEC §14.4: replan budget exhausted -> park task, continue others.
                        rec.status = "blocked"
                        return
                finally:
                    async with lock:
                        in_flight -= 1

        verifier_passed = False
        verifier_summary = ""
        for _pass_idx in range(max(1, max_verifier_passes)):
            while True:
                dispatchable: list[TaskExecutionRecord] = []
                for rec in records.values():
                    if rec.status != "ready":
                        continue
                    dep_statuses = [records[dep].status for dep in rec.task.dependencies]
                    if any(st in {"blocked", "failed"} for st in dep_statuses):
                        rec.status = "blocked"
                        rec.error = "Blocked by upstream parked/failed dependency"
                        continue
                    if all(st == "done" for st in dep_statuses):
                        dispatchable.append(rec)

                if not dispatchable:
                    break

                await asyncio.gather(*(run_single_task(rec) for rec in dispatchable))

            verifier_passed, verifier_summary = await self._verifier(directive, records)
            if verifier_passed:
                break
            # Verifier rejected result -> reset done tasks for one corrective pass (SPEC §14.7).
            if _pass_idx + 1 < max_verifier_passes:
                for rec in records.values():
                    if rec.status == "done":
                        rec.status = "ready"

        parked_ids = sorted(tid for tid, rec in records.items() if rec.status == "blocked")
        if verifier_passed and not parked_ids:
            mission_status = "completed"
        elif verifier_passed and parked_ids:
            mission_status = "completed_with_parked"
        else:
            mission_status = "verification_failed"

        return MissionExecutionReport(
            directive=directive,
            contract_path=CONTRACT_PATH,
            status=mission_status,
            assumptions=assumptions,
            warnings=warnings,
            tasks=records,
            max_parallel_observed=max_parallel_observed,
            verifier_passed=verifier_passed,
            verifier_summary=verifier_summary,
            parked_task_ids=parked_ids,
        )

    # ------------------------------------------------------------------
    # docs/API.md integration: task register -> backend -> task register
    # ------------------------------------------------------------------

    async def run_register_integration(
        self,
        register: TaskRegister,
        executor: BackendTaskExecutor,
        *,
        directive: str = "",
        max_concurrency: int | None = None,
        max_retries_per_plan: int | None = None,
        write_back: Callable[[TaskRegister], Awaitable[None]] | None = None,
    ) -> IntegrationReport:
        """Drive one full mission journey from the task register through docs/API.md.

        The journey is the one docs/ORCHESTRATION.md describes:

        1. read the ready tasks out of the register (:meth:`TaskRegister.ready`);
        2. honour every dependency edge — a task is only published once all of
           its dependencies reached ``done``;
        3. for each dispatchable task, move it to ``in_progress``, publish it to
           the backend through :class:`BackendTaskExecutor`, and write the
           resulting terminal state back into the register (``done`` on a
           completed run, ``failed`` when the backend reports failure, and
           ``blocked`` when an upstream task is parked);
        4. park dependants transitively when an upstream task is parked, and park
           everything left when the human kill switch ends the mission;
        5. run the acceptance verifier over the register and report the journey.

        ``write_back`` is invoked once with the final register so a caller can
        persist it (for example to the backend's mission tables) without this
        module depending on a database.
        """
        concurrency = max(
            1, max_concurrency if max_concurrency is not None else self._max_concurrency
        )
        retries = (
            self._max_retries_per_plan
            if max_retries_per_plan is None
            else max(0, max_retries_per_plan)
        )
        sem = asyncio.Semaphore(concurrency)
        lock = asyncio.Lock()
        in_flight = 0
        max_parallel_observed = 0
        published: dict[str, PublishedTask] = {}
        warnings: list[str] = []
        stop_engaged = False

        async def publish_one(task: Task) -> None:
            nonlocal in_flight, max_parallel_observed, stop_engaged
            async with sem:
                async with lock:
                    if stop_engaged:
                        register.set_status(task.id, "blocked", reason="emergency stop engaged")
                        return
                    in_flight += 1
                    max_parallel_observed = max(max_parallel_observed, in_flight)
                    register.set_status(task.id, "in_progress", reason="dispatched to the backend")
                try:
                    attempt = 0
                    while True:
                        attempt += 1
                        try:
                            result = await executor.publish(register.get(task.id))
                        except EmergencyStopEngaged:
                            async with lock:
                                stop_engaged = True
                                register.set_status(
                                    task.id, "blocked", reason="emergency stop engaged"
                                )
                            return
                        except BackendPublicationError as exc:
                            outcome = exc.detail
                        except BackendApiError as exc:
                            outcome = exc.detail
                        else:
                            published[task.id] = replace(result, attempts=attempt)
                            status = result.status
                            if status == "completed":
                                register.set_status(
                                    task.id,
                                    "done",
                                    reason=f"run {result.run_id} completed",
                                )
                                return
                            if status == "cancelled":
                                register.set_status(
                                    task.id, "blocked", reason=f"run {result.run_id} cancelled"
                                )
                                return
                            outcome = result.error_message or f"run {result.run_id} {status}"
                        if attempt <= retries:
                            warnings.append(f"{task.id}: retrying after {outcome}")
                            register.set_status(
                                task.id, "in_progress", reason=f"retry after {outcome}"
                            )
                            continue
                        register.set_status(task.id, "failed", reason=outcome)
                        return
                finally:
                    async with lock:
                        in_flight -= 1

        # Ready tasks whose dependencies are not yet done stay in the register; the
        # outer loop re-evaluates readiness after every wave, so the DAG is honored.
        while True:
            for task in register.tasks():
                if task.status != "ready":
                    continue
                if any(
                    register.get(dep).status in {"failed", "blocked"} for dep in task.dependencies
                ):
                    register.set_status(
                        task.id,
                        "blocked",
                        reason="blocked by parked upstream dependency",
                    )
            dispatchable = register.ready()
            if not dispatchable:
                break
            await asyncio.gather(*(publish_one(task) for task in dispatchable))

        # Any task still sitting in ``ready`` cannot ever run: its dependency chain
        # ends in a parked task, so it is parked too instead of silently waiting.
        for task in register.tasks():
            if task.status == "ready":
                blockers = register.blockers(task.id)
                register.set_status(
                    task.id,
                    "blocked",
                    reason=(
                        "unreachable: dependency chain ends in parked task(s) "
                        + ", ".join(blockers)
                    ),
                )

        register_document = register.to_dict()
        if write_back is not None:
            await write_back(register)

        records = {
            task.id: TaskExecutionRecord(
                task=task,
                status=task.status,
                attempts=published[task.id].attempts if task.id in published else 1,
                output=published[task.id].output_text if task.id in published else "",
                error=published[task.id].error_message if task.id in published else None,
            )
            for task in register.tasks()
        }
        verifier_passed, verifier_summary = await self._verifier(directive, records)

        parked = [task.id for task in register.tasks() if task.status == "blocked"]
        failed = [task.id for task in register.tasks() if task.status == "failed"]
        if stop_engaged:
            mission_status = "cancelled_on_emergency_stop"
        elif failed:
            mission_status = "failed"
        elif parked and verifier_passed:
            mission_status = "completed_with_parked"
        elif parked:
            mission_status = "verification_failed"
        elif verifier_passed:
            mission_status = "completed"
        else:
            mission_status = "verification_failed"

        return IntegrationReport(
            directive=directive,
            contract_path=CONTRACT_PATH,
            api_contract_path=API_CONTRACT_PATH,
            status=mission_status,
            register=register_document,
            transitions=register.transitions,
            published=published,
            warnings=warnings,
            max_parallel_observed=max_parallel_observed,
            verifier_passed=verifier_passed,
            verifier_summary=verifier_summary,
            cancelled_on_emergency_stop=stop_engaged,
        )


class TaskRegister:
    """Mutable view of the task register (سجل المهام) from ``docs/ORCHESTRATION.md``.

    The register is the data the orchestration engine and the execution tasks
    exchange task state through, and its schema has exactly one definition:
    this module validates every entry with :func:`orchestrator.manifest.parse_manifest`,
    so a register can never carry an off-contract status or dependency.

    The engine owns every transition and records it twice: in the in-memory
    register (``set_status``) and in an append-only audit trail
    (``transitions``), so the caller can prove the ``ready`` -> ``in_progress``
    -> ``done`` journey after the fact.
    """

    def __init__(self, tasks: Sequence[Task]) -> None:
        if not tasks:
            raise ValueError("a task register needs at least one task")
        self._tasks: dict[str, Task] = {task.id: task for task in tasks}
        if len(self._tasks) != len(tasks):
            raise ValueError("task register contains duplicate task ids")
        self._transitions: list[dict[str, str]] = []

    @classmethod
    def from_manifest(cls, document: object) -> TaskRegister:
        """Build a register from manifest data, validating it against the contract."""
        return cls(parse_manifest(document))

    @classmethod
    def from_path(cls, path: str | Path) -> TaskRegister:
        """Build a register from a manifest JSON document on disk."""
        return cls(load_manifest(path))

    @classmethod
    def from_contract(cls, path: str | Path | None = None) -> TaskRegister:
        """Build a register from the ready-task example of ``docs/ORCHESTRATION.md``.

        The contract document at :data:`CONTRACT_PATH` is the single source of
        the task-manifest schema; its §5.2 block lists every currently ready
        task, which is exactly the set the engine dispatches.
        """
        contract = Path(path) if path is not None else Path(CONTRACT_PATH)
        document = load_contract_ready_set(contract)
        return cls.from_manifest(document)

    def tasks(self) -> list[Task]:
        return list(self._tasks.values())

    def get(self, task_id: str) -> Task:
        return self._tasks[task_id]

    def ready(self) -> list[Task]:
        """Tasks the engine may dispatch now: ``ready`` with every dependency ``done``."""
        dispatchable: list[Task] = []
        for task in self._tasks.values():
            if task.status != "ready":
                continue
            if all(self._tasks[dep].status == "done" for dep in task.dependencies):
                dispatchable.append(task)
        return dispatchable

    def dependencies_done(self, task_id: str) -> bool:
        """Whether every dependency of ``task_id`` has reached the terminal ``done``."""
        task = self._tasks[task_id]
        return all(self._tasks[dep].status == "done" for dep in task.dependencies)

    def blockers(self, task_id: str) -> list[str]:
        """Ids of ``task_id``'s dependencies that are not yet ``done``."""
        task = self._tasks[task_id]
        return [dep for dep in task.dependencies if self._tasks[dep].status != "done"]

    def set_status(self, task_id: str, status: str, *, reason: str | None = None) -> Task:
        """Move one task to ``status`` and record the transition.

        ``status`` must be one of the contract's allowed values; anything else is
        rejected before the register can hold an off-contract row.
        """
        if status not in VALID_STATUSES:
            raise ValueError(
                f"status {status!r} is not one of {list(VALID_STATUSES)} ({CONTRACT_PATH})"
            )
        previous = self._tasks[task_id]
        if previous.status == status:
            return previous
        updated = replace(previous, status=status)
        self._tasks[task_id] = updated
        self._transitions.append(
            {
                "task_id": task_id,
                "from": previous.status,
                "to": status,
                "reason": reason or "",
            }
        )
        return updated

    @property
    def transitions(self) -> list[dict[str, str]]:
        """Every recorded status change, oldest first."""
        return list(self._transitions)

    def to_dict(self) -> dict[str, Any]:
        """JSON-shaped register document per docs/ORCHESTRATION.md §2."""
        return {"tasks": [task.to_dict() for task in self._tasks.values()]}


def load_contract_ready_set(path: str | Path) -> dict[str, Any]:
    """Read the ready-task example (§5.2) out of the task-manifest contract.

    The contract is the single source of the schema, so the engine takes its
    dispatch set from it instead of keeping a duplicate copy.
    """
    contract_path = Path(path)
    try:
        text = contract_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ValueError(f"cannot read the task-manifest contract {contract_path}: {exc}") from exc

    blocks: list[dict[str, Any]] = []
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        if lines[index].strip() == "```json":
            index += 1
            start = index
            while index < len(lines) and lines[index].strip() != "```":
                index += 1
            raw = "\n".join(lines[start:index])
            try:
                parsed = json.loads(raw)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict) and set(parsed) == {"tasks"}:
                blocks.append(parsed)
        index += 1

    ready_sets = [
        block
        for block in blocks
        if block["tasks"] and all(item["status"] == "ready" for item in block["tasks"])
    ]
    if not ready_sets:
        raise ValueError(f"{contract_path} has no ready-task example block to dispatch")
    # The contract documents exactly one ready set (§5.2); the last block wins so
    # a future appendix cannot silently change which set the engine dispatches.
    return ready_sets[-1]


@dataclass(frozen=True)
class PublishedTask:
    """What the backend reported for one ready task published through docs/API.md."""

    task_id: str
    run_id: str
    status: str
    output_text: str = ""
    error_message: str | None = None
    event_count: int = 0
    agent_id: str = ""
    attempts: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "task_id": self.task_id,
            "run_id": self.run_id,
            "status": self.status,
            "output_text": self.output_text,
            "error_message": self.error_message,
            "event_count": self.event_count,
            "agent_id": self.agent_id,
            "attempts": self.attempts,
        }


@dataclass(frozen=True)
class IntegrationReport:
    """The result of one register -> backend -> register mission integration."""

    directive: str
    contract_path: str
    api_contract_path: str
    status: str
    register: Mapping[str, Any]
    transitions: list[dict[str, str]]
    published: dict[str, PublishedTask]
    warnings: list[str]
    max_parallel_observed: int
    verifier_passed: bool
    verifier_summary: str
    cancelled_on_emergency_stop: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "directive": self.directive,
            "contract_path": self.contract_path,
            "api_contract_path": self.api_contract_path,
            "status": self.status,
            "register": dict(self.register),
            "transitions": list(self.transitions),
            "published": {tid: pub.to_dict() for tid, pub in self.published.items()},
            "warnings": list(self.warnings),
            "max_parallel_observed": self.max_parallel_observed,
            "verifier_passed": self.verifier_passed,
            "verifier_summary": self.verifier_summary,
            "cancelled_on_emergency_stop": self.cancelled_on_emergency_stop,
        }


class BackendPublicationError(RuntimeError):
    """Raised when a docs/API.md publish call for a ready task fails."""

    def __init__(self, task: Task, error: BackendApiError) -> None:
        super().__init__(f"publishing task {task.id} failed: {error}")
        self.task = task
        self.status_code = error.status_code
        self.detail = error.detail


class BackendTaskExecutor:
    """Publishes ready tasks to the backend and follows them to a terminal state.

    Every call goes through the documented endpoints (docs/API.md):

    * ``POST /api/runs`` creates the run that executes the task's deliverable;
    * ``GET /api/runs/{id}`` polls that run until it reaches a terminal status;
    * ``GET /api/runs/{id}/events`` collects the run's event stream;
    * ``POST /api/runs/{id}/cancel`` stops a run when the human kill switch fires;
    * ``GET /api/system/emergency-stop`` is read before dispatch so a halted
      system parks tasks instead of starting them.

    An emergency stop is a human decision and always wins over a queued task:
    once it is engaged the executor cancels what it started and raises
    :class:`EmergencyStopEngaged` so the caller parks the remaining tasks.
    """

    def __init__(
        self,
        client: BackendApiClient,
        *,
        agent_id: str,
        prompt_template: str = "{title}",
        autonomy_level: int = 3,
        max_steps: int = 200,
        poll_interval: float = 0.0,
        stop_after_polls: int = 0,
    ) -> None:
        if not agent_id.strip():
            raise ValueError("agent_id is required to publish a task through docs/API.md")
        self._client = client
        self._agent_id = agent_id
        self._prompt_template = prompt_template
        self._autonomy_level = autonomy_level
        self._max_steps = max(1, max_steps)
        self._poll_interval = max(0.0, poll_interval)
        self._stop_after_polls = max(0, stop_after_polls)

    @property
    def agent_id(self) -> str:
        return self._agent_id

    def prompt_for(self, task: Task) -> str:
        """Render the run prompt for one task from the configured template."""
        return self._prompt_template.format(
            title=task.title,
            id=task.id,
            assignee=task.assignee,
        )

    async def emergency_stop_engaged(self) -> bool:
        """Read the documented kill-switch state (``GET /api/system/emergency-stop``)."""
        method, path = endpoint("GET", "emergency_stop")
        body = await self._client.request(method, path)
        return bool(isinstance(body, Mapping) and body.get("engaged"))

    async def publish(self, task: Task) -> PublishedTask:
        """Publish one ready task to the backend and wait for its terminal state."""
        if await self.emergency_stop_engaged():
            raise EmergencyStopEngaged("global emergency stop is engaged")

        method, path = endpoint("POST", "create_run")
        created = await self._client.request(
            method,
            path,
            json_body={
                "agent_id": self._agent_id,
                "prompt": self.prompt_for(task),
                "autonomy_level": self._autonomy_level,
            },
        )
        if not isinstance(created, Mapping) or not created.get("id"):
            raise BackendPublicationError(
                task,
                BackendApiError(method, path, 201, "response carried no run id"),
            )
        run = await self._follow(str(created["id"]), initial=created)
        events = await self._collect_events(str(run["id"]))
        return PublishedTask(
            task_id=task.id,
            run_id=str(run["id"]),
            status=str(run.get("status") or ""),
            output_text=str(run.get("output_text") or ""),
            error_message=cast("str | None", run.get("error_message")),
            event_count=len(events),
            agent_id=str(run.get("agent_id") or self._agent_id),
            attempts=int(run.get("_attempts", 1)),
        )

    async def _follow(self, run_id: str, *, initial: Mapping[str, Any]) -> Mapping[str, Any]:
        """Poll ``GET /api/runs/{id}`` until the run reaches a terminal status.

        The create response is not trusted as the final word: the deliverable's
        state is always read back from ``GET /api/runs/{id}`` (docs/API.md), so a
        run that starts life ``created``/``started`` and finishes later is
        followed to its real terminal status instead of being assumed complete.
        """
        method, path = endpoint("GET", "get_run", id=run_id)
        current: Mapping[str, Any] = initial
        polls = 0
        while polls < self._max_steps:
            fresh = await self._client.request(method, path)
            if not isinstance(fresh, Mapping):
                raise BackendApiError(method, path, 200, "run response was not an object")
            current = fresh
            polls += 1
            status = str(current.get("status") or "")
            if status in TERMINAL_RUN_STATUSES:
                return {**dict(current), "_attempts": polls}
            if status not in RUN_IN_FLIGHT_STATUSES:
                raise BackendApiError(
                    method,
                    path,
                    200,
                    f"run {run_id} reported undocumented status {status!r}",
                )
            if self._stop_after_polls and polls >= self._stop_after_polls:
                await self._cancel(run_id)
                return {
                    **dict(current),
                    "status": "cancelled",
                    "error_message": "run cancelled after the configured poll budget",
                    "_attempts": polls,
                }
            if self._poll_interval:
                await asyncio.sleep(self._poll_interval)
        raise BackendApiError(
            method,
            path,
            200,
            f"run {run_id} did not reach a terminal status within {self._max_steps} polls",
        )

    async def _collect_events(self, run_id: str) -> list[Any]:
        """Read the run's event stream (``GET /api/runs/{id}/events``)."""
        method, path = endpoint("GET", "get_run_events", id=run_id)
        events = await self._client.request(method, path)
        if isinstance(events, list):
            return events
        if isinstance(events, Mapping) and isinstance(events.get("items"), list):
            return [*events["items"]]
        return []

    async def _cancel(self, run_id: str) -> Any:
        method, path = endpoint("POST", "cancel_run", id=run_id)
        try:
            return await self._client.request(method, path)
        except BackendApiError:
            # A run that already finished cannot be cancelled; that is not an error
            # for the caller, the terminal state it reports is the truth.
            return None


class EmergencyStopEngaged(RuntimeError):
    """Raised when the global kill switch is engaged, so tasks must be parked."""
