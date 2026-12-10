"""Unit tests for HMAC-SHA256 room session tokens."""

from __future__ import annotations

import base64
import json

import pytest

from collabroom.auth import AuthError, issue_token, verify_token

SECRET = "unit-test-hmac-secret-key-0123456789"


def test_issue_token_rejects_empty_secret_and_invalid_ttl() -> None:
    with pytest.raises(ValueError):
        issue_token(
            secret_key="",
            room_id="r",
            participant_id="p",
            display_name="A",
        )
    with pytest.raises(ValueError):
        issue_token(
            secret_key=SECRET,
            room_id="r",
            participant_id="p",
            display_name="A",
            ttl_seconds=0,
        )
    with pytest.raises(ValueError):
        issue_token(
            secret_key=SECRET,
            room_id="r",
            participant_id="p",
            display_name="A",
            role="admin",  # type: ignore[arg-type]
        )


def test_issue_and_verify_token_roundtrip() -> None:
    token = issue_token(
        secret_key=SECRET,
        room_id="room_alpha",
        participant_id="user_01",
        display_name="Alice",
        role="host",
        ttl_seconds=3600,
        now=1_700_000_000,
    )
    claims = verify_token(
        token,
        secret_key=SECRET,
        expected_room_id="room_alpha",
        now=1_700_000_500,
    )
    assert claims.room_id == "room_alpha"
    assert claims.participant_id == "user_01"
    assert claims.display_name == "Alice"
    assert claims.role == "host"
    assert claims.iat == 1_700_000_000
    assert claims.exp == 1_700_003_600


def test_verify_rejects_tampered_payload_or_wrong_secret() -> None:
    token = issue_token(
        secret_key=SECRET,
        room_id="room_alpha",
        participant_id="user_01",
        display_name="Alice",
        role="member",
        now=1_700_000_000,
    )
    version, _, sig = token.split(".")
    forged_payload = (
        base64.urlsafe_b64encode(
            json.dumps(
                {
                    "rid": "room_alpha",
                    "pid": "user_01",
                    "name": "Alice",
                    "role": "host",
                    "iat": 1_700_000_000,
                    "exp": 1_700_086_400,
                }
            ).encode("utf-8")
        )
        .rstrip(b"=")
        .decode("ascii")
    )
    tampered = f"{version}.{forged_payload}.{sig}"
    with pytest.raises(AuthError, match="signature"):
        verify_token(tampered, secret_key=SECRET, now=1_700_000_010)
    with pytest.raises(AuthError, match="signature"):
        verify_token(token, secret_key="different-secret", now=1_700_000_010)


def test_verify_rejects_expired_token() -> None:
    token = issue_token(
        secret_key=SECRET,
        room_id="room_alpha",
        participant_id="user_01",
        display_name="Alice",
        ttl_seconds=60,
        now=1_700_000_000,
    )
    with pytest.raises(AuthError, match="expired"):
        verify_token(token, secret_key=SECRET, now=1_700_000_060)


def test_verify_rejects_wrong_room_id() -> None:
    token = issue_token(
        secret_key=SECRET,
        room_id="room_alpha",
        participant_id="user_01",
        display_name="Alice",
        now=1_700_000_000,
    )
    with pytest.raises(AuthError, match="room"):
        verify_token(
            token,
            secret_key=SECRET,
            expected_room_id="room_beta",
            now=1_700_000_010,
        )


@pytest.mark.parametrize(
    "bad_token",
    [
        "",
        "not-a-token",
        "v2.abc.def",
        "v1..sig",
        "v1.@@@.sig",
    ],
)
def test_verify_rejects_malformed_tokens(bad_token: str) -> None:
    with pytest.raises(AuthError):
        verify_token(bad_token, secret_key=SECRET)
