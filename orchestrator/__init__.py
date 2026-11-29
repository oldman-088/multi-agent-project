"""Orchestration package: the shared task manifest used by the orchestration
engine (Worker 4) and the execution tasks.

The task-manifest data schema is defined by the shared contract at
``docs/ORCHESTRATION.md``. See :mod:`orchestrator.manifest` for the reader and
validator that implement that contract, :mod:`orchestrator.scheduler` for the
engine that dispatches the register's ready tasks (dependency-ordered, bounded
concurrency, bounded retries), and :mod:`orchestrator.state` for the runtime
state store that records every transition.
"""

from __future__ import annotations

__all__ = ["manifest", "scheduler", "state"]
