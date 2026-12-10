"""Export a room session transcript as Markdown or JSON."""

from __future__ import annotations

import json
from typing import Any, Literal

from collabroom.db import RoomStore

ExportFormat = Literal["md", "json"]


class ExportError(ValueError):
    """Raised when a room export cannot be produced."""


def export_room_transcript(
    store: RoomStore, room_id: str, fmt: ExportFormat
) -> tuple[str, str, str]:
    """Return (filename, media_type, body) for the requested export format."""
    room = store.get_room(room_id)
    if room is None:
        raise ExportError("Room not found.")
    if fmt not in {"md", "json"}:
        raise ExportError("format must be 'md' or 'json'.")

    payload: dict[str, Any] = {
        "room": {
            "id": room["id"],
            "name": room["name"],
            "invite_code": room["invite_code"],
            "lifecycle": room["lifecycle_state"],
            "created_at": room["created_at"],
        },
        "scratchpad": {
            "revision": room["scratchpad_revision"],
            "updated_by": room["scratchpad_updated_by"],
            "updated_at": room["scratchpad_updated_at"],
            "content": room["scratchpad_content"],
        },
        "participants": store.list_participants(room_id),
        "messages": store.list_messages(room_id, limit=1000),
        "tool_calls": store.list_tool_calls(room_id, limit=1000),
        "files": store.list_files(room_id),
    }

    if fmt == "json":
        body = json.dumps(payload, indent=2, sort_keys=True)
        return f"collabroom-{room_id}.json", "application/json; charset=utf-8", body

    lines = [
        f"# collabroom transcript: {room['name']}",
        "",
        f"- Room ID: `{room['id']}`",
        f"- Invite code: `{room['invite_code']}`",
        f"- Lifecycle: `{room['lifecycle_state']}`",
        f"- Created: {room['created_at']}",
        "",
        "## Participants",
        "",
    ]
    for person in payload["participants"]:
        lines.append(f"- {person['display_name']} ({person['role']}) joined {person['joined_at']}")
    lines.extend(["", "## Messages", ""])
    for msg in payload["messages"]:
        lines.append(
            f"- [{msg['created_at']}] **{msg['sender_name']}** ({msg['sender_kind']}): "
            f"{msg['content']}"
        )
    lines.extend(["", "## Tool calls", ""])
    for tc in payload["tool_calls"]:
        lines.append(
            f"- [{tc['created_at']}] `{tc['tool_name']}` by {tc['triggered_by']} "
            f"({tc['status']}, {tc['duration_ms']} ms)"
        )
        lines.append(f"  - args: `{tc['arguments_json']}`")
        if tc["output_text"]:
            lines.append(f"  - out: `{tc['output_text']}`")
    lines.extend(
        [
            "",
            "## Scratchpad",
            "",
            f"_Revision #{room['scratchpad_revision']} by {room['scratchpad_updated_by']}_",
            "",
            "```markdown",
            str(room["scratchpad_content"]).rstrip(),
            "```",
            "",
            "## Files",
            "",
        ]
    )
    files = payload["files"]
    if not files:
        lines.append("_No files uploaded._")
    else:
        for f in files:
            lines.append(
                f"- `{f['filename']}` ({f['size_bytes']} bytes) uploaded by {f['uploader_name']}"
            )
    body = "\n".join(lines) + "\n"
    return f"collabroom-{room_id}.md", "text/markdown; charset=utf-8", body
