"""SQLite persistence layer for rooms, participants, messages, tool calls, and files."""

from __future__ import annotations

import secrets
import sqlite3
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_INVITE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS rooms (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    invite_code TEXT NOT NULL UNIQUE,
    lifecycle_state TEXT NOT NULL DEFAULT 'open',
    scratchpad_content TEXT NOT NULL DEFAULT '',
    scratchpad_revision INTEGER NOT NULL DEFAULT 0,
    scratchpad_updated_by TEXT NOT NULL DEFAULT 'system',
    scratchpad_updated_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS participants (
    id TEXT PRIMARY KEY,
    room_id TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    display_name TEXT NOT NULL,
    role TEXT NOT NULL,
    joined_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_participants_room ON participants(room_id);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    room_id TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    sender_id TEXT,
    sender_name TEXT NOT NULL,
    sender_kind TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_messages_room_created ON messages(room_id, created_at);

CREATE TABLE IF NOT EXISTS tool_calls (
    id TEXT PRIMARY KEY,
    room_id TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    message_id TEXT,
    triggered_by TEXT NOT NULL,
    tool_name TEXT NOT NULL,
    arguments_json TEXT NOT NULL,
    output_text TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tool_calls_room_created ON tool_calls(room_id, created_at);

CREATE TABLE IF NOT EXISTS files (
    id TEXT PRIMARY KEY,
    room_id TEXT NOT NULL REFERENCES rooms(id) ON DELETE CASCADE,
    uploader_id TEXT NOT NULL,
    uploader_name TEXT NOT NULL,
    filename TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size_bytes INTEGER NOT NULL,
    storage_path TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_files_room_created ON files(room_id, created_at);
"""


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def generate_invite_code() -> str:
    left = "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(4))
    right = "".join(secrets.choice(_INVITE_ALPHABET) for _ in range(4))
    return f"{left}-{right}"


def normalize_invite_code(raw: str) -> str:
    cleaned = "".join(ch for ch in raw.upper().strip() if ch.isalnum())
    if len(cleaned) == 8:
        return f"{cleaned[:4]}-{cleaned[4:]}"
    return raw.upper().strip()


class RoomStore:
    """Thread-safe SQLite repository for collabroom state."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL;")
            conn.executescript(_SCHEMA_SQL)

    def create_room(self, *, name: str, host_name: str) -> tuple[dict[str, Any], dict[str, Any]]:
        room_id = uuid.uuid4().hex[:12]
        participant_id = uuid.uuid4().hex[:12]
        now = utc_now_iso()
        initial_pad = f"# {name}\n\nShared room notes live here.\n"

        with self._lock, self._connect() as conn:
            for _ in range(10):
                invite_code = generate_invite_code()
                try:
                    conn.execute(
                        """
                        INSERT INTO rooms (
                            id, name, invite_code, lifecycle_state,
                            scratchpad_content, scratchpad_revision,
                            scratchpad_updated_by, scratchpad_updated_at, created_at
                        )
                        VALUES (?, ?, ?, 'open', ?, 1, ?, ?, ?)
                        """,
                        (room_id, name, invite_code, initial_pad, host_name, now, now),
                    )
                    break
                except sqlite3.IntegrityError:
                    continue
            else:
                raise RuntimeError("Failed to generate a unique invite code.")

            conn.execute(
                """
                INSERT INTO participants (id, room_id, display_name, role, joined_at)
                VALUES (?, ?, ?, 'host', ?)
                """,
                (participant_id, room_id, host_name, now),
            )
            room = dict(conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone())
            host = dict(
                conn.execute(
                    "SELECT * FROM participants WHERE id = ?", (participant_id,)
                ).fetchone()
            )
        return room, host

    def get_room(self, room_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
            return dict(row) if row else None

    def get_room_by_invite(self, invite_code: str) -> dict[str, Any] | None:
        normalized = normalize_invite_code(invite_code)
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM rooms WHERE invite_code = ?", (normalized,)
            ).fetchone()
            return dict(row) if row else None

    def set_room_lifecycle(self, room_id: str, lifecycle_state: str) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            conn.execute(
                "UPDATE rooms SET lifecycle_state = ? WHERE id = ?",
                (lifecycle_state, room_id),
            )
            row = conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
            if row is None:
                raise KeyError(f"Unknown room_id: {room_id}")
            return dict(row)

    def add_participant(
        self, *, room_id: str, display_name: str, role: str = "member"
    ) -> dict[str, Any]:
        participant_id = uuid.uuid4().hex[:12]
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO participants (id, room_id, display_name, role, joined_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (participant_id, room_id, display_name, role, now),
            )
            row = conn.execute(
                "SELECT * FROM participants WHERE id = ?", (participant_id,)
            ).fetchone()
            return dict(row)

    def get_participant(self, participant_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM participants WHERE id = ?", (participant_id,)
            ).fetchone()
            return dict(row) if row else None

    def list_participants(self, room_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM participants WHERE room_id = ? ORDER BY joined_at ASC",
                (room_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def add_message(
        self,
        *,
        room_id: str,
        sender_id: str | None,
        sender_name: str,
        sender_kind: str,
        content: str,
    ) -> dict[str, Any]:
        message_id = uuid.uuid4().hex[:12]
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO messages (
                    id, room_id, sender_id, sender_name, sender_kind, content, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (message_id, room_id, sender_id, sender_name, sender_kind, content, now),
            )
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
            return dict(row)

    def list_messages(self, room_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM (
                    SELECT * FROM messages WHERE room_id = ? ORDER BY created_at DESC LIMIT ?
                ) ORDER BY created_at ASC
                """,
                (room_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def create_tool_call(
        self,
        *,
        room_id: str,
        triggered_by: str,
        tool_name: str,
        arguments_json: str,
    ) -> dict[str, Any]:
        tool_call_id = uuid.uuid4().hex[:12]
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO tool_calls (
                    id, room_id, message_id, triggered_by, tool_name,
                    arguments_json, output_text, status, duration_ms, created_at
                )
                VALUES (?, ?, NULL, ?, ?, ?, '', 'running', 0, ?)
                """,
                (tool_call_id, room_id, triggered_by, tool_name, arguments_json, now),
            )
            row = conn.execute("SELECT * FROM tool_calls WHERE id = ?", (tool_call_id,)).fetchone()
            return dict(row)

    def complete_tool_call(
        self,
        tool_call_id: str,
        *,
        status: str,
        output_text: str,
        duration_ms: int,
        message_id: str | None = None,
    ) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE tool_calls
                SET status = ?,
                    output_text = ?,
                    duration_ms = ?,
                    message_id = COALESCE(?, message_id)
                WHERE id = ?
                """,
                (status, output_text, duration_ms, message_id, tool_call_id),
            )
            row = conn.execute("SELECT * FROM tool_calls WHERE id = ?", (tool_call_id,)).fetchone()
            if row is None:
                raise KeyError(f"Unknown tool_call_id: {tool_call_id}")
            return dict(row)

    def list_tool_calls(self, room_id: str, *, limit: int = 100) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT * FROM (
                    SELECT * FROM tool_calls WHERE room_id = ? ORDER BY created_at DESC LIMIT ?
                ) ORDER BY created_at ASC
                """,
                (room_id, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def update_scratchpad(self, *, room_id: str, content: str, updated_by: str) -> dict[str, Any]:
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                UPDATE rooms
                SET scratchpad_content = ?,
                    scratchpad_revision = scratchpad_revision + 1,
                    scratchpad_updated_by = ?,
                    scratchpad_updated_at = ?
                WHERE id = ?
                """,
                (content, updated_by, now, room_id),
            )
            row = conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,)).fetchone()
            if row is None:
                raise KeyError(f"Unknown room_id: {room_id}")
            return dict(row)

    def add_file(
        self,
        *,
        room_id: str,
        uploader_id: str,
        uploader_name: str,
        filename: str,
        content_type: str,
        size_bytes: int,
        storage_path: str,
        file_id: str | None = None,
    ) -> dict[str, Any]:
        fid = file_id or uuid.uuid4().hex[:12]
        now = utc_now_iso()
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO files (
                    id, room_id, uploader_id, uploader_name,
                    filename, content_type, size_bytes, storage_path, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    fid,
                    room_id,
                    uploader_id,
                    uploader_name,
                    filename,
                    content_type,
                    size_bytes,
                    storage_path,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM files WHERE id = ?", (fid,)).fetchone()
            return dict(row)

    def list_files(self, room_id: str) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    id, room_id, uploader_id, uploader_name,
                    filename, content_type, size_bytes, created_at
                FROM files
                WHERE room_id = ?
                ORDER BY created_at ASC
                """,
                (room_id,),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_file(self, room_id: str, file_id: str) -> dict[str, Any] | None:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM files WHERE room_id = ? AND id = ?",
                (room_id, file_id),
            ).fetchone()
            return dict(row) if row else None
