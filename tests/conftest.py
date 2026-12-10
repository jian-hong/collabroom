"""Shared pytest fixtures including an ephemeral live Uvicorn server for httpx + websockets."""

from __future__ import annotations

import asyncio
import socket
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi import FastAPI

from collabroom.app import create_app
from collabroom.config import Settings


@dataclass(slots=True)
class LiveServer:
    http_url: str
    ws_url: str
    settings: Settings
    app: FastAPI


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    return Settings(
        database_path=tmp_path / "collabroom_test.db",
        upload_dir=tmp_path / "uploads",
        secret_key="integration-test-secret-key-0123456789",
        token_ttl_seconds=3600,
        max_upload_bytes=4096,
        max_scratchpad_chars=4096,
        llm_mode="stub",
    )


@pytest.fixture
async def live_server(test_settings: Settings) -> AsyncIterator[LiveServer]:
    app = create_app(test_settings)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(64)
    port = sock.getsockname()[1]

    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="error", ws="websockets-sansio"
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve(sockets=[sock]))

    http_url = f"http://127.0.0.1:{port}"
    ws_url = f"ws://127.0.0.1:{port}"

    async with httpx.AsyncClient(base_url=http_url) as client:
        for _ in range(50):
            try:
                resp = await client.get("/api/health")
                if resp.status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.02)
        else:
            server.should_exit = True
            await task
            sock.close()
            raise RuntimeError("Live Uvicorn server failed to start in test fixture.")

    try:
        yield LiveServer(http_url=http_url, ws_url=ws_url, settings=test_settings, app=app)
    finally:
        server.should_exit = True
        await task
        sock.close()
