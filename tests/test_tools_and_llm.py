"""Unit tests for workspace tools, OpenAI-compatible + stub LLM backends, and backlog sync."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from collabroom.backlog import BACKLOG_ITEMS, sync_backlog_issues
from collabroom.db import RoomStore
from collabroom.llm import OpenAIChatBackend, StubChatBackend, should_trigger_ai, strip_ai_prefix
from collabroom.tools import (
    ToolContext,
    ToolExecutionError,
    execute_workspace_tool,
    safe_calculate,
)


def test_strip_ai_prefix_and_trigger_rules() -> None:
    assert strip_ai_prefix("@ai hello") == "hello"
    assert strip_ai_prefix("/ai") == "Give a quick workspace summary."
    assert strip_ai_prefix("plain") == "plain"
    assert should_trigger_ai("hi", True) is True
    assert should_trigger_ai("@ai now", False) is True
    assert should_trigger_ai("hello", False) is False


def test_safe_calculate_evaluates_arithmetic_and_functions() -> None:
    assert safe_calculate("(42 * 18) + 244") == "1000"
    assert safe_calculate("sum([10, 20, 30]) / 4") == "15"
    assert safe_calculate("max(3, 9, 5) - abs(-4)") == "5"
    assert safe_calculate("round(22 / 7, 3)") == "3.143"


@pytest.mark.parametrize(
    "unsafe_expr",
    [
        "",
        "__import__('os').system('id')",
        "open('/etc/passwd')",
        "2 ** 5000",
        "10 / 0",
        "[1, 2, 3]",
    ],
)
def test_safe_calculate_rejects_unsafe_or_invalid_inputs(unsafe_expr: str) -> None:
    with pytest.raises(ToolExecutionError):
        safe_calculate(unsafe_expr)


async def test_scratchpad_and_file_excerpt_tools(tmp_path: Path) -> None:
    store = RoomStore(tmp_path / "tools.db")
    uploads = tmp_path / "uploads"
    room, host = store.create_room(name="Design Sync", host_name="Alice")
    seen_revisions: list[int] = []

    async def on_pad(updated_room: dict[str, Any]) -> None:
        seen_revisions.append(updated_room["scratchpad_revision"])

    ctx = ToolContext(
        room_id=room["id"],
        actor_name=host["display_name"],
        store=store,
        upload_dir=uploads,
        max_scratchpad_chars=300,
        on_scratchpad_updated=on_pad,
    )

    write_out = json.loads(
        await execute_workspace_tool(
            "write_scratchpad",
            {"content": "- Action item: ship MVP", "mode": "append"},
            ctx,
        )
    )
    assert write_out["status"] == "updated"
    assert write_out["revision"] == 2
    assert seen_revisions == [2]

    read_out = json.loads(await execute_workspace_tool("read_scratchpad", {}, ctx))
    assert "- Action item: ship MVP" in read_out["content"]

    with pytest.raises(ToolExecutionError, match="max length"):
        await execute_workspace_tool(
            "write_scratchpad",
            {"content": "x" * 500, "mode": "replace"},
            ctx,
        )

    room_dir = uploads / room["id"]
    room_dir.mkdir(parents=True, exist_ok=True)
    sample_file = room_dir / "f1_notes.txt"
    sample_file.write_text("Quarterly revenue target: 250000\n", encoding="utf-8")
    store.add_file(
        file_id="f1",
        room_id=room["id"],
        uploader_id=host["id"],
        uploader_name="Alice",
        filename="notes.txt",
        content_type="text/plain",
        size_bytes=sample_file.stat().st_size,
        storage_path=str(sample_file),
    )

    excerpt_out = json.loads(
        await execute_workspace_tool("read_file_excerpt", {"filename_or_id": "notes.txt"}, ctx)
    )
    assert "Quarterly revenue target: 250000" in excerpt_out["excerpt"]

    outside_file = tmp_path / "secret.txt"
    outside_file.write_text("outside-room", encoding="utf-8")
    store.add_file(
        file_id="bad1",
        room_id=room["id"],
        uploader_id=host["id"],
        uploader_name="Alice",
        filename="escape.txt",
        content_type="text/plain",
        size_bytes=12,
        storage_path=str(outside_file),
    )
    with pytest.raises(ToolExecutionError, match="containment"):
        await execute_workspace_tool("read_file_excerpt", {"filename_or_id": "bad1"}, ctx)

    listed = json.loads(await execute_workspace_tool("list_files", {}, ctx))
    assert listed["count"] >= 1
    summary = json.loads(await execute_workspace_tool("room_summary", {}, ctx))
    assert summary["room_name"] == "Design Sync"
    assert summary["file_count"] >= 1


async def test_stub_backend_runs_calculation_and_scratchpad_tools(tmp_path: Path) -> None:
    store = RoomStore(tmp_path / "stub.db")
    room, _ = store.create_room(name="Sprint", host_name="Alice")
    ctx = ToolContext(
        room_id=room["id"],
        actor_name="Alice",
        store=store,
        upload_dir=tmp_path / "uploads",
    )
    stub = StubChatBackend()
    executed: list[str] = []

    async def runner(name: str, args: dict[str, Any]) -> tuple[str, str]:
        executed.append(name)
        return "completed", await execute_workspace_tool(name, args, ctx)

    result = await stub.run_turn(
        prompt="@ai calculate (42 * 18) + 244 and write a note to the scratchpad",
        sender_name="Alice",
        recent_messages=[],
        available_files=[],
        run_tool=runner,
    )
    assert executed == ["calculate", "write_scratchpad"]
    assert "1000" in result.content
    updated_room = store.get_room(room["id"])
    assert updated_room is not None
    assert "1000" in updated_room["scratchpad_content"]


async def test_openai_compatible_backend_executes_tool_call_roundtrip() -> None:
    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        body = json.loads(request.content.decode("utf-8"))
        assert request.headers["Authorization"] == "Bearer test-local-key"
        if call_count == 1:
            assert any(t["function"]["name"] == "calculate" for t in body["tools"])
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call_calc_1",
                                        "type": "function",
                                        "function": {
                                            "name": "calculate",
                                            "arguments": json.dumps({"expression": "19 * 4"}),
                                        },
                                    }
                                ],
                            }
                        }
                    ]
                },
            )
        tool_msgs = [m for m in body["messages"] if m.get("role") == "tool"]
        assert len(tool_msgs) == 1
        assert "76" in tool_msgs[0]["content"]
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "The product of 19 and 4 is 76.",
                        }
                    }
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as mock_client:
        backend = OpenAIChatBackend(
            api_key="test-local-key",
            base_url="https://mock-llm.local/v1",
            model="local-test-model",
            http_client=mock_client,
        )

        async def runner(name: str, args: dict[str, Any]) -> tuple[str, str]:
            assert name == "calculate"
            return "completed", json.dumps({"expression": args["expression"], "result": "76"})

        turn = await backend.run_turn(
            prompt="What is 19 * 4?",
            sender_name="Bob",
            recent_messages=[],
            available_files=[],
            run_tool=runner,
        )
        assert call_count == 2
        assert turn.content == "The product of 19 and 4 is 76."
        assert len(turn.tool_outputs) == 1


def test_backlog_sync_is_complete_and_idempotent() -> None:
    assert len(BACKLOG_ITEMS) == 15
    calls: list[tuple[str, str, dict[str, object] | None]] = []

    def fake_requester(
        method: str, url: str, payload: dict[str, object] | None, token: str
    ) -> object:
        assert token == "fake-gh-token"
        calls.append((method, url, payload))
        if method == "GET":
            return [{"number": 1, "title": BACKLOG_ITEMS[0].title}]
        assert payload is not None
        assert payload["labels"] == ["enhancement"]
        return {"number": len(calls), "html_url": "https://github.com/example/repo/issues/2"}

    results = sync_backlog_issues(
        repo="example/repo",
        token="fake-gh-token",
        requester=fake_requester,
    )
    assert results[0]["action"] == "skipped"
    created = [r for r in results if r["action"] == "created"]
    assert len(created) == 14
