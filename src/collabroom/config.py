"""Environment-driven configuration for collabroom."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

LLMMode = Literal["auto", "openai", "stub"]
EffectiveLLMMode = Literal["openai", "stub"]

_PROCESS_FALLBACK_SECRET = secrets.token_urlsafe(32)


@dataclass(slots=True)
class Settings:
    database_path: Path = field(default_factory=lambda: Path("./data/collabroom.db"))
    upload_dir: Path = field(default_factory=lambda: Path("./data/uploads"))
    secret_key: str = field(default_factory=lambda: _PROCESS_FALLBACK_SECRET)
    token_ttl_seconds: int = 86_400
    max_upload_bytes: int = 1_048_576
    max_scratchpad_chars: int = 65_536
    llm_mode: LLMMode = "auto"
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"

    @property
    def effective_llm_mode(self) -> EffectiveLLMMode:
        if self.llm_mode == "openai":
            return "openai"
        if self.llm_mode == "stub":
            return "stub"
        return "openai" if self.openai_api_key else "stub"

    @classmethod
    def from_env(cls) -> Settings:
        raw_mode = os.getenv("COLLABROOM_LLM_MODE", "auto").strip().lower()
        llm_mode: LLMMode = raw_mode if raw_mode in {"auto", "openai", "stub"} else "auto"  # type: ignore[assignment]
        api_key = os.getenv("OPENAI_API_KEY", "").strip() or None
        secret = os.getenv("COLLABROOM_SECRET_KEY", "").strip() or _PROCESS_FALLBACK_SECRET
        return cls(
            database_path=Path(os.getenv("COLLABROOM_DB_PATH", "./data/collabroom.db")),
            upload_dir=Path(os.getenv("COLLABROOM_UPLOAD_DIR", "./data/uploads")),
            secret_key=secret,
            token_ttl_seconds=max(60, int(os.getenv("COLLABROOM_TOKEN_TTL_SECONDS", "86400"))),
            max_upload_bytes=max(1024, int(os.getenv("COLLABROOM_MAX_UPLOAD_BYTES", "1048576"))),
            max_scratchpad_chars=max(
                256, int(os.getenv("COLLABROOM_MAX_SCRATCHPAD_CHARS", "65536"))
            ),
            llm_mode=llm_mode,
            openai_api_key=api_key,
            openai_base_url=os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/"),
            openai_model=os.getenv("COLLABROOM_MODEL", "gpt-4o-mini").strip() or "gpt-4o-mini",
        )
