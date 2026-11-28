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
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from orchestrator.manifest import CONTRACT_PATH, Task, parse_manifest, ready_tasks

WorkerCallable = Callable[[Task, int, int], Awaitable[str]]
ReviewerCallable = Callable[[Task, str, bool], Awaitable[str]]
VerifierCallable = Callable[[str, dict[str, "TaskExecutionRecord"]], Awaitable[tuple[bool, str]]]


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
