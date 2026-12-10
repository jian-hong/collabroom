"""Deterministic in-memory token-bucket rate limiter for room actions."""

from __future__ import annotations

import time
from dataclasses import dataclass


@dataclass(slots=True)
class RateLimitDecision:
    allowed: bool
    retry_after_seconds: float
    remaining: float


class TokenBucket:
    """Simple token bucket with a pluggable clock for unit tests."""

    def __init__(self, *, rate_per_second: float, burst: float) -> None:
        if rate_per_second <= 0:
            raise ValueError("rate_per_second must be positive.")
        if burst <= 0:
            raise ValueError("burst must be positive.")
        self.rate_per_second = rate_per_second
        self.burst = burst
        self._tokens = burst
        self._updated_at = 0.0

    def consume(self, *, now: float, tokens: float = 1.0) -> RateLimitDecision:
        if tokens <= 0:
            raise ValueError("tokens must be positive.")
        elapsed = max(0.0, now - self._updated_at)
        self._tokens = min(self.burst, self._tokens + elapsed * self.rate_per_second)
        self._updated_at = now
        if self._tokens >= tokens:
            self._tokens -= tokens
            return RateLimitDecision(allowed=True, retry_after_seconds=0.0, remaining=self._tokens)
        deficit = tokens - self._tokens
        retry_after = deficit / self.rate_per_second
        return RateLimitDecision(
            allowed=False, retry_after_seconds=retry_after, remaining=self._tokens
        )


class RoomRateLimiter:
    """Per-room, per-participant, per-action token buckets."""

    def __init__(
        self,
        *,
        message_rate: float = 8.0,
        message_burst: float = 16.0,
        ai_rate: float = 1.0,
        ai_burst: float = 3.0,
        upload_rate: float = 1.0,
        upload_burst: float = 3.0,
    ) -> None:
        self._rates = {
            "message": (message_rate, message_burst),
            "ai": (ai_rate, ai_burst),
            "upload": (upload_rate, upload_burst),
        }
        self._buckets: dict[tuple[str, str, str], TokenBucket] = {}

    def check(
        self,
        *,
        room_id: str,
        participant_id: str,
        action: str,
        now: float | None = None,
    ) -> RateLimitDecision:
        if action not in self._rates:
            raise ValueError(f"Unknown rate-limit action: {action}")
        key = (room_id, participant_id, action)
        bucket = self._buckets.get(key)
        if bucket is None:
            rate, burst = self._rates[action]
            bucket = TokenBucket(rate_per_second=rate, burst=burst)
            self._buckets[key] = bucket
        return bucket.consume(now=time.monotonic() if now is None else now)
