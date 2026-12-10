"""Unit tests for the room lifecycle and AI turn execution state machine."""

from __future__ import annotations

import pytest

from collabroom.state_machine import (
    InvalidStateTransitionError,
    RoomActionForbiddenError,
    RoomLifecycle,
    RoomStateMachine,
    TurnState,
)


def test_initial_room_state_is_open_and_idle() -> None:
    machine = RoomStateMachine()
    assert machine.lifecycle == RoomLifecycle.OPEN
    assert machine.turn_state == TurnState.IDLE
    assert machine.active_tool is None
    assert machine.snapshot() == {
        "lifecycle": "open",
        "turn_state": "idle",
        "active_tool": None,
    }


def test_lifecycle_open_lock_unlock_and_archive_transitions() -> None:
    machine = RoomStateMachine()
    machine.assert_can_join()
    machine.assert_can_collaborate()

    assert machine.transition_lifecycle(RoomLifecycle.LOCKED) == RoomLifecycle.LOCKED
    with pytest.raises(RoomActionForbiddenError):
        machine.assert_can_join()
    machine.assert_can_collaborate()

    assert machine.transition_lifecycle(RoomLifecycle.OPEN) == RoomLifecycle.OPEN
    machine.assert_can_join()

    assert machine.transition_lifecycle(RoomLifecycle.ARCHIVED) == RoomLifecycle.ARCHIVED
    with pytest.raises(RoomActionForbiddenError):
        machine.assert_can_join()
    with pytest.raises(RoomActionForbiddenError):
        machine.assert_can_collaborate()


def test_archived_lifecycle_is_terminal() -> None:
    machine = RoomStateMachine()
    machine.transition_lifecycle("archived")
    with pytest.raises(InvalidStateTransitionError):
        machine.transition_lifecycle("open")
    with pytest.raises(InvalidStateTransitionError):
        machine.transition_lifecycle("locked")


def test_turn_and_tool_execution_cycle() -> None:
    machine = RoomStateMachine()
    assert machine.begin_turn() == TurnState.THINKING
    assert machine.begin_tool("calculate") == TurnState.RUNNING_TOOL
    assert machine.snapshot() == {
        "lifecycle": "open",
        "turn_state": "running_tool",
        "active_tool": "calculate",
    }
    assert machine.finish_tool() == TurnState.THINKING
    assert machine.active_tool is None
    assert machine.finish_turn() == TurnState.IDLE


def test_rejects_concurrent_turn_or_invalid_tool_transitions() -> None:
    machine = RoomStateMachine()
    with pytest.raises(InvalidStateTransitionError):
        machine.begin_tool("calculate")
    with pytest.raises(InvalidStateTransitionError):
        machine.finish_turn()

    machine.begin_turn()
    with pytest.raises(InvalidStateTransitionError):
        machine.begin_turn()
    with pytest.raises(InvalidStateTransitionError):
        machine.transition_lifecycle(RoomLifecycle.ARCHIVED)

    machine.abort_turn()
    assert machine.turn_state == TurnState.IDLE


def test_archived_room_blocks_starting_ai_turn() -> None:
    machine = RoomStateMachine(lifecycle=RoomLifecycle.ARCHIVED)
    with pytest.raises(RoomActionForbiddenError):
        machine.begin_turn()
