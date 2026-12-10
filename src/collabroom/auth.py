"""Compact HMAC-SHA256 participant session tokens."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Literal

ParticipantRole = Literal["host", "member"]
_TOKEN_VERSION = "v1"


class AuthError(ValueError):
    """Raised when a session token is missing, malformed, tampered, or expired."""


@dataclass(frozen=True, slots=True)
class TokenClaims:
    room_id: str
    participant_id: str
    display_name: str
    role: ParticipantRole
    iat: int
    exp: int


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * (-len(encoded) % 4)
    try:
        return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))
    except Exception as exc:
        raise AuthError("Malformed base64 segment in token.") from exc


def _sign_segment(signing_input: str, secret_key: str) -> str:
    digest = hmac.digest(secret_key.encode("utf-8"), signing_input.encode("ascii"), hashlib.sha256)
    return _b64url_encode(digest)


def issue_token(
    *,
    secret_key: str,
    room_id: str,
    participant_id: str,
    display_name: str,
    role: ParticipantRole = "member",
    ttl_seconds: int = 86_400,
    now: int | None = None,
) -> str:
    if not secret_key:
        raise ValueError("secret_key must be non-empty.")
    if role not in {"host", "member"}:
        raise ValueError(f"Unsupported role: {role}")
    if ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be positive.")

    issued_at = int(time.time()) if now is None else int(now)
    payload = {
        "rid": room_id,
        "pid": participant_id,
        "name": display_name,
        "role": role,
        "iat": issued_at,
        "exp": issued_at + ttl_seconds,
    }
    payload_segment = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    signing_input = f"{_TOKEN_VERSION}.{payload_segment}"
    signature = _sign_segment(signing_input, secret_key)
    return f"{signing_input}.{signature}"


def verify_token(
    token: str,
    *,
    secret_key: str,
    expected_room_id: str | None = None,
    now: int | None = None,
) -> TokenClaims:
    if not token or not isinstance(token, str):
        raise AuthError("Token is required.")

    parts = token.strip().split(".")
    if len(parts) != 3:
        raise AuthError("Invalid token format.")

    version, payload_segment, provided_sig = parts
    if version != _TOKEN_VERSION or not payload_segment or not provided_sig:
        raise AuthError("Unsupported token version or empty segment.")

    signing_input = f"{version}.{payload_segment}"
    expected_sig = _sign_segment(signing_input, secret_key)
    if not hmac.compare_digest(provided_sig, expected_sig):
        raise AuthError("Invalid token signature.")

    try:
        data = json.loads(_b64url_decode(payload_segment).decode("utf-8"))
    except AuthError:
        raise
    except Exception as exc:
        raise AuthError("Malformed token JSON payload.") from exc

    if not isinstance(data, dict):
        raise AuthError("Token payload must be an object.")

    room_id = data.get("rid")
    participant_id = data.get("pid")
    display_name = data.get("name")
    role = data.get("role")
    iat = data.get("iat")
    exp = data.get("exp")

    if not isinstance(room_id, str) or not room_id:
        raise AuthError("Token missing required identity claims.")
    if not isinstance(participant_id, str) or not participant_id:
        raise AuthError("Token missing required identity claims.")
    if not isinstance(display_name, str) or not display_name:
        raise AuthError("Token missing required identity claims.")
    if role not in {"host", "member"}:
        raise AuthError("Invalid role claim.")
    if not isinstance(iat, int) or not isinstance(exp, int):
        raise AuthError("Invalid timestamp claims.")

    current_time = int(time.time()) if now is None else int(now)
    if current_time >= exp:
        raise AuthError("Token has expired.")

    if expected_room_id is not None and room_id != expected_room_id:
        raise AuthError("Token does not belong to the requested room.")

    role_value: ParticipantRole = "host" if role == "host" else "member"
    return TokenClaims(
        room_id=room_id,
        participant_id=participant_id,
        display_name=display_name,
        role=role_value,
        iat=iat,
        exp=exp,
    )
