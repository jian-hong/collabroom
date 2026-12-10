"""In-memory WebSocket connection hub, live presence tracker, and per-room state coordination."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any

from fastapi import WebSocket

from collabroom.db import RoomStore
from collabroom.state_machine import RoomLifecycle, RoomStateMachine


@dataclass(slots=True)
class ConnectedClient:
    websocket: WebSocket
    participant_id: str
    display_name: str
    role: str


@dataclass
class _RoomRuntime:
    machine: RoomStateMachine
    turn_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    clients: dict[int, ConnectedClient] = field(default_factory=dict)


class RoomHub:
    """Coordinates live WebSocket fan-out, presence state, and room state machines."""

    def __init__(self, store: RoomStore) -> None:
        self._store = store
        self._rooms: dict[str, _RoomRuntime] = {}

    def _ensure_room(self, room_id: str) -> _RoomRuntime:
        runtime = self._rooms.get(room_id)
        if runtime is None:
            room = self._store.get_room(room_id)
            lifecycle = (
                RoomLifecycle(room["lifecycle_state"])
                if room and room.get("lifecycle_state")
                else RoomLifecycle.OPEN
            )
            runtime = _RoomRuntime(machine=RoomStateMachine(lifecycle=lifecycle))
            self._rooms[room_id] = runtime
        return runtime

    def get_machine(self, room_id: str) -> RoomStateMachine:
        return self._ensure_room(room_id).machine

    def get_turn_lock(self, room_id: str) -> asyncio.Lock:
        return self._ensure_room(room_id).turn_lock

    def register(
        self,
        *,
        room_id: str,
        websocket: WebSocket,
        participant_id: str,
        display_name: str,
        role: str,
    ) -> None:
        runtime = self._ensure_room(room_id)
        runtime.clients[id(websocket)] = ConnectedClient(
            websocket=websocket,
            participant_id=participant_id,
            display_name=display_name,
            role=role,
        )

    def unregister(self, *, room_id: str, websocket: WebSocket) -> None:
        runtime = self._rooms.get(room_id)
        if runtime is not None:
            runtime.clients.pop(id(websocket), None)

    def online_participant_ids(self, room_id: str) -> set[str]:
        runtime = self._rooms.get(room_id)
        if runtime is None:
            return set()
        return {client.participant_id for client in runtime.clients.values()}

    def presence_list(self, room_id: str) -> list[dict[str, Any]]:
        online_ids = self.online_participant_ids(room_id)
        participants = self._store.list_participants(room_id)
        return [
            {
                "id": p["id"],
                "display_name": p["display_name"],
                "role": p["role"],
                "joined_at": p["joined_at"],
                "online": p["id"] in online_ids,
            }
            for p in participants
        ]

    async def broadcast(self, room_id: str, event: dict[str, Any]) -> None:
        runtime = self._rooms.get(room_id)
        if runtime is None or not runtime.clients:
            return

        snapshot = list(runtime.clients.items())
        stale_keys: list[int] = []

        async def _send(key: int, client: ConnectedClient) -> None:
            try:
                await client.websocket.send_json(event)
            except Exception:
                stale_keys.append(key)

        await asyncio.gather(*(_send(k, c) for k, c in snapshot), return_exceptions=True)
        for key in stale_keys:
            runtime.clients.pop(key, None)
