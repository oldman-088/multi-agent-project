"""Tests for the runtime task-state store (``orchestrator/state.py``).

Covers the four runtime states the orchestration task requires (``queued``,
``running``, ``done``, ``failed``), the state machine that guards the moves
between them, and the recorded transition history — including the retry move
``failed`` -> ``queued``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from orchestrator import state


class FakeClock:
    """Deterministic clock: every call advances one second."""

    def __init__(self) -> None:
        self.moment = datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC)

    def __call__(self) -> datetime:
        self.moment += timedelta(seconds=1)
        return self.moment


def store_with(*task_ids: str) -> state.StateStore:
    store = state.StateStore()
    for task_id in task_ids or ("AATM-a",):
        store.register(task_id)
    return store


class TestTaskState:
    def test_the_four_runtime_states_are_exactly_the_required_ones(self) -> None:
        assert [member.value for member in state.TaskState] == [
            "queued",
            "running",
            "done",
            "failed",
        ]

    def test_done_is_terminal(self) -> None:
        assert state.ALLOWED_TRANSITIONS[state.TaskState.DONE] == frozenset()
        assert state.TaskState.DONE in state.TERMINAL_STATES

    def test_failed_can_only_be_retried(self) -> None:
        assert state.ALLOWED_TRANSITIONS[state.TaskState.FAILED] == frozenset(
            {state.TaskState.QUEUED}
        )

    def test_queued_can_start_or_be_abandoned(self) -> None:
        assert state.ALLOWED_TRANSITIONS[state.TaskState.QUEUED] == frozenset(
            {state.TaskState.RUNNING, state.TaskState.FAILED}
        )

    def test_only_terminal_states_may_be_initial(self) -> None:
        assert state.INITIAL_STATES == frozenset(
            {state.TaskState.QUEUED, state.TaskState.DONE, state.TaskState.FAILED}
        )


class TestRegister:
    def test_registers_a_task_in_queued_with_a_recorded_transition(self) -> None:
        store = state.StateStore(clock=FakeClock())
        record = store.register("AATM-1")
        assert record.state is state.TaskState.QUEUED
        assert record.attempts == 0
        assert len(record.transitions) == 1
        transition = record.transitions[0]
        assert transition.from_state is None
        assert transition.to_state is state.TaskState.QUEUED
        assert transition.at == "2026-01-01T12:00:01+00:00"

    def test_registration_order_is_preserved(self) -> None:
        store = store_with("AATM-c", "AATM-a", "AATM-b")
        assert store.task_ids() == ["AATM-c", "AATM-a", "AATM-b"]

    def test_rejects_duplicate_registration(self) -> None:
        store = store_with("AATM-1")
        with pytest.raises(state.StateError, match="already registered"):
            store.register("AATM-1")

    def test_rejects_empty_task_id(self) -> None:
        with pytest.raises(state.StateError, match="non-empty string"):
            state.StateStore().register("  ")

    def test_rejects_running_as_an_initial_state(self) -> None:
        with pytest.raises(state.StateError, match="initial state must be one of"):
            state.StateStore().register("AATM-1", initial_state=state.TaskState.RUNNING)

    @pytest.mark.parametrize("terminal", [state.TaskState.DONE, state.TaskState.FAILED])
    def test_accepts_terminal_initial_states(self, terminal: state.TaskState) -> None:
        store = state.StateStore()
        store.register("AATM-1", initial_state=terminal)
        assert store.state_of("AATM-1") is terminal


class TestTransitions:
    def test_full_lifecycle_queued_running_done(self) -> None:
        store = store_with("AATM-1")
        store.transition("AATM-1", state.TaskState.RUNNING)
        store.transition("AATM-1", state.TaskState.DONE)
        record = store.record("AATM-1")
        assert record.state is state.TaskState.DONE
        assert [(t.from_state, t.to_state) for t in record.transitions] == [
            (None, state.TaskState.QUEUED),
            (state.TaskState.QUEUED, state.TaskState.RUNNING),
            (state.TaskState.RUNNING, state.TaskState.DONE),
        ]
        assert record.attempts == 1
        assert record.retries == 0

    def test_retry_path_recorded_as_failed_then_queued_then_running(self) -> None:
        store = store_with("AATM-1")
        store.transition("AATM-1", state.TaskState.RUNNING)
        store.transition("AATM-1", state.TaskState.FAILED, reason="boom")
        store.transition("AATM-1", state.TaskState.QUEUED, reason="retry")
        store.transition("AATM-1", state.TaskState.RUNNING)
        record = store.record("AATM-1")
        assert [t.to_state.value for t in record.transitions] == [
            "queued",
            "running",
            "failed",
            "queued",
            "running",
        ]
        assert record.attempts == 2
        assert record.retries == 1

    def test_records_reason_and_attempt_number(self) -> None:
        store = store_with("AATM-1")
        store.transition("AATM-1", state.TaskState.RUNNING)
        transition = store.transition("AATM-1", state.TaskState.FAILED, reason="timeout")
        assert transition.reason == "timeout"
        assert transition.attempt == 1
        assert transition.at.endswith("+00:00")

    @pytest.mark.parametrize(
        ("moves", "forbidden"),
        [
            ((state.TaskState.RUNNING, state.TaskState.DONE), state.TaskState.RUNNING),
            ((state.TaskState.RUNNING, state.TaskState.DONE), state.TaskState.RUNNING),
            ((state.TaskState.RUNNING, state.TaskState.DONE), state.TaskState.QUEUED),
            ((state.TaskState.RUNNING, state.TaskState.DONE), state.TaskState.FAILED),
            ((), state.TaskState.DONE),
            ((state.TaskState.RUNNING,), state.TaskState.RUNNING),
            (
                (state.TaskState.RUNNING, state.TaskState.FAILED, state.TaskState.QUEUED),
                state.TaskState.DONE,
            ),
        ],
    )
    def test_illegal_transitions_are_rejected(
        self, moves: tuple[state.TaskState, ...], forbidden: state.TaskState
    ) -> None:
        store = store_with("AATM-1")
        for move in moves:
            store.transition("AATM-1", move)
        with pytest.raises(state.IllegalTransitionError, match="illegal transition"):
            store.transition("AATM-1", forbidden)

    def test_a_failed_state_does_not_jump_straight_to_done(self) -> None:
        store = store_with("AATM-1")
        store.transition("AATM-1", state.TaskState.FAILED)
        with pytest.raises(state.IllegalTransitionError):
            store.transition("AATM-1", state.TaskState.DONE)

    def test_unknown_task_is_rejected(self) -> None:
        store = store_with("AATM-1")
        with pytest.raises(state.UnknownTaskError, match="not registered"):
            store.transition("AATM-missing", state.TaskState.RUNNING)
        with pytest.raises(state.UnknownTaskError):
            store.state_of("AATM-missing")

    def test_rejected_transition_leaves_the_record_untouched(self) -> None:
        store = store_with("AATM-1")
        with pytest.raises(state.IllegalTransitionError):
            store.transition("AATM-1", state.TaskState.DONE)
        record = store.record("AATM-1")
        assert record.state is state.TaskState.QUEUED
        assert len(record.transitions) == 1


class TestQueries:
    def test_counts_always_reports_all_four_states(self) -> None:
        store = store_with("AATM-1", "AATM-2", "AATM-3")
        store.transition("AATM-1", state.TaskState.RUNNING)
        store.transition("AATM-2", state.TaskState.FAILED)
        assert store.counts() == {"queued": 1, "running": 1, "done": 0, "failed": 1}

    def test_history_includes_every_task_in_registration_order(self) -> None:
        store = store_with("AATM-1", "AATM-2")
        store.transition("AATM-2", state.TaskState.RUNNING)
        transitions = store.history()
        assert [(t.task_id, t.to_state.value) for t in transitions] == [
            ("AATM-1", "queued"),
            ("AATM-2", "queued"),
            ("AATM-2", "running"),
        ]
        assert [t.task_id for t in store.history("AATM-1")] == ["AATM-1"]

    def test_snapshot_is_json_serializable_and_complete(self) -> None:
        store = store_with("AATM-1")
        store.transition("AATM-1", state.TaskState.RUNNING)
        snapshot = store.snapshot()
        json.dumps(snapshot)
        assert snapshot["counts"]["running"] == 1
        assert snapshot["tasks"]["AATM-1"]["state"] == "running"
        assert len(snapshot["transitions"]) == 2

    def test_dump_writes_the_snapshot_to_a_path(self, tmp_path: Path) -> None:
        store = store_with("AATM-1")
        store.transition("AATM-1", state.TaskState.RUNNING)
        target = store.dump(tmp_path / "nested" / "state.json")
        assert target == tmp_path / "nested" / "state.json"
        written = json.loads(target.read_text(encoding="utf-8"))
        assert written["tasks"]["AATM-1"]["state"] == "running"
        assert written["transitions"][-1]["to"] == "running"

    def test_is_terminal_flag(self) -> None:
        store = store_with("AATM-1", "AATM-2")
        assert not store.record("AATM-1").is_terminal
        store.transition("AATM-1", state.TaskState.FAILED)
        assert store.record("AATM-1").is_terminal
