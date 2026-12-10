"""FastAPI application factory for collabroom REST endpoints, WebSockets, and static UI."""

import json
import re
import time
import uuid
from pathlib import Path
from typing import Annotated, Any

import httpx
from fastapi import (
    Depends,
    FastAPI,
    File,
    Header,
    HTTPException,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.responses import FileResponse, HTMLResponse, Response
from fastapi.staticfiles import StaticFiles

from collabroom.auth import AuthError, TokenClaims, issue_token, verify_token
from collabroom.config import Settings
from collabroom.db import RoomStore
from collabroom.export import ExportError, export_room_transcript
from collabroom.llm import build_llm_backend, should_trigger_ai
from collabroom.presence import RoomHub
from collabroom.rate_limit import RoomRateLimiter
from collabroom.schemas import (
    CreateRoomRequest,
    JoinRoomRequest,
    SendPromptRequest,
    UpdateLifecycleRequest,
    UpdateScratchpadRequest,
)
from collabroom.state_machine import (
    InvalidStateTransitionError,
    RoomActionForbiddenError,
    TurnState,
)
from collabroom.tools import ToolContext, ToolExecutionError, execute_workspace_tool

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_STATIC_DIR = Path(__file__).resolve().parent / "static"


def sanitize_filename(raw_name: str | None) -> str:
    if not raw_name:
        return "upload.bin"
    leaf = raw_name.replace("\\", "/").split("/")[-1].strip()
    cleaned = _SAFE_FILENAME_RE.sub("_", leaf).strip("._")
    if not cleaned:
        return "upload.bin"
    return cleaned[:100]


def create_app(
    settings: Settings | None = None,
    *,
    http_client: httpx.AsyncClient | None = None,
) -> FastAPI:
    cfg = settings or Settings.from_env()
    cfg.upload_dir.mkdir(parents=True, exist_ok=True)
    store = RoomStore(cfg.database_path)
    hub = RoomHub(store)
    limiter = RoomRateLimiter(
        message_rate=cfg.message_rate,
        message_burst=cfg.message_burst,
        ai_rate=cfg.ai_rate,
        ai_burst=cfg.ai_burst,
        upload_rate=cfg.upload_rate,
        upload_burst=cfg.upload_burst,
    )
    llm_backend = build_llm_backend(cfg, http_client=http_client)

    app = FastAPI(
        title="collabroom",
        version="0.1.0",
        description=(
            "A small multiplayer AI workspace: shared session, shared tools, live presence."
        ),
    )
    app.state.settings = cfg
    app.state.store = store
    app.state.hub = hub

    if _STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

    def _require_room(room_id: str) -> dict[str, Any]:
        room = store.get_room(room_id)
        if room is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Room not found.")
        return room

    def _authenticate(
        room_id: str,
        authorization: Annotated[str | None, Header()] = None,
        token: Annotated[str | None, Query()] = None,
    ) -> TokenClaims:
        _require_room(room_id)
        raw_token = token
        if authorization and authorization.lower().startswith("bearer "):
            raw_token = authorization[7:].strip()
        if not raw_token:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing room session token.",
            )
        try:
            claims = verify_token(
                raw_token,
                secret_key=cfg.secret_key,
                expected_room_id=room_id,
            )
        except AuthError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(exc),
            ) from exc

        participant = store.get_participant(claims.participant_id)
        if participant is None or participant["room_id"] != room_id:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Participant is not registered in this room.",
            )
        return claims

    def _enforce_rate(room_id: str, participant_id: str, action: str) -> None:
        decision = limiter.check(room_id=room_id, participant_id=participant_id, action=action)
        if decision.allowed:
            return
        retry = max(1, int(decision.retry_after_seconds + 0.999))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "error": "rate_limited",
                "action": action,
                "retry_after": retry,
            },
            headers={"Retry-After": str(retry)},
        )

    def _room_snapshot(room_id: str) -> dict[str, Any]:
        room = _require_room(room_id)
        machine = hub.get_machine(room_id)
        return {
            "room": {
                "id": room["id"],
                "name": room["name"],
                "invite_code": room["invite_code"],
                "created_at": room["created_at"],
            },
            "state": machine.snapshot(),
            "scratchpad": {
                "content": room["scratchpad_content"],
                "revision": room["scratchpad_revision"],
                "updated_by": room["scratchpad_updated_by"],
                "updated_at": room["scratchpad_updated_at"],
            },
            "participants": hub.presence_list(room_id),
            "messages": store.list_messages(room_id, limit=100),
            "tool_calls": store.list_tool_calls(room_id, limit=100),
            "files": store.list_files(room_id),
            "capabilities": {
                "llm_mode": cfg.effective_llm_mode,
                "model": cfg.openai_model if cfg.effective_llm_mode == "openai" else "stub-local",
                "max_upload_bytes": cfg.max_upload_bytes,
                "max_scratchpad_chars": cfg.max_scratchpad_chars,
            },
        }

    async def _broadcast_scratchpad(updated_room: dict[str, Any]) -> None:
        await hub.broadcast(
            updated_room["id"],
            {
                "type": "scratchpad.updated",
                "scratchpad": {
                    "content": updated_room["scratchpad_content"],
                    "revision": updated_room["scratchpad_revision"],
                    "updated_by": updated_room["scratchpad_updated_by"],
                    "updated_at": updated_room["scratchpad_updated_at"],
                },
            },
        )

    async def _run_shared_ai_turn(room_id: str, prompt: str, sender_name: str) -> dict[str, Any]:
        lock = hub.get_turn_lock(room_id)
        machine = hub.get_machine(room_id)
        async with lock:
            machine.begin_turn()
            await hub.broadcast(room_id, {"type": "room.state", "state": machine.snapshot()})

            tool_ctx = ToolContext(
                room_id=room_id,
                actor_name=sender_name,
                store=store,
                upload_dir=cfg.upload_dir,
                max_scratchpad_chars=cfg.max_scratchpad_chars,
                on_scratchpad_updated=_broadcast_scratchpad,
            )

            async def _run_tool(tool_name: str, arguments: dict[str, Any]) -> tuple[str, str]:
                machine.begin_tool(tool_name)
                await hub.broadcast(room_id, {"type": "room.state", "state": machine.snapshot()})
                args_json = json.dumps(arguments, sort_keys=True)
                started_row = store.create_tool_call(
                    room_id=room_id,
                    triggered_by=sender_name,
                    tool_name=tool_name,
                    arguments_json=args_json,
                )
                await hub.broadcast(room_id, {"type": "tool.started", "tool_call": started_row})

                t0 = time.perf_counter()
                try:
                    output_text = await execute_workspace_tool(tool_name, arguments, tool_ctx)
                    tool_status = "completed"
                except ToolExecutionError as exc:
                    output_text = json.dumps({"error": str(exc)})
                    tool_status = "failed"
                except Exception as exc:
                    output_text = json.dumps({"error": f"Unexpected tool failure: {exc}"})
                    tool_status = "failed"

                elapsed_ms = max(1, int((time.perf_counter() - t0) * 1000))
                completed_row = store.complete_tool_call(
                    started_row["id"],
                    status=tool_status,
                    output_text=output_text,
                    duration_ms=elapsed_ms,
                )
                machine.finish_tool()
                await hub.broadcast(room_id, {"type": "tool.completed", "tool_call": completed_row})
                await hub.broadcast(room_id, {"type": "room.state", "state": machine.snapshot()})
                return tool_status, output_text

            try:
                turn_result = await llm_backend.run_turn(
                    prompt=prompt,
                    sender_name=sender_name,
                    recent_messages=store.list_messages(room_id, limit=20),
                    available_files=store.list_files(room_id),
                    run_tool=_run_tool,
                )
                assistant_msg = store.add_message(
                    room_id=room_id,
                    sender_id=None,
                    sender_name="Workspace AI",
                    sender_kind="assistant",
                    content=turn_result.content,
                )
                machine.finish_turn()
                await hub.broadcast(room_id, {"type": "chat.message", "message": assistant_msg})
                await hub.broadcast(room_id, {"type": "room.state", "state": machine.snapshot()})
                return assistant_msg
            except Exception as exc:
                err_msg = store.add_message(
                    room_id=room_id,
                    sender_id=None,
                    sender_name="Workspace AI",
                    sender_kind="system",
                    content=f"AI backend error: {type(exc).__name__}. Check local LLM settings.",
                )
                await hub.broadcast(room_id, {"type": "chat.message", "message": err_msg})
                return err_msg
            finally:
                if machine.turn_state != TurnState.IDLE:
                    machine.abort_turn()
                    await hub.broadcast(
                        room_id, {"type": "room.state", "state": machine.snapshot()}
                    )

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    async def index() -> HTMLResponse:
        index_path = _STATIC_DIR / "index.html"
        if not index_path.is_file():
            return HTMLResponse("<h1>collabroom API is running</h1>")
        return HTMLResponse(index_path.read_text(encoding="utf-8"))

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "llm_mode": cfg.effective_llm_mode,
            "max_upload_bytes": cfg.max_upload_bytes,
        }

    @app.post("/api/rooms", status_code=status.HTTP_201_CREATED)
    async def create_room(body: CreateRoomRequest) -> dict[str, Any]:
        room_name = body.name.strip()
        host_name = body.display_name.strip()
        if not room_name or not host_name:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Room name and display name must not be blank.",
            )
        room, host = store.create_room(name=room_name, host_name=host_name)
        hub.get_machine(room["id"])
        token = issue_token(
            secret_key=cfg.secret_key,
            room_id=room["id"],
            participant_id=host["id"],
            display_name=host["display_name"],
            role="host",
            ttl_seconds=cfg.token_ttl_seconds,
        )
        store.add_message(
            room_id=room["id"],
            sender_id=None,
            sender_name="system",
            sender_kind="system",
            content=f"{host['display_name']} created room '{room['name']}'.",
        )
        return {
            "room": {
                "id": room["id"],
                "name": room["name"],
                "invite_code": room["invite_code"],
                "created_at": room["created_at"],
            },
            "participant": host,
            "token": token,
        }

    @app.post("/api/rooms/join")
    async def join_room(body: JoinRoomRequest) -> dict[str, Any]:
        display_name = body.display_name.strip()
        if not display_name:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Display name must not be blank.",
            )
        room = store.get_room_by_invite(body.invite_code)
        if room is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invalid invite code.",
            )
        machine = hub.get_machine(room["id"])
        try:
            machine.assert_can_join()
        except RoomActionForbiddenError as exc:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=str(exc),
            ) from exc

        participant = store.add_participant(
            room_id=room["id"],
            display_name=display_name,
            role="member",
        )
        token = issue_token(
            secret_key=cfg.secret_key,
            room_id=room["id"],
            participant_id=participant["id"],
            display_name=participant["display_name"],
            role="member",
            ttl_seconds=cfg.token_ttl_seconds,
        )
        join_msg = store.add_message(
            room_id=room["id"],
            sender_id=None,
            sender_name="system",
            sender_kind="system",
            content=f"{participant['display_name']} joined the room.",
        )
        await hub.broadcast(room["id"], {"type": "chat.message", "message": join_msg})
        await hub.broadcast(
            room["id"],
            {"type": "presence.updated", "participants": hub.presence_list(room["id"])},
        )
        return {
            "room": {
                "id": room["id"],
                "name": room["name"],
                "invite_code": room["invite_code"],
                "created_at": room["created_at"],
            },
            "participant": participant,
            "token": token,
        }

    @app.get("/api/rooms/{room_id}")
    async def get_room_state(
        room_id: str,
        claims: Annotated[TokenClaims, Depends(_authenticate)],
    ) -> dict[str, Any]:
        del claims
        return _room_snapshot(room_id)

    @app.patch("/api/rooms/{room_id}/lifecycle")
    async def update_room_lifecycle(
        room_id: str,
        body: UpdateLifecycleRequest,
        claims: Annotated[TokenClaims, Depends(_authenticate)],
    ) -> dict[str, Any]:
        if claims.role != "host":
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only the room host can change room lifecycle state.",
            )
        machine = hub.get_machine(room_id)
        try:
            next_state = machine.transition_lifecycle(body.lifecycle)
        except InvalidStateTransitionError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=str(exc),
            ) from exc

        store.set_room_lifecycle(room_id, str(next_state))
        state_snapshot = machine.snapshot()
        await hub.broadcast(room_id, {"type": "room.state", "state": state_snapshot})
        return {"state": state_snapshot}

    @app.get("/api/rooms/{room_id}/export")
    async def export_room(
        room_id: str,
        claims: Annotated[TokenClaims, Depends(_authenticate)],
        format: Annotated[str, Query()] = "md",
    ) -> Response:
        del claims
        fmt = format.strip().lower()
        if fmt not in {"md", "json"}:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="format must be 'md' or 'json'.",
            )
        try:
            filename, media_type, body = export_room_transcript(
                store, room_id, "json" if fmt == "json" else "md"
            )
        except ExportError as exc:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
        return Response(
            content=body,
            media_type=media_type,
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )

    @app.put("/api/rooms/{room_id}/scratchpad")
    async def put_scratchpad(
        room_id: str,
        body: UpdateScratchpadRequest,
        claims: Annotated[TokenClaims, Depends(_authenticate)],
    ) -> dict[str, Any]:
        machine = hub.get_machine(room_id)
        try:
            machine.assert_can_collaborate()
        except RoomActionForbiddenError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc

        if len(body.content) > cfg.max_scratchpad_chars:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=f"Scratchpad exceeds max length ({cfg.max_scratchpad_chars} chars).",
            )
        updated = store.update_scratchpad(
            room_id=room_id,
            content=body.content,
            updated_by=claims.display_name,
        )
        await _broadcast_scratchpad(updated)
        return {
            "scratchpad": {
                "content": updated["scratchpad_content"],
                "revision": updated["scratchpad_revision"],
                "updated_by": updated["scratchpad_updated_by"],
                "updated_at": updated["scratchpad_updated_at"],
            }
        }

    @app.post("/api/rooms/{room_id}/files", status_code=status.HTTP_201_CREATED)
    async def upload_room_file(
        room_id: str,
        claims: Annotated[TokenClaims, Depends(_authenticate)],
        file: Annotated[UploadFile, File(...)],
    ) -> dict[str, Any]:
        machine = hub.get_machine(room_id)
        try:
            machine.assert_can_collaborate()
        except RoomActionForbiddenError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        _enforce_rate(room_id, claims.participant_id, "upload")

        safe_name = sanitize_filename(file.filename)
        file_id = uuid.uuid4().hex[:12]
        room_dir = (cfg.upload_dir / room_id).resolve()
        room_dir.mkdir(parents=True, exist_ok=True)
        dest_path = (room_dir / f"{file_id}_{safe_name}").resolve()
        if not dest_path.is_relative_to(room_dir):
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid filename.")

        total_bytes = 0
        try:
            with dest_path.open("wb") as handle:
                while True:
                    chunk = await file.read(65_536)
                    if not chunk:
                        break
                    total_bytes += len(chunk)
                    if total_bytes > cfg.max_upload_bytes:
                        raise HTTPException(
                            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                            detail=(
                                f"File exceeds maximum upload cap of {cfg.max_upload_bytes} bytes."
                            ),
                        )
                    handle.write(chunk)
        except HTTPException:
            dest_path.unlink(missing_ok=True)
            raise
        finally:
            await file.close()

        if total_bytes == 0:
            dest_path.unlink(missing_ok=True)
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot upload an empty file.",
            )

        content_type = (file.content_type or "application/octet-stream").split(";")[0].strip()
        record = store.add_file(
            file_id=file_id,
            room_id=room_id,
            uploader_id=claims.participant_id,
            uploader_name=claims.display_name,
            filename=safe_name,
            content_type=content_type,
            size_bytes=total_bytes,
            storage_path=str(dest_path),
        )
        public_record = {k: v for k, v in record.items() if k != "storage_path"}
        await hub.broadcast(room_id, {"type": "file.uploaded", "file": public_record})
        return {"file": public_record}

    @app.get("/api/rooms/{room_id}/files/{file_id}")
    async def download_room_file(
        room_id: str,
        file_id: str,
        claims: Annotated[TokenClaims, Depends(_authenticate)],
    ) -> FileResponse:
        del claims
        record = store.get_file(room_id, file_id)
        if record is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")
        room_dir = (cfg.upload_dir / room_id).resolve()
        file_path = Path(record["storage_path"]).resolve()
        if not file_path.is_relative_to(room_dir) or not file_path.is_file():
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File missing.")
        return FileResponse(
            path=file_path,
            media_type="application/octet-stream",
            filename=record["filename"],
            headers={"X-Content-Type-Options": "nosniff"},
        )

    @app.post("/api/rooms/{room_id}/messages", status_code=status.HTTP_201_CREATED)
    async def post_room_message(
        room_id: str,
        body: SendPromptRequest,
        claims: Annotated[TokenClaims, Depends(_authenticate)],
    ) -> dict[str, Any]:
        machine = hub.get_machine(room_id)
        try:
            machine.assert_can_collaborate()
        except RoomActionForbiddenError as exc:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
        _enforce_rate(room_id, claims.participant_id, "message")

        text = body.content.strip()
        if not text:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Message content must not be blank.",
            )
        user_msg = store.add_message(
            room_id=room_id,
            sender_id=claims.participant_id,
            sender_name=claims.display_name,
            sender_kind="user",
            content=text,
        )
        await hub.broadcast(room_id, {"type": "chat.message", "message": user_msg})
        assistant_msg: dict[str, Any] | None = None
        if should_trigger_ai(text, body.ask_ai):
            _enforce_rate(room_id, claims.participant_id, "ai")
            assistant_msg = await _run_shared_ai_turn(room_id, text, claims.display_name)
        return {"message": user_msg, "assistant_message": assistant_msg}

    @app.websocket("/ws/rooms/{room_id}")
    async def room_websocket(
        websocket: WebSocket,
        room_id: str,
        token: Annotated[str, Query()] = "",
    ) -> None:
        await websocket.accept()
        if store.get_room(room_id) is None:
            await websocket.close(code=4404, reason="Room not found.")
            return
        try:
            claims = verify_token(
                token,
                secret_key=cfg.secret_key,
                expected_room_id=room_id,
            )
        except AuthError as exc:
            await websocket.close(code=4401, reason=str(exc)[:100])
            return

        participant = store.get_participant(claims.participant_id)
        if participant is None or participant["room_id"] != room_id:
            await websocket.close(code=4403, reason="Participant not in room.")
            return

        hub.register(
            room_id=room_id,
            websocket=websocket,
            participant_id=claims.participant_id,
            display_name=claims.display_name,
            role=claims.role,
        )
        try:
            await websocket.send_json(
                {
                    "type": "room.snapshot",
                    "you": {
                        "id": claims.participant_id,
                        "display_name": claims.display_name,
                        "role": claims.role,
                    },
                    **_room_snapshot(room_id),
                }
            )
            await hub.broadcast(
                room_id,
                {"type": "presence.updated", "participants": hub.presence_list(room_id)},
            )

            while True:
                raw = await websocket.receive_text()
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    await websocket.send_json(
                        {"type": "error", "detail": "Invalid JSON message frame."}
                    )
                    continue

                if not isinstance(event, dict):
                    await websocket.send_json(
                        {"type": "error", "detail": "Frame must be a JSON object."}
                    )
                    continue

                event_type = event.get("type")
                if event_type == "ping":
                    await websocket.send_json({"type": "pong"})
                    continue

                machine = hub.get_machine(room_id)
                try:
                    machine.assert_can_collaborate()
                except RoomActionForbiddenError as exc:
                    await websocket.send_json({"type": "error", "detail": str(exc)})
                    continue

                if event_type == "chat.send":
                    content = str(event.get("content", "")).strip()
                    if not content or len(content) > 4000:
                        await websocket.send_json(
                            {
                                "type": "error",
                                "detail": "Message must be between 1 and 4000 characters.",
                            }
                        )
                        continue
                    ask_ai = bool(event.get("ask_ai", False))
                    msg_decision = limiter.check(
                        room_id=room_id,
                        participant_id=claims.participant_id,
                        action="message",
                    )
                    if not msg_decision.allowed:
                        await websocket.send_json(
                            {
                                "type": "error",
                                "detail": "rate_limited",
                                "retry_after": max(
                                    1, int(msg_decision.retry_after_seconds + 0.999)
                                ),
                            }
                        )
                        continue
                    user_msg = store.add_message(
                        room_id=room_id,
                        sender_id=claims.participant_id,
                        sender_name=claims.display_name,
                        sender_kind="user",
                        content=content,
                    )
                    await hub.broadcast(room_id, {"type": "chat.message", "message": user_msg})
                    if should_trigger_ai(content, ask_ai):
                        ai_decision = limiter.check(
                            room_id=room_id,
                            participant_id=claims.participant_id,
                            action="ai",
                        )
                        if not ai_decision.allowed:
                            await websocket.send_json(
                                {
                                    "type": "error",
                                    "detail": "rate_limited",
                                    "retry_after": max(
                                        1, int(ai_decision.retry_after_seconds + 0.999)
                                    ),
                                }
                            )
                            continue
                        await _run_shared_ai_turn(room_id, content, claims.display_name)
                elif event_type == "scratchpad.update":
                    pad_text = str(event.get("content", ""))
                    if len(pad_text) > cfg.max_scratchpad_chars:
                        await websocket.send_json(
                            {
                                "type": "error",
                                "detail": (
                                    f"Scratchpad exceeds max length ({cfg.max_scratchpad_chars})."
                                ),
                            }
                        )
                        continue
                    updated = store.update_scratchpad(
                        room_id=room_id,
                        content=pad_text,
                        updated_by=claims.display_name,
                    )
                    await _broadcast_scratchpad(updated)
                else:
                    await websocket.send_json(
                        {"type": "error", "detail": f"Unknown event type: {event_type}"}
                    )
        except WebSocketDisconnect:
            pass
        finally:
            hub.unregister(room_id=room_id, websocket=websocket)
            await hub.broadcast(
                room_id,
                {"type": "presence.updated", "participants": hub.presence_list(room_id)},
            )

    return app
