# collabroom

[![CI](https://github.com/jian-hong/collabroom/actions/workflows/ci.yml/badge.svg)](https://github.com/jian-hong/collabroom/actions/workflows/ci.yml)

A small multiplayer AI workspace: shared session, shared tools, live presence.

> **Public Demo Disclaimer:** `collabroom` is designed for **local or trusted LAN demos only -- bring your own API key** (`OPENAI_API_KEY`). No public hosted demo is provided, and no API key is required to try the workspace locally thanks to the built-in deterministic offline stub model.

![Two browser windows in one room watching the same live AI tool call](docs/assets/demo.gif)

## Overview

`collabroom` lets multiple people join the same room with an invite code, chat together in real time, edit a shared Markdown scratchpad, upload size-capped reference files, and invoke a shared AI assistant whose tool calls stream live to every participant.

Inspired by AirGPT (clean-room generic open-source rewrite).

### MVP Features

- **Invite-code rooms:** Create a room to get an 8-character code (`ABCD-1234`), share it with teammates, and lock or archive room joins from the host controls.
- **Explicit room state machine & HMAC tokens:** Lifecycle states (`open`, `locked`, `archived`), turn execution states (`idle`, `thinking`, `running_tool`), and stateless HMAC-SHA256 room session tokens.
- **Live presence:** Real-time WebSocket roster showing who is online and each participant's role (`host` or `member`).
- **Shared chat with OpenAI-compatible or offline LLM:** Works out of the box with an offline stub assistant (`COLLABROOM_LLM_MODE=auto`), or connects to OpenAI, Ollama, vLLM, LM Studio, or any `/v1/chat/completions` endpoint with tool calling.
- **Shared tools visible to everyone:** Every participant sees live `RUNNING` -> `COMPLETED` tool call cards (`calculate`, `read_scratchpad`, `write_scratchpad`, `list_files`, `read_file_excerpt`, `room_summary`) with arguments, latency, and JSON outputs.
- **Shared scratchpad & size-capped file uploads:** Live-synced room notes plus chunk-streamed file uploads capped at `1 MiB` by default (`HTTP 413` on oversized uploads).
- **SQLite persistence:** Zero external database setup; rooms, messages, tool calls, scratchpad revisions, and file metadata persist in SQLite (WAL mode).

## Install

Requires **Python 3.11+**.

```bash
git clone https://github.com/jian-hong/collabroom.git
cd collabroom
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## Quickstart

### Option 1: Local Python CLI (Offline Stub Mode -- Zero Keys)

```bash
collabroom --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000` in your browser.

### Option 2: Bring Your Own Key (OpenAI-Compatible Backend)

```bash
export OPENAI_API_KEY="your-api-key-here"
export OPENAI_BASE_URL="https://api.openai.com/v1"   # or http://localhost:11434/v1 for Ollama
export COLLABROOM_MODEL="gpt-4o-mini"
collabroom --host 127.0.0.1 --port 8000
```

### Option 3: Docker Compose

```bash
cp .env.example .env   # optional: set OPENAI_API_KEY in .env
docker compose up --build
```

Then visit `http://127.0.0.1:8000`. Room state and uploads persist in the `collabroom_data` Docker volume.

## Two-Window Multiplayer Demo

Because `collabroom` stores room tokens in `sessionStorage` (tab-scoped), you can test two distinct participants side by side in the same browser:

1. Start the server (`collabroom` or `docker compose up --build`).
2. Open **Window 1** at `http://127.0.0.1:8000`, create a room named `Sprint Planning` as `Alice`, and copy the **Invite** badge in the top bar.
3. Open **Window 2** at `http://127.0.0.1:8000`, enter the invite code as `Bob`, and click **Join Room**. Both windows immediately display `2 online / 2` under **Presence**.
4. Upload a small `.csv` or `.txt` file in Window 1 -- it appears immediately in Window 2 under **Shared Files**.
5. Click the **Calc + Scratchpad** prompt chip (or type `@ai calculate (42 * 18) + 244 and write sprint capacity to scratchpad`) and press **Ask AI**.
6. Watch both windows display the live `calculate` and `write_scratchpad` tool call cards, update the **Shared Scratchpad** to revision `#2`, and post the assistant summary.

## Configuration

| Variable | Default | Description |
| --- | --- | --- |
| `COLLABROOM_HOST` | `127.0.0.1` | Server bind address |
| `COLLABROOM_PORT` | `8000` | Server bind port |
| `COLLABROOM_DB_PATH` | `./data/collabroom.db` | SQLite database file path |
| `COLLABROOM_UPLOAD_DIR` | `./data/uploads` | Directory for uploaded room files |
| `COLLABROOM_SECRET_KEY` | *(ephemeral random)* | HMAC-SHA256 signing secret for room tokens |
| `COLLABROOM_MAX_UPLOAD_BYTES` | `1048576` | Per-file upload cap in bytes (default 1 MiB) |
| `COLLABROOM_MAX_SCRATCHPAD_CHARS` | `65536` | Maximum scratchpad length in characters |
| `COLLABROOM_LLM_MODE` | `auto` | `auto` (OpenAI if key set, else `stub`), `openai`, or `stub` |
| `OPENAI_API_KEY` | *(unset)* | API key for OpenAI-compatible chat completions |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | Base URL for OpenAI-compatible API |
| `COLLABROOM_MODEL` | `gpt-4o-mini` | Model identifier sent to `/chat/completions` |

## Tests and Linting

All unit and WebSocket integration tests run offline without API keys or GPUs:

```bash
# Backend unit + httpx/websockets integration suite
pytest -v

# Python lint and format check
ruff check .
ruff format --check .

# Front-end JavaScript lint (requires Node.js 20+)
npm ci
npm run lint
```

## Roadmap and Contributing

- Upcoming work is tracked in [ROADMAP.md](ROADMAP.md) and GitHub Issues.
- Contribution workflow and local checks are documented in [CONTRIBUTING.md](CONTRIBUTING.md).

## License

Released under the [MIT License](LICENSE).
