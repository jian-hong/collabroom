"""Shared workspace tools available to the room AI assistant."""

from __future__ import annotations

import ast
import json
import operator
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from collabroom.db import RoomStore


class ToolExecutionError(ValueError):
    """Raised when a tool receives invalid arguments or cannot complete safely."""


_BINARY_OPS: dict[type[ast.operator], Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
}

_UNARY_OPS: dict[type[ast.unaryop], Callable[[Any], Any]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

_SAFE_FUNCS: dict[str, Callable[..., Any]] = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "sum": sum,
}


def _as_number(value: object) -> float | int:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise ToolExecutionError("Expression produced a non-numeric result.")
    return value


def _eval_ast_node(node: ast.AST, depth: int = 0) -> float | int:
    if depth > 32:
        raise ToolExecutionError("Expression nesting is too deep.")
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body, depth + 1)
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    ):
        return node.value
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return _as_number(_UNARY_OPS[type(node.op)](_eval_ast_node(node.operand, depth + 1)))
    if isinstance(node, ast.BinOp):
        left = _eval_ast_node(node.left, depth + 1)
        right = _eval_ast_node(node.right, depth + 1)
        if isinstance(node.op, ast.Pow):
            if abs(right) > 1000:
                raise ToolExecutionError("Exponent magnitude exceeds limit (1000).")
            powered = left**right
            return _as_number(float(powered) if isinstance(left, float) or right < 0 else powered)
        op_fn = _BINARY_OPS.get(type(node.op))
        if op_fn is None:
            raise ToolExecutionError(f"Unsupported binary operator: {type(node.op).__name__}")
        return _as_number(op_fn(left, right))
    if isinstance(node, ast.Tuple | ast.List):
        raise ToolExecutionError("Collection literals are only supported inside sum().")
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        fn = _SAFE_FUNCS.get(node.func.id)
        if fn is None or node.keywords:
            raise ToolExecutionError(f"Unsupported function call: {node.func.id}")
        if (
            node.func.id == "sum"
            and len(node.args) == 1
            and isinstance(node.args[0], ast.Tuple | ast.List)
        ):
            values = [_eval_ast_node(el, depth + 1) for el in node.args[0].elts]
            return sum(values)
        args = [_eval_ast_node(arg, depth + 1) for arg in node.args]
        return _as_number(fn(*args))
    raise ToolExecutionError(f"Disallowed syntax in expression: {type(node).__name__}")


def safe_calculate(expression: str) -> str:
    expr = expression.strip()
    if not expr or len(expr) > 300:
        raise ToolExecutionError("Expression must be between 1 and 300 characters.")
    try:
        parsed = ast.parse(expr, mode="eval")
    except SyntaxError as exc:
        raise ToolExecutionError(f"Invalid arithmetic syntax: {exc.msg}") from exc
    try:
        value = _eval_ast_node(parsed)
    except ZeroDivisionError as exc:
        raise ToolExecutionError("Division by zero.") from exc
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, float):
        return f"{value:.6g}"
    return str(value)


@dataclass(slots=True)
class ToolContext:
    room_id: str
    actor_name: str
    store: RoomStore
    upload_dir: Path
    max_scratchpad_chars: int = 65_536
    on_scratchpad_updated: Callable[[dict[str, Any]], Awaitable[None]] | None = None


OPENAI_TOOL_SPECS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "calculate",
            "description": "Evaluate a safe arithmetic expression such as (42 * 18) + 244.",
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {
                        "type": "string",
                        "description": "Arithmetic expression using +, -, *, /, //, %, **.",
                    }
                },
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_scratchpad",
            "description": "Read the current shared room scratchpad content and revision.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_scratchpad",
            "description": "Append a note to or replace the room's shared scratchpad.",
            "parameters": {
                "type": "object",
                "properties": {
                    "content": {
                        "type": "string",
                        "description": "Markdown text to write or append to the scratchpad.",
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["append", "replace"],
                        "description": "Whether to append to existing notes or replace them.",
                    },
                },
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List files uploaded to this room.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file_excerpt",
            "description": "Read a UTF-8 text excerpt from an uploaded file in this room.",
            "parameters": {
                "type": "object",
                "properties": {
                    "filename_or_id": {
                        "type": "string",
                        "description": "Uploaded file ID or filename.",
                    },
                    "max_chars": {
                        "type": "integer",
                        "description": "Maximum characters to return (up to 4000).",
                    },
                },
                "required": ["filename_or_id"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "room_summary",
            "description": "Return counts of participants, messages, and shared files in the room.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]


async def execute_workspace_tool(
    tool_name: str, arguments: dict[str, Any], ctx: ToolContext
) -> str:
    if tool_name == "calculate":
        expression = str(arguments.get("expression", ""))
        result = safe_calculate(expression)
        return json.dumps({"expression": expression, "result": result})

    if tool_name == "read_scratchpad":
        room = ctx.store.get_room(ctx.room_id)
        if room is None:
            raise ToolExecutionError("Room not found.")
        return json.dumps(
            {
                "revision": room["scratchpad_revision"],
                "updated_by": room["scratchpad_updated_by"],
                "content": room["scratchpad_content"],
            }
        )

    if tool_name == "write_scratchpad":
        addition = str(arguments.get("content", "")).strip()
        mode = str(arguments.get("mode", "append")).lower()
        if mode not in {"append", "replace"}:
            raise ToolExecutionError("mode must be 'append' or 'replace'.")
        room = ctx.store.get_room(ctx.room_id)
        if room is None:
            raise ToolExecutionError("Room not found.")
        if mode == "replace":
            next_content = addition
        else:
            existing = room["scratchpad_content"].rstrip()
            next_content = f"{existing}\n\n{addition}\n" if existing else f"{addition}\n"
        if len(next_content) > ctx.max_scratchpad_chars:
            raise ToolExecutionError(
                f"Scratchpad exceeds max length of {ctx.max_scratchpad_chars} characters."
            )
        updated_room = ctx.store.update_scratchpad(
            room_id=ctx.room_id,
            content=next_content,
            updated_by=f"AI (for {ctx.actor_name})",
        )
        if ctx.on_scratchpad_updated is not None:
            await ctx.on_scratchpad_updated(updated_room)
        return json.dumps(
            {
                "status": "updated",
                "mode": mode,
                "revision": updated_room["scratchpad_revision"],
                "chars": len(next_content),
            }
        )

    if tool_name == "list_files":
        files = ctx.store.list_files(ctx.room_id)
        compact = [
            {
                "id": f["id"],
                "filename": f["filename"],
                "size_bytes": f["size_bytes"],
                "uploader_name": f["uploader_name"],
            }
            for f in files
        ]
        return json.dumps({"count": len(compact), "files": compact})

    if tool_name == "read_file_excerpt":
        target = str(arguments.get("filename_or_id", "")).strip()
        max_chars = min(4000, max(100, int(arguments.get("max_chars", 2000))))
        if not target:
            raise ToolExecutionError("filename_or_id is required.")
        files = ctx.store.list_files(ctx.room_id)
        matched_id: str | None = None
        for f in files:
            if f["id"] == target or f["filename"].lower() == target.lower():
                matched_id = f["id"]
                break
        if matched_id is None:
            raise ToolExecutionError(f"Uploaded file '{target}' not found in this room.")
        record = ctx.store.get_file(ctx.room_id, matched_id)
        if record is None:
            raise ToolExecutionError("Uploaded file metadata missing.")

        room_root = (ctx.upload_dir / ctx.room_id).resolve()
        file_path = Path(record["storage_path"]).resolve()
        if not file_path.is_relative_to(room_root) or not file_path.is_file():
            raise ToolExecutionError("Stored file path failed containment check.")

        with file_path.open("rb") as handle:
            raw_bytes = handle.read(max_chars * 4)
        excerpt = raw_bytes.decode("utf-8", errors="replace")[:max_chars]
        return json.dumps(
            {
                "id": record["id"],
                "filename": record["filename"],
                "size_bytes": record["size_bytes"],
                "excerpt": excerpt,
            }
        )

    if tool_name == "room_summary":
        room = ctx.store.get_room(ctx.room_id)
        if room is None:
            raise ToolExecutionError("Room not found.")
        participants = ctx.store.list_participants(ctx.room_id)
        messages = ctx.store.list_messages(ctx.room_id, limit=500)
        files = ctx.store.list_files(ctx.room_id)
        return json.dumps(
            {
                "room_name": room["name"],
                "lifecycle": room["lifecycle_state"],
                "participant_count": len(participants),
                "message_count": len(messages),
                "file_count": len(files),
                "scratchpad_revision": room["scratchpad_revision"],
            }
        )

    raise ToolExecutionError(f"Unknown tool: {tool_name}")
