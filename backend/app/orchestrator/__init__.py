"""Backend orchestration slice: conflict-free DAG scheduling and the QA merge gate.

Deliverables of the merge-gate workstream:

* :func:`backend.app.orchestrator.dag.build_dag` — validated, deterministic
  task DAG with parallel execution waves (no dependency conflicts);
* :func:`backend.app.orchestrator.scheduler.schedule_tasks` — deterministic,
  conflict-free assignment of ready tasks to workers;
* :func:`backend.app.orchestrator.qa.run_qa_checks` — the quality gate whose
  non-zero exit blocks the merge when quality fails (CI job ``run_qa_checks``).

Everything builds on the single task-manifest contract
(``docs/ORCHESTRATION.md`` via :mod:`orchestrator.manifest`) — no second task
schema exists.
"""

from backend.app.orchestrator.dag import TaskDAG, build_dag
from backend.app.orchestrator.qa import (
    QACheckReport,
    QACheckResult,
    QACommand,
    default_checks,
    main,
    run_qa_checks,
)
from backend.app.orchestrator.scheduler import (
    Schedule,
    ScheduledWave,
    SchedulerError,
    SkippedTask,
    TaskAssignment,
    schedule_tasks,
)

__all__ = [
    "QACheckReport",
    "QACheckResult",
    "QACommand",
    "ScheduledWave",
    "SchedulerError",
    "Schedule",
    "SkippedTask",
    "TaskAssignment",
    "TaskDAG",
    "build_dag",
    "default_checks",
    "main",
    "run_qa_checks",
    "schedule_tasks",
]
