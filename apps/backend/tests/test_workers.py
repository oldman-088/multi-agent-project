"""Tests for the worker roster: roles, capabilities and assignment."""

from __future__ import annotations

import pytest

from app.workflows.dag import TaskSpec
from app.workflows.workers import WorkerSpec, eligible_workers, select_worker


def spec(task_id: str, **kwargs: object) -> TaskSpec:
    return TaskSpec(task_id=task_id, **kwargs)  # type: ignore[arg-type]


class TestWorkerSpecValidation:
    def test_rejects_empty_worker_id(self) -> None:
        with pytest.raises(ValueError):
            WorkerSpec(worker_id="")

    def test_rejects_empty_role(self) -> None:
        with pytest.raises(ValueError):
            WorkerSpec(worker_id="w", roles=("",))

    def test_rejects_empty_capability(self) -> None:
        with pytest.raises(ValueError):
            WorkerSpec(worker_id="w", capabilities=("",))

    def test_rejects_bad_attempt_budget(self) -> None:
        with pytest.raises(ValueError):
            WorkerSpec(worker_id="w", max_attempts=0)

    def test_is_frozen(self) -> None:
        worker = WorkerSpec(worker_id="w")
        with pytest.raises(AttributeError):
            worker.worker_id = "other"  # type: ignore[misc]


class TestMatching:
    def test_task_without_requirements_matches_everybody(self) -> None:
        worker = WorkerSpec(worker_id="w", roles=("coder",))
        assert worker.matches(spec("a")) is True

    def test_one_matching_role_is_enough(self) -> None:
        worker = WorkerSpec(worker_id="w", roles=("coder", "reviewer"))
        assert worker.matches(spec("a", required_roles=("reviewer",))) is True
        assert worker.matches(spec("a", required_roles=("reviewer", "planner"))) is True

    def test_a_different_role_does_not_match(self) -> None:
        worker = WorkerSpec(worker_id="w", roles=("coder",))
        assert worker.matches(spec("a", required_roles=("reviewer",))) is False

    def test_all_required_capabilities_are_needed(self) -> None:
        worker = WorkerSpec(worker_id="w", capabilities=("python", "sql"))
        assert worker.matches(spec("a", required_capabilities=("python",))) is True
        assert worker.matches(spec("a", required_capabilities=("python", "sql"))) is True
        assert worker.matches(spec("a", required_capabilities=("python", "sql", "docker"))) is False

    def test_role_and_capability_are_combined(self) -> None:
        worker = WorkerSpec(worker_id="w", roles=("backend",), capabilities=("python",))
        assert worker.matches(
            spec("a", required_roles=("backend",), required_capabilities=("python",))
        )
        assert not worker.matches(
            spec("a", required_roles=("backend",), required_capabilities=("rust",))
        )


class TestSelection:
    def test_eligible_workers_keep_the_roster_order(self) -> None:
        roster = [
            WorkerSpec(worker_id="w-1", roles=("coder",)),
            WorkerSpec(worker_id="w-2", roles=("reviewer",)),
        ]
        eligible = eligible_workers(spec("a", required_roles=("reviewer",)), roster)
        assert [worker.worker_id for worker in eligible] == ["w-2"]

    def test_select_worker_skips_busy_and_exhausted_workers(self) -> None:
        roster = [
            WorkerSpec(worker_id="w-1", roles=("coder",)),
            WorkerSpec(worker_id="w-2", roles=("coder",)),
        ]
        chosen = select_worker(spec("a"), roster, busy=["w-1"])
        assert chosen is not None and chosen.worker_id == "w-2"
        chosen = select_worker(spec("a"), roster, exhausted=["w-1", "w-2"])
        assert chosen is None

    def test_select_worker_returns_none_when_nobody_matches(self) -> None:
        roster = [WorkerSpec(worker_id="w-1", roles=("coder",))]
        assert select_worker(spec("a", required_roles=("reviewer",)), roster) is None
