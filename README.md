# collabroom

A small multiplayer AI workspace: shared session, shared tools, live presence.

![Two browser windows in one room watching the same live AI tool call](docs/images/two-window-demo.gif)

[![CI](https://github.com/jian-hong/collabroom/actions/workflows/ci.yml/badge.svg)](https://github.com/jian-hong/collabroom/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/github/license/jian-hong/collabroom)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)

Author: **Jian Hong (Gerald) Oo**

> Local or trusted LAN only. Bring your own OpenAI-compatible API key if you want a real model. The default offline stub needs zero keys.

## Why

Most LLM UIs are single-player: one browser, one transcript, hidden tool calls. Pairing with a teammate means screenshare or paste. collabroom is a tiny FastAPI process that gives a room invite code, live presence, a shared scratchpad, size-capped uploads, and an assistant whose tool cards fan out to every socket.

## 60-second quickstart

Copy-paste. CI runs these commands exactly (`scripts/smoke_quickstart.py`).

<!-- QUICKSTART:BEGIN -->
```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
COLLABROOM_LLM_MODE=stub collabroom --host 127.0.0.1 --port 8000
```
<!-- QUICKSTART:END -->

Open `http://127.0.0.1:8000`. Create a room as Alice, join from a second window as Bob, then click **Calc + Scratchpad**.

![Terminal recording of the same install and health check](docs/images/quickstart.gif)

Optional real model (not used by CI):

```bash
export OPENAI_API_KEY="your-api-key-here"
export OPENAI_BASE_URL="https://api.openai.com/v1"
export COLLABROOM_MODEL="gpt-4o-mini"
export COLLABROOM_LLM_MODE=openai
collabroom --host 127.0.0.1 --port 8000
```

Docker:

```bash
cp .env.example .env
docker compose up --build
```

## Features

- Invite-code rooms (`ABCD-1234`) with host lock/archive controls
- HMAC-SHA256 session tokens and an explicit room state machine
- Live presence over WebSockets (online roster, host vs member)
- Shared chat plus OpenAI-compatible tools, or a deterministic offline stub
- Tool cards (`calculate`, scratchpad, files, `room_summary`) visible to every participant
- Shared Markdown scratchpad and 1 MiB-capped uploads (`HTTP 413` when over cap)
- Transcript export: `GET /api/rooms/{id}/export?format=md|json`
- Per-room token-bucket rate limits on messages, AI turns, and uploads
- SQLite WAL persistence, no extra services

## Architecture

```mermaid
flowchart LR
  subgraph browsers [Browsers]
    A[Alice]
    B[Bob]
  end
  subgraph process [collabroom process]
    HTTP[FastAPI REST]
    WS[WebSocket hub]
    SM[Room state machine]
    DB[(SQLite)]
    LLM[Stub or OpenAI-compatible LLM]
    Tools[Workspace tools]
  end
  A --> HTTP
  B --> HTTP
  A --> WS
  B --> WS
  HTTP --> SM
  WS --> SM
  SM --> DB
  HTTP --> LLM
  LLM --> Tools
  Tools --> DB
  WS -->|broadcast tool cards| A
  WS -->|broadcast tool cards| B
```

## Benchmarks

Loopback, offline stub, 20 rounds, Linux 6.18.67+ x86_64, 4 CPUs, Python 3.12.3, generated 2026-12-10T08:41:26+00:00.

Reproduce:

```bash
python benchmarks/run_bench.py --rounds 20
```

Raw output: [benchmarks/results/v0.1.0-loopback.json](benchmarks/results/v0.1.0-loopback.json). Chart from that file: `docs/images/bench-latency.png`. Rate limiter burst was 1000 during measurement so these numbers are handler/WS latency, not token-bucket wait.

| Metric | n | p50_ms | p95_ms |
| --- | ---: | ---: | ---: |
| GET /api/health | 20 | 43.99887049999052 | 44.25440060026631 |
| POST /api/rooms (create) | 20 | 47.98544400023275 | 51.90222930002619 |
| POST /api/rooms/join | 20 | 48.095325499843966 | 51.930056149853954 |
| POST /api/rooms/{id}/messages ask_ai stub turn | 20 | 59.96256749995155 | 60.387372800073535 |
| WebSocket chat fan-out Alice -> Bob | 20 | 1.4338690000386123 | 3.147894550056663 |

![p50 and p95 latency bars generated from the JSON above](docs/images/bench-latency.png)

CI fails the backend job if total coverage is below 80% (`tool.pytest.ini_options.addopts` in `pyproject.toml`).

## Comparison

| | collabroom | Open WebUI | LiveKit Agents |
| --- | --- | --- | --- |
| Shape | One FastAPI process, invite rooms | Full chat front-end + model hub | Realtime media + agent SDK |
| Shared tool cards | Yes, fan-out to every socket | Tool traces are per session | Custom; not a tiny room demo |
| Offline / zero keys | Stub LLM in CI and quickstart | Needs a model backend | Needs LiveKit infra |
| Media / voice | Not in 0.1.0 | Optional | First-class |
| Ops size | SQLite file | Heavier Docker stack | Cluster-oriented |

collabroom is a small collaboration kernel, not a replacement for Open WebUI's model catalog or LiveKit's media plane.

## Roadmap

See [ROADMAP.md](ROADMAP.md). Issues should use labels `enhancement`, plus `good first issue` and `help wanted` where marked. After merge, `scripts/sync_backlog_issues.py` can open the remaining backlog issues.

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) lists the same checks CI runs. [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) applies.

New to the repo? Grab a `good first issue`: voice-notes stub, mobile CSS, pair-programming example, or the Helm sketch.

## License

[MIT](LICENSE)
