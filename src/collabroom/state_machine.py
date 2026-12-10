"""Explicit room lifecycle and AI turn execution state machine."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class RoomLifecycle(StrEnum):
    OPEN = "open"
    LOCKED = "locked"
    ARCHIVED = "archived"


class TurnState(StrEnum):
    IDLE = "idle"
    THINKING = "thinking"
    RUNNING_TOOL = "running_tool"


class InvalidStateTransitionError(ValueError):
    """Raised when an invalid lifecycle or execution state transition is attempted."""


class RoomActionForbiddenError(PermissionError):
    """Raised when the current room state forbids an operation."""


_ALLOWED_LIFECYCLE_TRANSITIONS: dict[RoomLifecycle, set[RoomLifecycle]] = {
    RoomLifecycle.OPEN: {RoomLifecycle.LOCKED, RoomLifecycle.ARCHIVED},
    RoomLifecycle.LOCKED: {RoomLifecycle.OPEN, RoomLifecycle.ARCHIVED},
    RoomLifecycle.ARCHIVED: set(),
}


@dataclass(slots=True)
class RoomStateMachine:
    lifecycle: RoomLifecycle = RoomLifecycle.OPEN
    turn_state: TurnState = TurnState.IDLE
    active_tool: str | None = None

    def transition_lifecycle(self, target: RoomLifecycle | str) -> RoomLifecycle:
        next_state = RoomLifecycle(target)
        if next_state == self.lifecycle:
            return self.lifecycle
        allowed = _ALLOWED_LIFECYCLE_TRANSITIONS[self.lifecycle]
        if next_state not in allowed:
            raise InvalidStateTransitionError(
                f"Cannot transition room lifecycle from {self.lifecycle} to {next_state}."
            )
        if next_state == RoomLifecycle.ARCHIVED and self.turn_state != TurnState.IDLE:
            raise InvalidStateTransitionError(
                "Cannot archive room while an AI turn or tool call is active."
            )
        self.lifecycle = next_state
        return self.lifecycle

    def assert_can_join(self) -> None:
        if self.lifecycle != RoomLifecycle.OPEN:
            raise RoomActionForbiddenError(
                f"Room is {self.lifecycle} and is not accepting new invite joins."
            )

    def assert_can_collaborate(self) -> None:
        if self.lifecycle == RoomLifecycle.ARCHIVED:
            raise RoomActionForbiddenError("Room is archived and read-only.")

    def begin_turn(self) -> TurnState:
        self.assert_can_collaborate()
        if self.turn_state != TurnState.IDLE:
            raise InvalidStateTransitionError(
                f"Cannot start AI turn while room is in {self.turn_state} state."
            )
        self.turn_state = TurnState.THINKING
        self.active_tool = None
        return self.turn_state

    def begin_tool(self, tool_name: str) -> TurnState:
        self.assert_can_collaborate()
        if not tool_name.strip():
            raise ValueError("tool_name must be non-empty.")
        if self.turn_state != TurnState.THINKING:
            raise InvalidStateTransitionError(
                f"Cannot start tool '{tool_name}' from {self.turn_state} state."
            )
        self.turn_state = TurnState.RUNNING_TOOL
        self.active_tool = tool_name.strip()
        return self.turn_state

    def finish_tool(self) -> TurnState:
        if self.turn_state != TurnState.RUNNING_TOOL:
            raise InvalidStateTransitionError(f"Cannot finish tool from {self.turn_state} state.")
        self.turn_state = TurnState.THINKING
        self.active_tool = None
        return self.turn_state

    def finish_turn(self) -> TurnState:
        if self.turn_state != TurnState.THINKING:
            raise InvalidStateTransitionError(f"Cannot finish turn from {self.turn_state} state.")
        self.turn_state = TurnState.IDLE
        self.active_tool = None
        return self.turn_state

    def abort_turn(self) -> TurnState:
        self.turn_state = TurnState.IDLE
        self.active_tool = None
        return self.turn_state

    def snapshot(self) -> dict[str, str | None]:
        return {
            "lifecycle": str(self.lifecycle),
            "turn_state": str(self.turn_state),
            "active_tool": self.active_tool,
        }
