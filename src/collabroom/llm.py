"""OpenAI-compatible and deterministic offline stub LLM backends with shared tool execution."""

from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from collabroom.config import Settings
from collabroom.tools import OPENAI_TOOL_SPECS

ToolRunner = Callable[[str, dict[str, Any]], Awaitable[tuple[str, str]]]

_SYSTEM_PROMPT = (
    "You are the shared AI workspace assistant inside collabroom. Multiple participants "
    "are collaborating in this room and can see every tool call you run in real time. "
    "Be concise, accurate, and use workspace tools whenever calculations, scratchpad "
    "updates, or shared file inspections are helpful."
)

_ARITH_PATTERN = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"(\(?\s*\d+(?:\.\d+)?\s*(?:[\+\-\*\/%]|\*\*|\/\/)\s*\(?\s*\d+(?:\.\d+)?"
    r"(?:\s*\)?\s*(?:[\+\-\*\/%]|\*\*|\/\/)\s*\(?\s*\d+(?:\.\d+)?\s*\)?)*\)?)"
)


@dataclass(slots=True)
class AssistantTurnResult:
    content: str
    tool_outputs: list[dict[str, Any]]


def strip_ai_prefix(text: str) -> str:
    stripped = text.strip()
    lower = stripped.lower()
    for prefix in ("@ai ", "/ai "):
        if lower.startswith(prefix):
            return stripped[len(prefix) :].strip()
    if lower in {"@ai", "/ai"}:
        return "Give a quick workspace summary."
    return stripped


def should_trigger_ai(content: str, explicit_flag: bool) -> bool:
    if explicit_flag:
        return True
    lower = content.strip().lower()
    return lower == "@ai" or lower == "/ai" or lower.startswith("@ai ") or lower.startswith("/ai ")


class StubChatBackend:
    """Offline deterministic assistant that exercises the real workspace tool pipeline."""

    async def run_turn(
        self,
        *,
        prompt: str,
        sender_name: str,
        recent_messages: list[dict[str, Any]],
        available_files: list[dict[str, Any]],
        run_tool: ToolRunner,
    ) -> AssistantTurnResult:
        del recent_messages
        clean = strip_ai_prefix(prompt)
        lower = clean.lower()
        outputs: list[dict[str, Any]] = []
        notes_parts: list[str] = []
        reply_parts: list[str] = []

        arith_match = _ARITH_PATTERN.search(clean)
        if arith_match:
            expr = arith_match.group(1).strip()
            status, out = await run_tool("calculate", {"expression": expr})
            outputs.append({"tool": "calculate", "status": status, "output": out})
            if status == "completed":
                parsed = json.loads(out)
                calc_line = f"`{parsed['expression']} = {parsed['result']}`"
                reply_parts.append(f"Calculated {calc_line}.")
                notes_parts.append(f"- Calculation ({sender_name}): {expr} = {parsed['result']}")
            else:
                reply_parts.append(f"Calculation failed: {out}")

        wants_files = any(
            kw in lower for kw in ("file", "files", "upload", "excerpt", "csv", "read ")
        )
        if wants_files:
            status, out = await run_tool("list_files", {})
            outputs.append({"tool": "list_files", "status": status, "output": out})
            matched_file: dict[str, Any] | None = None
            for f in available_files:
                if f["filename"].lower() in lower:
                    matched_file = f
                    break
            if (
                matched_file is None
                and available_files
                and (
                    "read" in lower
                    or "excerpt" in lower
                    or "summarize" in lower
                    or "analyze" in lower
                )
            ):
                matched_file = available_files[-1]

            if matched_file is not None:
                f_status, f_out = await run_tool(
                    "read_file_excerpt",
                    {"filename_or_id": matched_file["id"], "max_chars": 1200},
                )
                outputs.append({"tool": "read_file_excerpt", "status": f_status, "output": f_out})
                if f_status == "completed":
                    f_data = json.loads(f_out)
                    preview = f_data["excerpt"].strip().splitlines()
                    first_line = preview[0][:120] if preview else "(empty file)"
                    reply_parts.append(
                        f"Read `{f_data['filename']}` ({f_data['size_bytes']} bytes): {first_line}"
                    )
                    notes_parts.append(f"- File `{f_data['filename']}` preview: {first_line}")
            elif status == "completed":
                f_list = json.loads(out)
                reply_parts.append(f"Found {f_list['count']} uploaded file(s) in the room.")

        wants_scratchpad_write = any(
            kw in lower for kw in ("scratchpad", "save", "write", "note", "record", "pin", "todo")
        )
        if wants_scratchpad_write:
            if not notes_parts:
                notes_parts.append(f"- Note from {sender_name}: {clean}")
            note_block = f"### Shared AI Update ({sender_name})\n" + "\n".join(notes_parts)
            status, out = await run_tool(
                "write_scratchpad",
                {"content": note_block, "mode": "append"},
            )
            outputs.append({"tool": "write_scratchpad", "status": status, "output": out})
            if status == "completed":
                pad_data = json.loads(out)
                reply_parts.append(f"Updated shared scratchpad (revision #{pad_data['revision']}).")
            else:
                reply_parts.append(f"Could not update scratchpad: {out}")

        if not outputs:
            status, out = await run_tool("room_summary", {})
            outputs.append({"tool": "room_summary", "status": status, "output": out})
            if status == "completed":
                summary = json.loads(out)
                reply_parts.append(
                    f"Room **{summary['room_name']}** has {summary['participant_count']} "
                    f"participant(s), {summary['message_count']} message(s), "
                    f"{summary['file_count']} shared file(s), and scratchpad "
                    f"rev #{summary['scratchpad_revision']}. "
                    "Tip: ask me to calculate expressions, inspect uploaded files, "
                    "or write notes to the scratchpad."
                )

        return AssistantTurnResult(content=" ".join(reply_parts), tool_outputs=outputs)


class OpenAIChatBackend:
    """OpenAI-compatible /v1/chat/completions client with multi-step tool execution."""

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self._api_key = api_key
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._http_client = http_client

    async def _post_completions(self, payload: dict[str, Any]) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        url = f"{self._base_url}/chat/completions"
        if self._http_client is not None:
            resp = await self._http_client.post(url, headers=headers, json=payload, timeout=45.0)
            resp.raise_for_status()
            data: object = resp.json()
        else:
            async with httpx.AsyncClient(timeout=45.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                data = resp.json()
        if not isinstance(data, dict):
            raise TypeError("LLM response must be a JSON object.")
        return data

    async def run_turn(
        self,
        *,
        prompt: str,
        sender_name: str,
        recent_messages: list[dict[str, Any]],
        available_files: list[dict[str, Any]],
        run_tool: ToolRunner,
    ) -> AssistantTurnResult:
        del available_files
        messages: list[dict[str, Any]] = [{"role": "system", "content": _SYSTEM_PROMPT}]
        for msg in recent_messages[-16:]:
            if msg["sender_kind"] == "assistant":
                messages.append({"role": "assistant", "content": msg["content"]})
            elif msg["sender_kind"] == "user":
                messages.append(
                    {"role": "user", "content": f"[{msg['sender_name']}]: {msg['content']}"}
                )
        if not messages or messages[-1].get("role") != "user":
            messages.append({"role": "user", "content": f"[{sender_name}]: {prompt}"})

        outputs: list[dict[str, Any]] = []
        for _ in range(4):
            payload: dict[str, Any] = {
                "model": self._model,
                "messages": messages,
                "tools": OPENAI_TOOL_SPECS,
                "tool_choice": "auto",
            }
            data = await self._post_completions(payload)
            choice = (data.get("choices") or [{}])[0]
            assistant_msg = choice.get("message") or {}
            tool_calls = assistant_msg.get("tool_calls") or []

            if not tool_calls:
                text = (assistant_msg.get("content") or "").strip() or "(empty assistant response)"
                return AssistantTurnResult(content=text, tool_outputs=outputs)

            messages.append(assistant_msg)
            for tc in tool_calls:
                fn = tc.get("function") or {}
                tool_name = str(fn.get("name", ""))
                raw_args = fn.get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args
                except json.JSONDecodeError:
                    parsed_args = {}
                if not isinstance(parsed_args, dict):
                    parsed_args = {}

                status, out_text = await run_tool(tool_name, parsed_args)
                outputs.append({"tool": tool_name, "status": status, "output": out_text})
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": str(tc.get("id", "call_0")),
                        "content": out_text,
                    }
                )

        return AssistantTurnResult(
            content="Completed tool execution rounds; see tool call cards above for outputs.",
            tool_outputs=outputs,
        )


def build_llm_backend(
    settings: Settings, *, http_client: httpx.AsyncClient | None = None
) -> StubChatBackend | OpenAIChatBackend:
    if settings.effective_llm_mode == "openai":
        api_key = settings.openai_api_key or "local-openai-compatible"
        return OpenAIChatBackend(
            api_key=api_key,
            base_url=settings.openai_base_url,
            model=settings.openai_model,
            http_client=http_client,
        )
    return StubChatBackend()
