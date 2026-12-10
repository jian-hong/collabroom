# Roadmap

Tracked as GitHub Issues labeled `enhancement`. Items tagged below as `good first issue` or `help wanted` are the best places to start. Sync helper: `scripts/sync_backlog_issues.py`.

## Access control and moderation

1. **Role-based tools (viewer vs editor)** `help wanted` -- Separate read-only `viewer` participants from `editor` and `host` roles.
2. **Rate limits per room** -- Token-bucket limits for messages, AI turns, and uploads. **Shipped in 0.1.0.**
3. **Moderated mode (approve tool calls)** `help wanted` -- Hosts review proposed tool calls before they run.
4. **OAuth login optional** -- Optional GitHub/OIDC while keeping invite-code joins as the default.

## Collaboration and media

5. **Voice notes stub** `good first issue` -- Size-capped audio clips plus an offline transcript stub.
6. **Export session transcript** -- Markdown/JSON export of chat, tools, and scratchpad. **Shipped in 0.1.0.**
7. **Yjs / CRDT shared editor** `help wanted` -- Conflict-free scratchpad instead of last-write-wins.
8. **Mobile-friendly CSS** `good first issue` -- Tabbed layout below 768px and keyboard-safe composer.
9. **Snapshot / restore room state** -- Zip archive of SQLite rows plus uploaded files.

## Integrations, operations, and examples

10. **Plug routevault as the LLM backend** -- Compose example for an OpenAI-compatible gateway.
11. **Prometheus metrics** `help wanted` -- Optional `/metrics` for rooms, sockets, and tool latency.
12. **Example: pair-programming with an agent** `good first issue` -- Walkthrough under `examples/pair_programming/`.
13. **Stress test: 20 clients** -- Async harness for fan-out latency and ordering (related local loopback numbers live in `benchmarks/`).
14. **Docs: threat model (local network)** -- Started in [SECURITY.md](SECURITY.md); expand to `docs/THREAT_MODEL.md`.
15. **Helm sketch** `good first issue` -- Single-replica StatefulSet plus PVC for SQLite and uploads.
