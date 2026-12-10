#!/usr/bin/env python3
"""Measure collabroom offline-stub HTTP and WebSocket latency. Zero API keys."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import socket
import statistics
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import uvicorn
import websockets

from collabroom.app import create_app
from collabroom.config import Settings

ROOT = Path(__file__).resolve().parents[1]


def percentile(values: list[float], pct: float) -> float:
    if not values:
        raise ValueError("Cannot compute percentile of an empty series.")
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (len(ordered) - 1) * (pct / 100.0)
    low = int(rank)
    high = min(len(ordered) - 1, low + 1)
    weight = rank - low
    return ordered[low] * (1.0 - weight) + ordered[high] * weight


def summarize(name: str, samples_ms: list[float]) -> dict[str, Any]:
    return {
        "name": name,
        "n": len(samples_ms),
        "min_ms": min(samples_ms),
        "p50_ms": percentile(samples_ms, 50),
        "p95_ms": percentile(samples_ms, 95),
        "max_ms": max(samples_ms),
        "mean_ms": statistics.fmean(samples_ms),
        "samples_ms": samples_ms,
    }


async def timed(coro: Any) -> tuple[Any, float]:
    start = time.perf_counter()
    result = await coro
    return result, (time.perf_counter() - start) * 1000.0


async def run_benchmark(rounds: int) -> dict[str, Any]:
    tmp = Path(tempfile.mkdtemp(prefix="collabroom-bench-"))
    settings = Settings(
        database_path=tmp / "bench.db",
        upload_dir=tmp / "uploads",
        secret_key="benchmark-secret-key-not-for-production",
        llm_mode="stub",
        message_rate=1000.0,
        message_burst=1000.0,
        ai_rate=1000.0,
        ai_burst=1000.0,
        upload_rate=1000.0,
        upload_burst=1000.0,
    )
    app = create_app(settings)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    port = sock.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error", ws="websockets-sansio")
    )
    task = asyncio.create_task(server.serve(sockets=[sock]))
    http_url = f"http://127.0.0.1:{port}"
    ws_url = f"ws://127.0.0.1:{port}"

    health_ms: list[float] = []
    create_ms: list[float] = []
    join_ms: list[float] = []
    ai_turn_ms: list[float] = []
    ws_fanout_ms: list[float] = []

    try:
        async with httpx.AsyncClient(base_url=http_url, timeout=20.0) as client:
            for _ in range(40):
                try:
                    resp = await client.get("/api/health")
                    if resp.status_code == 200:
                        break
                except httpx.HTTPError:
                    await asyncio.sleep(0.02)
            else:
                raise RuntimeError("Benchmark server failed to start.")

            for _ in range(rounds):
                _, elapsed = await timed(client.get("/api/health"))
                health_ms.append(elapsed)

            created = None
            for i in range(rounds):
                payload = {"name": f"Bench Room {i}", "display_name": "Alice"}
                resp, elapsed = await timed(client.post("/api/rooms", json=payload))
                resp.raise_for_status()
                create_ms.append(elapsed)
                created = resp.json()

            assert created is not None
            room_id = created["room"]["id"]
            invite = created["room"]["invite_code"]
            host_token = created["token"]

            for i in range(rounds):
                payload = {"invite_code": invite, "display_name": f"Member{i}"}
                resp, elapsed = await timed(client.post("/api/rooms/join", json=payload))
                resp.raise_for_status()
                join_ms.append(elapsed)

            headers = {"Authorization": f"Bearer {host_token}"}
            for _ in range(rounds):
                resp, elapsed = await timed(
                    client.post(
                        f"/api/rooms/{room_id}/messages",
                        headers=headers,
                        json={
                            "content": (
                                "@ai calculate (42 * 18) + 244 and write sprint "
                                "capacity to scratchpad"
                            ),
                            "ask_ai": True,
                        },
                    )
                )
                resp.raise_for_status()
                ai_turn_ms.append(elapsed)

            member = (
                await client.post(
                    "/api/rooms/join",
                    json={"invite_code": invite, "display_name": "FanoutBob"},
                )
            ).json()
            alice_ws = await websockets.connect(f"{ws_url}/ws/rooms/{room_id}?token={host_token}")
            bob_ws = await websockets.connect(
                f"{ws_url}/ws/rooms/{room_id}?token={member['token']}"
            )
            await alice_ws.recv()
            await bob_ws.recv()
            for _ in range(rounds):
                started = time.perf_counter()
                await alice_ws.send(
                    json.dumps({"type": "chat.send", "content": "sync ping", "ask_ai": False})
                )
                while True:
                    raw = await asyncio.wait_for(bob_ws.recv(), timeout=5.0)
                    event = json.loads(raw)
                    if (
                        event.get("type") == "chat.message"
                        and event.get("message", {}).get("content") == "sync ping"
                    ):
                        break
                ws_fanout_ms.append((time.perf_counter() - started) * 1000.0)
            await alice_ws.close()
            await bob_ws.close()
    finally:
        server.should_exit = True
        await task
        sock.close()

    metrics = [
        summarize("GET /api/health", health_ms),
        summarize("POST /api/rooms (create)", create_ms),
        summarize("POST /api/rooms/join", join_ms),
        summarize("POST /api/rooms/{id}/messages ask_ai stub turn", ai_turn_ms),
        summarize("WebSocket chat fan-out Alice -> Bob", ws_fanout_ms),
    ]
    uname = platform.uname()
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "command": "python benchmarks/run_bench.py --rounds 20",
        "hardware": {
            "system": uname.system,
            "release": uname.release,
            "machine": uname.machine,
            "processor": uname.processor or platform.processor(),
            "python": platform.python_version(),
            "cpu_count": os.cpu_count(),
            "note": (
                "Single-process local loopback on the machine that ran this script. "
                "Not a multi-region production SLA."
            ),
        },
        "config": {
            "llm_mode": "stub",
            "openai_api_key_set": False,
            "rounds": rounds,
        },
        "metrics": metrics,
    }


def render_chart(payload: dict[str, Any], png_path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    labels = [m["name"] for m in payload["metrics"]]
    p50 = [m["p50_ms"] for m in payload["metrics"]]
    p95 = [m["p95_ms"] for m in payload["metrics"]]
    fig, ax = plt.subplots(figsize=(10.5, 4.8))
    x = range(len(labels))
    width = 0.38
    ax.bar([i - width / 2 for i in x], p50, width=width, label="p50 ms")
    ax.bar([i + width / 2 for i in x], p95, width=width, label="p95 ms")
    ax.set_xticks(list(x))
    ax.set_xticklabels(
        [
            "health",
            "create room",
            "join room",
            "stub AI turn",
            "WS fan-out",
        ],
        rotation=0,
    )
    ax.set_ylabel("milliseconds")
    ax.set_title("collabroom v0.1.0 offline-stub latency (loopback)")
    ax.legend()
    fig.tight_layout()
    png_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(png_path, dpi=140)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=20)
    parser.add_argument(
        "--out",
        type=Path,
        default=ROOT / "benchmarks" / "results" / "v0.1.0-loopback.json",
    )
    args = parser.parse_args()
    payload = asyncio.run(run_benchmark(args.rounds))
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    png = ROOT / "docs" / "images" / "bench-latency.png"
    render_chart(payload, png)
    print(json.dumps({"out": str(args.out), "chart": str(png)}, indent=2))


if __name__ == "__main__":
    main()
