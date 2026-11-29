"""Tests for ``orchestrator.state`` — the scheduler's runtime state machine.

Coverage:

* the four runtime states (``queued``, ``running``, ``done``, ``failed``), the
  transition table, and terminal-state finality;
* :class:`orchestrator.state.StateLog` recording of every transition —
  initial enqueue, legal moves, attempt numbers, reasons, ordering;
* rejection of impossible histories: double enqueue, unknown tasks, unknown
  states, illegal moves (leaving a terminal state, skipping ``running``, …),
  and invalid attempt numbers;
* introspection helpers (``state_of``, ``transitions_for``, ``current_states``,
  ``to_dict``) and the injectable clock for deterministic timestamps.
"""

from __future__ import annotations

import pytest

from orchestrator.state import (
    ALLOWED_TRANSITIONS,
    DONE,
    FAILED,
    QUEUED,
    RUNNING,
    TERMINAL_STATES,
    VALID_STATES,
    StateError,
    StateLog,
)


class TestStateMachineShape:
    def test_the_four_runtime_states_in_lifecycle_order(self) -> None:
        assert VALID_STATES == (QUEUED, RUNNING, DONE, FAILED)
        assert VALID_STATES == ("queued", "running", "done", "failed")

    def test_done_and_failed_are_terminal(self) -> None:
        assert TERMINAL_STATES == frozenset({DONE, FAILED})
        assert ALLOWED_TRANSITIONS[DONE] == frozenset()
        assert ALLOWED_TRANSITIONS[FAILED] == frozenset()

    def test_allowed_transitions_match_the_documented_machine(self) -> None:
        assert ALLOWED_TRANSITIONS[QUEUED] == frozenset({RUNNING, FAILED})
        assert ALLOWED_TRANSITIONS[RUNNING] == frozenset({QUEUED, DONE, FAILED})

    def test_every_allowed_target_is_a_valid_state(self) -> None:
        for targets in ALLOWED_TRANSITIONS.values():
            assert targets <= set(VALID_STATES)


class TestEnqueue:
    def test_enqueue_records_the_initial_queued_transition(self) -> None:
        log = StateLog(clock=lambda: 42.0)
        transition = log.enqueue("AATM-a", attempt=0, reason="ready task queued")
        assert transition.from_state is None
        assert transition.to_state == QUEUED
        assert transition.attempt == 0
        assert transition.reason == "ready task queued"
        assert transition.timestamp == 42.0
        assert log.state_of("AATM-a") == QUEUED

    def test_enqueue_twice_is_rejected(self) -> None:
        log = StateLog()
        log.enqueue("AATM-a")
        with pytest.raises(StateError, match="already known"):
            log.enqueue("AATM-a")

    def test_enqueue_rejects_an_invalid_attempt_number(self) -> None:
        log = StateLog()
        with pytest.raises(StateError, match="attempt"):
            log.enqueue("AATM-a", attempt=-1)
        with pytest.raises(StateError, match="attempt"):
            log.enqueue("AATM-b", attempt=1.5)  # type: ignore[arg-type]


class TestTransitions:
    def test_full_success_lifecycle(self) -> None:
        log = StateLog()
        log.enqueue("A")
        log.transition("A", RUNNING, attempt=1)
        log.transition("A", DONE, attempt=1, reason="task completed")
        assert [t.to_state for t in log.transitions_for("A")] == [QUEUED, RUNNING, DONE]
        assert log.state_of("A") == DONE

    def test_retry_cycle_returns_to_queued_and_runs_again(self) -> None:
        log = StateLog()
        log.enqueue("A")
        log.transition("A", RUNNING, attempt=1)
        log.transition("A", QUEUED, attempt=1, reason="attempt 1 failed; retrying")
        log.transition("A", RUNNING, attempt=2)
        log.transition("A", FAILED, attempt=2, reason="retry budget exhausted")
        assert [t.to_state for t in log.transitions_for("A")] == [
            QUEUED,
            RUNNING,
            QUEUED,
            RUNNING,
            FAILED,
        ]

    def test_queued_task_can_fail_without_running(self) -> None:
        log = StateLog()
        log.enqueue("A")
        log.transition("A", FAILED, attempt=0, reason="dependency failed")
        assert log.state_of("A") == FAILED

    def test_transition_an_unknown_task_is_rejected(self) -> None:
        log = StateLog()
        with pytest.raises(StateError, match="never enqueued"):
            log.transition("ghost", RUNNING, attempt=1)

    @pytest.mark.parametrize("to_state", ["blocked", "pending", "", "Done"])
    def test_transition_to_an_unknown_state_is_rejected(self, to_state: str) -> None:
        log = StateLog()
        log.enqueue("A")
        with pytest.raises(StateError, match="unknown state"):
            log.transition("A", to_state, attempt=1)  # type: ignore[arg-type]

    @pytest.mark.parametrize(
        ("from_states", "to_state"),
        [
            ((QUEUED,), DONE),  # queued -> done skips running
            ((QUEUED,), QUEUED),  # queued -> queued is a no-op
            ((QUEUED, RUNNING, DONE), RUNNING),  # leaving done
            ((QUEUED, RUNNING, FAILED), QUEUED),  # leaving failed
            ((QUEUED, RUNNING, FAILED), DONE),  # failed -> done
            ((QUEUED, RUNNING), RUNNING),  # running -> running is a no-op
        ],
    )
    def test_illegal_transitions_are_rejected(
        self, from_states: tuple[str, ...], to_state: str
    ) -> None:
        log = StateLog()
        log.enqueue("A")
        for state in from_states[1:]:
            log.transition("A", state, attempt=1)  # type: ignore[arg-type]
        with pytest.raises(StateError, match="illegal transition"):
            log.transition("A", to_state, attempt=1)  # type: ignore[arg-type]

    def test_illegal_transition_leaves_the_log_unchanged(self) -> None:
        log = StateLog()
        log.enqueue("A")
        log.transition("A", RUNNING, attempt=1)
        before = len(log.transitions)
        with pytest.raises(StateError):
            log.transition("A", RUNNING, attempt=1)
        assert len(log.transitions) == before
        assert log.state_of("A") == RUNNING

    def test_negative_attempt_numbers_are_rejected(self) -> None:
        log = StateLog()
        log.enqueue("A")
        with pytest.raises(StateError, match="attempt"):
            log.transition("A", RUNNING, attempt=-1)


class TestIntrospection:
    def test_transitions_for_returns_only_that_task_in_order(self) -> None:
        log = StateLog()
        log.enqueue("A")
        log.enqueue("B")
        log.transition("A", RUNNING, attempt=1)
        log.transition("A", DONE, attempt=1)
        log.transition("B", RUNNING, attempt=1)
        assert [t.task_id for t in log.transitions] == ["A", "B", "A", "A", "B"]
        assert [t.to_state for t in log.transitions_for("A")] == [QUEUED, RUNNING, DONE]
        assert [t.to_state for t in log.transitions_for("B")] == [QUEUED, RUNNING]
        assert log.transitions_for("ghost") == ()

    def test_current_states_is_a_snapshot_not_a_live_view(self) -> None:
        log = StateLog()
        log.enqueue("A")
        snapshot = log.current_states()
        log.transition("A", RUNNING, attempt=1)
        assert snapshot == {"A": QUEUED}
        assert log.current_states() == {"A": RUNNING}

    def test_to_dict_is_json_serializable_and_complete(self) -> None:
        import json

        log = StateLog(clock=lambda: 7.5)
        log.enqueue("A", reason="ready task queued for dispatch")
        log.transition("A", RUNNING, attempt=1)
        payload = json.loads(json.dumps(log.to_dict()))
        assert payload["states"] == {"A": "running"}
        assert len(payload["transitions"]) == 2
        assert payload["transitions"][0] == {
            "task_id": "A",
            "from_state": None,
            "to_state": "queued",
            "attempt": 0,
            "reason": "ready task queued for dispatch",
            "timestamp": 7.5,
        }

    def test_the_clock_is_injectable_for_deterministic_timestamps(self) -> None:
        ticks = iter([1.0, 2.0, 3.0])
        log = StateLog(clock=lambda: next(ticks))
        log.enqueue("A")
        log.transition("A", RUNNING, attempt=1)
        log.transition("A", DONE, attempt=1)
        assert [t.timestamp for t in log.transitions] == [1.0, 2.0, 3.0]

    def test_unknown_task_state_is_none(self) -> None:
        assert StateLog().state_of("ghost") is None
