# Changelog

All notable changes to this project are documented in this file.

## [0.1.0] - 2026-12-10

### Fixed

- AI turns abort back to idle if the worker is cancelled mid-turn (CancelledError is no longer swallowed).
- HMAC secret is persisted next to the SQLite file so uvicorn workers share one signing key.
- File tools read at most `max_chars * 4` bytes instead of loading the whole file.

### Added

- Invite-code rooms with host/member roles, HMAC-SHA256 session tokens, and an explicit room state machine.
- Shared chat, live presence, scratchpad, and size-capped file uploads over WebSockets.
- Offline stub LLM plus optional OpenAI-compatible `/v1/chat/completions` tool calling.
- Shared tool-call cards visible to every participant (`calculate`, scratchpad, files, `room_summary`).
- Session transcript export (`GET /api/rooms/{id}/export?format=md|json`).
- Per-room token-bucket rate limits for messages, AI turns, and uploads.
- Docker Compose, GitHub Actions CI (ruff, mypy, pytest coverage, ESLint, README quickstart smoke).
