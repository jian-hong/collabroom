"""HTTP 429, export, CLI, and config tests."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport

from collabroom.app import create_app, sanitize_filename
from collabroom.cli import main
from collabroom.config import Settings, load_or_create_secret
from collabroom.db import RoomStore
from collabroom.export import export_room_transcript
from collabroom.rate_limit import RoomRateLimiter, TokenBucket


def test_sanitize_filename_strips_paths_and_empty_names() -> None:
    assert sanitize_filename("../etc/passwd") == "passwd"
    assert sanitize_filename(None) == "upload.bin"
    assert sanitize_filename("...") == "upload.bin"
    assert sanitize_filename("ok-file_1.txt") == "ok-file_1.txt"


def test_settings_from_env_stub_and_openai(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("COLLABROOM_DB_PATH", str(tmp_path / "room.db"))
    monkeypatch.setenv("COLLABROOM_SECRET_KEY", "test-secret")
    monkeypatch.setenv("COLLABROOM_LLM_MODE", "stub")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    stub = Settings.from_env()
    assert stub.effective_llm_mode == "stub"

    monkeypatch.setenv("COLLABROOM_LLM_MODE", "auto")
    monkeypatch.setenv("OPENAI_API_KEY", "local-test-key")
    auto = Settings.from_env()
    assert auto.effective_llm_mode == "openai"

    monkeypatch.setenv("COLLABROOM_LLM_MODE", "openai")
    forced = Settings.from_env()
    assert forced.effective_llm_mode == "openai"

    monkeypatch.setenv("COLLABROOM_LLM_MODE", "nope")
    fallback = Settings.from_env()
    assert fallback.llm_mode == "auto"


def test_secret_file_is_stable_across_from_env_calls(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "data" / "room.db"
    monkeypatch.setenv("COLLABROOM_DB_PATH", str(db_path))
    monkeypatch.delenv("COLLABROOM_SECRET_KEY", raising=False)
    first = Settings.from_env().secret_key
    second = Settings.from_env().secret_key
    third = load_or_create_secret(db_path)
    assert first == second == third
    assert (tmp_path / "data" / ".collabroom_secret").is_file()


def test_cli_invokes_uvicorn(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_run(*args: object, **kwargs: object) -> None:
        captured["args"] = args
        captured["kwargs"] = kwargs

    monkeypatch.setattr("collabroom.cli.uvicorn.run", fake_run)
    main(["--host", "0.0.0.0", "--port", "9001"])
    assert captured["kwargs"]["host"] == "0.0.0.0"
    assert captured["kwargs"]["port"] == 9001
    assert captured["kwargs"]["factory"] is True


def test_token_bucket_rejects_invalid_constructor_values() -> None:
    with pytest.raises(ValueError):
        TokenBucket(rate_per_second=0, burst=1)
    with pytest.raises(ValueError):
        TokenBucket(rate_per_second=1, burst=0)
    bucket = TokenBucket(rate_per_second=1, burst=1)
    with pytest.raises(ValueError):
        bucket.consume(now=1.0, tokens=0)
    limiter = RoomRateLimiter()
    with pytest.raises(ValueError):
        limiter.check(room_id="r", participant_id="p", action="nope", now=1.0)


def test_token_bucket_allows_burst_then_blocks_until_refill() -> None:
    bucket = TokenBucket(rate_per_second=2.0, burst=2.0)
    assert bucket.consume(now=100.0).allowed is True
    assert bucket.consume(now=100.0).allowed is True
    third = bucket.consume(now=100.0)
    assert third.allowed is False
    assert third.retry_after_seconds == pytest.approx(0.5)
    assert bucket.consume(now=100.6).allowed is True


def test_room_rate_limiter_is_keyed_per_participant_and_action() -> None:
    limiter = RoomRateLimiter(
        message_rate=1.0,
        message_burst=1.0,
        ai_rate=1.0,
        ai_burst=1.0,
        upload_rate=1.0,
        upload_burst=1.0,
    )
    now = 10.0
    assert limiter.check(room_id="r1", participant_id="alice", action="message", now=now).allowed
    assert not limiter.check(
        room_id="r1", participant_id="alice", action="message", now=now
    ).allowed
    assert limiter.check(room_id="r1", participant_id="bob", action="message", now=now).allowed
    assert limiter.check(room_id="r1", participant_id="alice", action="ai", now=now).allowed


def test_export_markdown_and_json_include_scratchpad_and_tools(tmp_path: Path) -> None:
    store = RoomStore(tmp_path / "export.db")
    room, host = store.create_room(name="Export Room", host_name="Alice")
    store.add_message(
        room_id=room["id"],
        sender_id=host["id"],
        sender_name="Alice",
        sender_kind="user",
        content="@ai calculate 2 + 2",
    )
    started = store.create_tool_call(
        room_id=room["id"],
        triggered_by="Alice",
        tool_name="calculate",
        arguments_json='{"expression":"2 + 2"}',
    )
    store.complete_tool_call(
        started["id"], status="completed", output_text='{"result":"4"}', duration_ms=12
    )
    md_name, md_type, md_body = export_room_transcript(store, room["id"], "md")
    json_name, json_type, json_body = export_room_transcript(store, room["id"], "json")
    assert md_name.endswith(".md")
    assert json_name.endswith(".json")
    assert "text/markdown" in md_type
    assert "application/json" in json_type
    assert "Export Room" in md_body
    assert "calculate" in md_body
    assert "4" in json_body
    empty_room, _ = store.create_room(name="Empty", host_name="Pat")
    _, _, empty_md = export_room_transcript(store, empty_room["id"], "md")
    assert "No files uploaded" in empty_md


async def test_http_export_json_and_message_rate_limit(tmp_path: Path) -> None:
    settings = Settings(
        database_path=tmp_path / "http.db",
        upload_dir=tmp_path / "uploads",
        secret_key="http-rate-secret-key-0123456789",
        llm_mode="stub",
        message_rate=1.0,
        message_burst=1.0,
        ai_rate=1.0,
        ai_burst=1.0,
        upload_rate=1.0,
        upload_burst=1.0,
    )
    app = create_app(settings)
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = (
            await client.post("/api/rooms", json={"name": "Rate Room", "display_name": "Alice"})
        ).json()
        room_id = created["room"]["id"]
        headers = {"Authorization": f"Bearer {created['token']}"}

        exported = await client.get(f"/api/rooms/{room_id}/export?format=json", headers=headers)
        assert exported.status_code == 200
        assert exported.json()["room"]["name"] == "Rate Room"

        bad_fmt = await client.get(f"/api/rooms/{room_id}/export?format=xml", headers=headers)
        assert bad_fmt.status_code == 422

        first = await client.post(
            f"/api/rooms/{room_id}/messages",
            headers=headers,
            json={"content": "hello", "ask_ai": False},
        )
        second = await client.post(
            f"/api/rooms/{room_id}/messages",
            headers=headers,
            json={"content": "too many", "ask_ai": False},
        )
        assert first.status_code == 201
        assert second.status_code == 429
        assert second.json()["detail"]["error"] == "rate_limited"
        assert "Retry-After" in second.headers
