"""Tests for the shared-contract check (docs/SPEC.md Phase 3)."""

from __future__ import annotations

from app.workflows.contracts import contract_warnings
from app.workflows.dag import TaskSpec
from app.workflows.scheduler import run_workflow


def spec(task_id: str, **kwargs: object) -> TaskSpec:
    return TaskSpec(task_id=task_id, **kwargs)  # type: ignore[arg-type]


class TestContractWarnings:
    def test_plan_without_groups_has_no_warnings(self) -> None:
        tasks = [
            spec("ui", surface="frontend", contract="chat"),
            spec("api", surface="backend", contract="chat"),
        ]
        assert contract_warnings(tasks) == ()

    def test_missing_contract_is_reported(self) -> None:
        tasks = [
            spec("ui", surface="frontend", contract_group="chat", contract="chat"),
            spec("api", surface="backend", contract_group="chat"),
        ]
        warnings = contract_warnings(tasks)
        assert len(warnings) == 1
        assert warnings[0].kind == "missing_contract"
        assert warnings[0].task_id == "api"
        assert "no shared contract" in warnings[0].message

    def test_mismatched_contract_is_reported(self) -> None:
        tasks = [
            spec("ui", surface="frontend", contract_group="chat", contract="chat-v1"),
            spec("api", surface="backend", contract_group="chat", contract="chat-v2"),
        ]
        warnings = contract_warnings(tasks)
        assert {warning.kind for warning in warnings} == {"mismatched_contract"}
        assert {warning.task_id for warning in warnings} == {"ui", "api"}
        counterparts = {warning.task_id: warning.counterpart_id for warning in warnings}
        assert counterparts["ui"] == "api"
        assert counterparts["api"] == "ui"

    def test_a_single_surface_group_is_not_compared(self) -> None:
        tasks = [
            spec("ui", surface="frontend", contract_group="chat"),
            spec("ui2", surface="frontend", contract_group="chat"),
        ]
        assert contract_warnings(tasks) == ()

    def test_warnings_are_deterministic(self) -> None:
        tasks = [
            spec("api", surface="backend", contract_group="chat", contract="v2"),
            spec("ui", surface="frontend", contract_group="chat", contract="v1"),
        ]
        assert contract_warnings(tasks) == contract_warnings(tasks)


class TestRunReport:
    def test_run_report_carries_the_warnings(self) -> None:
        report = run_workflow(
            [
                spec("ui", surface="frontend", contract_group="chat", contract="chat"),
                spec("api", surface="backend", contract_group="chat"),
            ],
            lambda task: "ok",
        )
        assert [warning.kind for warning in report.warnings] == ["missing_contract"]
        assert report.warnings[0].task_id == "api"
