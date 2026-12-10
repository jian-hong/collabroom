"""Integration tests for REST endpoints and multiplayer WebSockets using httpx and websockets."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
import websockets
from websockets.exceptions import ConnectionClosed

from tests.conftest import LiveServer


async def _recv_until(
    ws: Any, predicate: Any, *, timeout: float = 5.0
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    seen: list[dict[str, Any]] = []
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TimeoutError(f"Timed out waiting for matching event; seen={seen}")
        raw = await asyncio.wait_for(ws.recv(), timeout=remaining)
        event = json.loads(raw)
        seen.append(event)
        if predicate(event):
            return event, seen


async def test_create_join_and_lock_room_lifecycle(live_server: LiveServer) -> None:
    async with httpx.AsyncClient(base_url=live_server.http_url) as client:
        create_resp = await client.post(
            "/api/rooms",
            json={"name": "Architecture Room", "display_name": "Alice"},
        )
        assert create_resp.status_code == 201
        created = create_resp.json()
        room_id = created["room"]["id"]
        invite_code = created["room"]["invite_code"]
        host_token = created["token"]

        bad_join = await client.post(
            "/api/rooms/join",
            json={"invite_code": "ZZZZ-9999", "display_name": "Eve"},
        )
        assert bad_join.status_code == 404

        join_resp = await client.post(
            "/api/rooms/join",
            json={"invite_code": invite_code.lower().replace("-", ""), "display_name": "Bob"},
        )
        assert join_resp.status_code == 200
        member_token = join_resp.json()["token"]

        forbidden_lock = await client.patch(
            f"/api/rooms/{room_id}/lifecycle",
            headers={"Authorization": f"Bearer {member_token}"},
            json={"lifecycle": "locked"},
        )
        assert forbidden_lock.status_code == 403

        lock_resp = await client.patch(
            f"/api/rooms/{room_id}/lifecycle",
            headers={"Authorization": f"Bearer {host_token}"},
            json={"lifecycle": "locked"},
        )
        assert lock_resp.status_code == 200
        assert lock_resp.json()["state"]["lifecycle"] == "locked"

        blocked_join = await client.post(
            "/api/rooms/join",
            json={"invite_code": invite_code, "display_name": "Charlie"},
        )
        assert blocked_join.status_code == 403


async def test_websocket_join_presence_and_shared_chat(live_server: LiveServer) -> None:
    async with httpx.AsyncClient(base_url=live_server.http_url) as client:
        created = (
            await client.post(
                "/api/rooms", json={"name": "Multiplayer Chat", "display_name": "Alice"}
            )
        ).json()
        room_id = created["room"]["id"]
        alice_token = created["token"]
        joined = (
            await client.post(
                "/api/rooms/join",
                json={"invite_code": created["room"]["invite_code"], "display_name": "Bob"},
            )
        ).json()
        bob_token = joined["token"]

    alice_url = f"{live_server.ws_url}/ws/rooms/{room_id}?token={alice_token}"
    bob_url = f"{live_server.ws_url}/ws/rooms/{room_id}?token={bob_token}"

    async with websockets.connect(alice_url) as ws_alice:
        snap_alice, _ = await _recv_until(ws_alice, lambda e: e["type"] == "room.snapshot")
        assert snap_alice["you"]["display_name"] == "Alice"

        async with websockets.connect(bob_url) as ws_bob:
            await _recv_until(ws_bob, lambda e: e["type"] == "room.snapshot")
            presence_evt, _ = await _recv_until(
                ws_alice,
                lambda e: (
                    e["type"] == "presence.updated"
                    and sum(1 for p in e["participants"] if p["online"]) == 2
                ),
            )
            online_names = {p["display_name"] for p in presence_evt["participants"] if p["online"]}
            assert online_names == {"Alice", "Bob"}

            await ws_alice.send(json.dumps({"type": "ping"}))
            await _recv_until(ws_alice, lambda e: e["type"] == "pong")
            await ws_alice.send(
                json.dumps(
                    {"type": "chat.send", "content": "Hey Bob, ready to review?", "ask_ai": False}
                )
            )
            bob_msg_evt, _ = await _recv_until(
                ws_bob,
                lambda e: (
                    e["type"] == "chat.message"
                    and e["message"]["sender_name"] == "Alice"
                    and "ready to review" in e["message"]["content"]
                ),
            )
            assert bob_msg_evt["message"]["sender_kind"] == "user"

        after_leave, _ = await _recv_until(
            ws_alice,
            lambda e: (
                e["type"] == "presence.updated"
                and sum(1 for p in e["participants"] if p["online"]) == 1
            ),
        )
        still_online = [p["display_name"] for p in after_leave["participants"] if p["online"]]
        assert still_online == ["Alice"]


async def test_both_participants_see_live_tool_calls_and_scratchpad_sync(
    live_server: LiveServer,
) -> None:
    async with httpx.AsyncClient(base_url=live_server.http_url) as client:
        created = (
            await client.post(
                "/api/rooms", json={"name": "Tool Visibility", "display_name": "Alice"}
            )
        ).json()
        room_id = created["room"]["id"]
        alice_token = created["token"]
        bob_token = (
            await client.post(
                "/api/rooms/join",
                json={"invite_code": created["room"]["invite_code"], "display_name": "Bob"},
            )
        ).json()["token"]

    alice_url = f"{live_server.ws_url}/ws/rooms/{room_id}?token={alice_token}"
    bob_url = f"{live_server.ws_url}/ws/rooms/{room_id}?token={bob_token}"

    async with websockets.connect(alice_url) as ws_alice, websockets.connect(bob_url) as ws_bob:
        await _recv_until(ws_alice, lambda e: e["type"] == "room.snapshot")
        await _recv_until(ws_bob, lambda e: e["type"] == "room.snapshot")

        await ws_alice.send(
            json.dumps(
                {
                    "type": "chat.send",
                    "content": "@ai calculate (42 * 18) + 244 and write summary to scratchpad",
                    "ask_ai": True,
                }
            )
        )

        _, alice_events = await _recv_until(
            ws_alice,
            lambda e: e["type"] == "chat.message" and e["message"]["sender_kind"] == "assistant",
        )
        bob_ai_msg, bob_events = await _recv_until(
            ws_bob,
            lambda e: e["type"] == "chat.message" and e["message"]["sender_kind"] == "assistant",
        )

        alice_tools = [
            e["tool_call"]["tool_name"] for e in alice_events if e["type"] == "tool.completed"
        ]
        bob_tools = [
            e["tool_call"]["tool_name"] for e in bob_events if e["type"] == "tool.completed"
        ]
        assert alice_tools == ["calculate", "write_scratchpad"]
        assert bob_tools == ["calculate", "write_scratchpad"]
        assert "1000" in bob_ai_msg["message"]["content"]
        assert any(e["type"] == "scratchpad.updated" for e in bob_events)


async def test_file_upload_cap_download_and_live_broadcast(live_server: LiveServer) -> None:
    async with httpx.AsyncClient(base_url=live_server.http_url) as client:
        created = (
            await client.post("/api/rooms", json={"name": "Files Room", "display_name": "Alice"})
        ).json()
        room_id = created["room"]["id"]
        token = created["token"]
        headers = {"Authorization": f"Bearer {token}"}

        async with websockets.connect(
            f"{live_server.ws_url}/ws/rooms/{room_id}?token={token}"
        ) as ws:
            await _recv_until(ws, lambda e: e["type"] == "room.snapshot")

            too_large = await client.post(
                f"/api/rooms/{room_id}/files",
                headers=headers,
                files={"file": ("huge.bin", b"x" * 5000, "application/octet-stream")},
            )
            assert too_large.status_code == 413

            valid_payload = b"metric,value\nlatency_ms,42\n"
            uploaded = await client.post(
                f"/api/rooms/{room_id}/files",
                headers=headers,
                files={"file": ("../metrics.csv", valid_payload, "text/csv")},
            )
            assert uploaded.status_code == 201
            file_meta = uploaded.json()["file"]
            assert file_meta["filename"] == "metrics.csv"
            assert file_meta["size_bytes"] == len(valid_payload)

            ws_file_evt, _ = await _recv_until(ws, lambda e: e["type"] == "file.uploaded")
            assert ws_file_evt["file"]["id"] == file_meta["id"]

            downloaded = await client.get(
                f"/api/rooms/{room_id}/files/{file_meta['id']}?token={token}"
            )
            assert downloaded.status_code == 200
            assert downloaded.content == valid_payload


async def test_static_frontend_and_health_endpoints(live_server: LiveServer) -> None:
    async with httpx.AsyncClient(base_url=live_server.http_url) as client:
        health = await client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["llm_mode"] == "stub"

        index = await client.get("/")
        assert index.status_code == 200
        assert "collabroom" in index.text
        assert "/static/app.js" in index.text

        script = await client.get("/static/app.js")
        assert script.status_code == 200
        assert "WebSocket" in script.text


async def test_websocket_rejects_invalid_token(live_server: LiveServer) -> None:
    async with httpx.AsyncClient(base_url=live_server.http_url) as client:
        created = (
            await client.post("/api/rooms", json={"name": "Auth Check", "display_name": "Alice"})
        ).json()
        room_id = created["room"]["id"]

    with pytest.raises(ConnectionClosed) as exc_info:
        async with websockets.connect(
            f"{live_server.ws_url}/ws/rooms/{room_id}?token=invalid.token.value"
        ) as ws:
            await ws.recv()
    assert exc_info.value.rcvd is not None
    assert exc_info.value.rcvd.code == 4401
