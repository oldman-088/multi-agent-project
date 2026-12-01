"""Shared-contract check for a plan (docs/SPEC.md, Phase 3).

The workforce engine must "warn when frontend and backend tasks lack a shared
contract": a plan that changes the frontend and the backend of one feature
without a common contract is the classic source of a broken release, and the
engine is the last place that still sees the whole plan.

The check is a **warning**, never a hard failure: the plan is executed, the
warning travels with the run report (``RunReport.warnings``) and the caller
decides what to do with it.

A task joins the check by naming a ``contract_group`` (the feature the task
belongs to) and a ``surface`` (``"frontend"`` / ``"backend"``).  Tasks without
a group are never compared with anybody.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .dag import TaskSpec

#: The two surfaces the SPEC names explicitly.
FRONTEND_SURFACE = "frontend"
BACKEND_SURFACE = "backend"


@dataclass(frozen=True, slots=True)
class ContractWarning:
    """One shared-contract warning about a task.

    Attributes:
        task_id: The task the warning is about.
        kind: ``"missing_contract"`` or ``"mismatched_contract"``.
        message: Human-readable explanation.
        counterpart_id: The other task of the group the warning refers to.
    """

    task_id: str
    kind: str
    message: str
    counterpart_id: str | None = None


def _groups(tasks: Sequence[TaskSpec]) -> dict[str, list[TaskSpec]]:
    grouped: dict[str, list[TaskSpec]] = {}
    for task in tasks:
        if not task.contract_group:
            continue
        grouped.setdefault(task.contract_group, []).append(task)
    return grouped


def contract_warnings(tasks: Sequence[TaskSpec]) -> tuple[ContractWarning, ...]:
    """Warn about frontend/backend task pairs that do not share a contract.

    Two warnings are produced per affected group:

    * ``missing_contract`` — a frontend or backend task of the group names no
      contract at all;
    * ``mismatched_contract`` — the frontend and the backend of the group name
      *different* contracts.

    Returns:
        The warnings, ordered by group name and task id (deterministic).
    """
    warnings: list[ContractWarning] = []
    for group, members in sorted(_groups(tasks).items()):
        surfaces = {task.surface for task in members}
        if FRONTEND_SURFACE not in surfaces or BACKEND_SURFACE not in surfaces:
            continue  # one surface only: nothing to agree on
        ordered = sorted(members, key=lambda task: task.task_id)
        for task in ordered:
            if task.contract is None:
                warnings.append(
                    ContractWarning(
                        task_id=task.task_id,
                        kind="missing_contract",
                        message=(
                            f"task {task.task_id!r} ({task.surface}) belongs to group "
                            f"{group!r} but names no shared contract"
                        ),
                    )
                )
        contracts = {task.contract for task in ordered if task.contract is not None}
        if len(contracts) > 1:
            for task in ordered:
                if task.contract is None:
                    continue
                counterpart = next(
                    (
                        other
                        for other in ordered
                        if other.task_id != task.task_id and other.contract != task.contract
                    ),
                    None,
                )
                warnings.append(
                    ContractWarning(
                        task_id=task.task_id,
                        kind="mismatched_contract",
                        message=(
                            f"task {task.task_id!r} ({task.surface}) uses contract "
                            f"{task.contract!r} while group {group!r} also uses "
                            f"{sorted(contracts - {task.contract})}"
                        ),
                        counterpart_id=None if counterpart is None else counterpart.task_id,
                    )
                )
    return tuple(warnings)
