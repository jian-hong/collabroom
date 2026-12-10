# Roadmap

This roadmap tracks post-MVP enhancements for `collabroom`. Each item corresponds to an open GitHub Issue labeled `enhancement` (synced idempotently via `scripts/sync_backlog_issues.py`).

## Access Control and Moderation

1. **Role-based tools (viewer vs editor)** -- Separate read-only `viewer` participants from `editor` and `host` roles across chat tools, scratchpad edits, and file uploads.
2. **Rate limits per room** -- Enforce token-bucket rate limits per room and per participant for messages, AI turns, and uploads.
3. **Moderated mode (approve tool calls)** -- Let room hosts review and approve or reject proposed AI tool calls before execution.
4. **OAuth login optional** -- Support optional GitHub or OIDC authentication while keeping invite-code display names as the zero-config default.

## Collaboration and Media

5. **Voice notes stub** -- Support short size-capped audio clips with an offline transcript stub and optional Whisper-compatible transcription.
6. **Export session transcript** -- Export room chat, tool call records, and the current scratchpad snapshot as Markdown or JSON.
7. **Yjs / CRDT shared editor** -- Upgrade the shared scratchpad from last-write-wins snapshots to conflict-free collaborative editing with Yjs.
8. **Mobile-friendly CSS** -- Add single-pane tab navigation and keyboard-safe layout below `768px` viewports.
9. **Snapshot / restore room state** -- Export and restore portable room archives (SQLite rows + uploaded files).

## Integrations, Operations, and Examples

10. **Plug routevault as the LLM backend** -- First-class configuration and Compose example routing `/v1/chat/completions` through `routevault`.
11. **Prometheus metrics** -- Optional `/metrics` endpoint exposing active rooms, connected sockets, tool latency histograms, and upload bytes.
12. **Example: pair-programming with an agent** -- End-to-end walkthrough in `examples/pair_programming/` showing two developers collaborating with the workspace agent.
13. **Stress test: 20 clients** -- Async benchmark harness validating fan-out latency and message ordering across 20 concurrent WebSocket participants.
14. **Docs: threat model (local network)** -- Document trust boundaries, invite-code entropy, file containment, and TLS reverse-proxy guidance in `docs/THREAT_MODEL.md`.
15. **Helm sketch** -- Minimal single-replica StatefulSet Helm chart with persistent volume claims for SQLite and uploads.
