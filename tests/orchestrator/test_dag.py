"""Tests for ``backend.app.orchestrator.dag.build_dag``.

Coverage:
* deterministic topological order and parallel waves for canonical shapes
  (chain, diamond, independent tasks, empty manifest);
* the no-conflict wave property holds on a seeded pseudo-random DAG — every
  dependency sits in a strictly earlier wave and every wave is packed
  (each task's wave is exactly one past its deepest dependency);
* contract violations raise ``orchestrator.manifest.ManifestError`` even for
  hand-built Task objects (cycles, unknown/self dependencies, duplicate ids);
* every accepted input shape (manifest document, task mappings, Task objects)
  produces the same DAG, and the helpers/to_dict report the right structure.
"""

from __future__ import annotations

import random

import pytest

from backend.app.orchestrator.dag import TaskDAG, build_dag
from orchestrator.manifest import ManifestError, Task


def make_task(
    task_id: str,
    dependencies: tuple[str, ...] = (),
    status: str = "ready",
    assignee: str = "unassigned",
    title: str | None = None,
) -> Task:
    return Task(
        id=task_id,
        title=title or f"Task {task_id}",
        assignee=assignee,
        status=status,
        dependencies=dependencies,
    )


class TestCanonicalShapes:
    def test_linear_chain_builds_sequential_waves(self) -> None:
        dag = build_dag(
            [
                make_task("A"),
                make_task("B", ("A",)),
                make_task("C", ("B",)),
            ]
        )
        assert dag.order == ("A", "B", "C")
        assert dag.waves == (("A",), ("B",), ("C",))
        assert dag.wave_of("C") == 2

    def test_diamond_puts_independent_branches_in_one_wave(self) -> None:
        dag = build_dag(
            [
                make_task("A"),
                make_task("B", ("A",)),
                make_task("C", ("A",)),
                make_task("D", ("B", "C")),
            ]
        )
        assert dag.order == ("A", "B", "C", "D")
        assert dag.waves == (("A",), ("B", "C"), ("D",))
        assert dag.dependencies_of("D") == ("B", "C")
        assert dag.dependents_of("A") == ("B", "C")

    def test_independent_tasks_share_a_wave(self) -> None:
        dag = build_dag([make_task("T3"), make_task("T1"), make_task("T2")])
        assert dag.order == ("T1", "T2", "T3")
        assert dag.waves == (("T1", "T2", "T3"),)

    def test_empty_manifest_yields_an_empty_dag(self) -> None:
        dag = build_dag({"tasks": []})
        assert dag.order == ()
        assert dag.waves == ()
        assert dag.tasks == ()
        assert dag.to_dict() == {"tasks": [], "order": [], "waves": []}

    def test_dag_includes_tasks_of_every_status(self) -> None:
        dag = build_dag(
            [
                make_task("A", status="done"),
                make_task("B", ("A",), status="in_progress"),
                make_task("C", ("B",), status="blocked"),
            ]
        )
        assert dag.order == ("A", "B", "C")
        assert dag.waves == (("A",), ("B",), ("C",))


class TestNoConflictProperty:
    def test_waves_are_packed_and_dependency_free_on_a_seeded_random_dag(self) -> None:
        rng = random.Random(20241129)
        ids = [f"T{index:02d}" for index in range(24)]
        tasks = []
        for index, task_id in enumerate(ids):
            deps = tuple(rng.sample(ids[:index], k=rng.randint(0, min(3, index))))
            tasks.append(make_task(task_id, deps))

        dag = build_dag(tasks)
        position = {task_id: index for index, task_id in enumerate(dag.order)}

        # The order is a valid topological order and covers every task once.
        assert sorted(dag.order) == sorted(ids)
        for task_id in dag.order:
            for dep in dag.dependencies_of(task_id):
                assert position[dep] < position[task_id]

        # No dependency sits in the same or a later wave...
        for task_id in dag.order:
            for dep in dag.dependencies_of(task_id):
                assert dag.wave_of(dep) < dag.wave_of(task_id)

        # ...and every wave is packed: a task with dependencies sits exactly
        # one wave past its deepest dependency (it cannot be moved earlier),
        # a task without dependencies sits in wave 0.
        for task_id in dag.order:
            deps = dag.dependencies_of(task_id)
            expected = 0 if not deps else 1 + max(dag.wave_of(dep) for dep in deps)
            assert dag.wave_of(task_id) == expected

    def test_build_is_deterministic(self) -> None:
        tasks = [
            make_task("B", ("A",), assignee="worker-2"),
            make_task("A"),
            make_task("D", ("A", "C")),
            make_task("C", ("A",), assignee="worker-5"),
        ]
        first = build_dag(tasks)
        second = build_dag(list(reversed(tasks)))
        # The structure is identical; the tasks list follows manifest order.
        assert first.order == second.order
        assert first.waves == second.waves
        assert sorted(t.id for t in first.tasks) == sorted(t.id for t in second.tasks)
        assert first.to_dict()["order"] == second.to_dict()["order"]
        assert first.to_dict()["waves"] == second.to_dict()["waves"]


class TestContractViolations:
    def test_dependency_cycle_raises_even_for_hand_built_tasks(self) -> None:
        with pytest.raises(ManifestError, match="cycle"):
            build_dag(
                [
                    make_task("A", ("B",)),
                    make_task("B", ("A",)),
                ]
            )

    def test_unknown_dependency_raises_for_hand_built_tasks(self) -> None:
        with pytest.raises(ManifestError, match="unknown task id"):
            build_dag([make_task("A", ("GHOST",))])

    def test_self_dependency_raises(self) -> None:
        with pytest.raises(ManifestError, match="cannot depend on itself"):
            build_dag([make_task("A", ("A",))])

    def test_duplicate_ids_raise(self) -> None:
        with pytest.raises(ManifestError, match="duplicate task id"):
            build_dag([make_task("A"), make_task("A")])

    def test_invalid_record_raises(self) -> None:
        with pytest.raises(ManifestError):
            build_dag([{"id": "A", "status": "ready", "dependencies": []}])

    def test_unsupported_source_type_raises(self) -> None:
        with pytest.raises(ManifestError, match="sequence of tasks"):
            build_dag("A, B, C")  # type: ignore[arg-type]


class TestInputShapes:
    def test_document_and_mapping_and_task_inputs_agree(self) -> None:
        document = {
            "tasks": [
                {
                    "id": "AATM-1",
                    "title": "Contract",
                    "assignee": "worker-1",
                    "status": "ready",
                    "dependencies": [],
                },
                {
                    "id": "AATM-2",
                    "title": "Implementation",
                    "assignee": "worker-2",
                    "status": "ready",
                    "dependencies": ["AATM-1"],
                },
            ]
        }
        from_document = build_dag(document)
        from_mappings = build_dag(document["tasks"])
        from_tasks = build_dag(
            [
                make_task("AATM-1", assignee="worker-1", title="Contract"),
                make_task("AATM-2", ("AATM-1",), assignee="worker-2", title="Implementation"),
            ]
        )
        assert from_document.to_dict() == from_mappings.to_dict() == from_tasks.to_dict()


class TestTaskDAGHelpers:
    def test_helpers_and_to_dict_report_structure(self) -> None:
        dag: TaskDAG = build_dag(
            [
                make_task("A"),
                make_task("B", ("A",)),
            ]
        )
        assert dag.task("A").id == "A"
        with pytest.raises(StopIteration):
            dag.task("GHOST")
        payload = dag.to_dict()
        assert payload["order"] == ["A", "B"]
        assert payload["waves"] == [["A"], ["B"]]
        assert payload["tasks"][0]["id"] == "A"
