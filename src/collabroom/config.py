"""Environment-driven configuration for collabroom."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

LLMMode = Literal["auto", "openai", "stub"]
EffectiveLLMMode = Literal["openai", "stub"]

_SECRET_FILENAME = ".collabroom_secret"


def load_or_create_secret(db_path: Path) -> str:
    """Share one HMAC secret across workers by persisting it next to the SQLite file."""
    secret_path = Path(db_path).expanduser().resolve().parent / _SECRET_FILENAME
    if secret_path.is_file():
        existing = secret_path.read_text(encoding="utf-8").strip()
        if existing:
            return existing
    generated = secrets.token_urlsafe(32)
    secret_path.parent.mkdir(parents=True, exist_ok=True)
    secret_path.write_text(generated + "\n", encoding="utf-8")
    try:
        secret_path.chmod(0o600)
    except OSError:
        pass
    return generated


@dataclass(slots=True)
class Settings:
    database_path: Path = field(default_factory=lambda: Path("./data/collabroom.db"))
    upload_dir: Path = field(default_factory=lambda: Path("./data/uploads"))
    secret_key: str = field(default_factory=lambda: secrets.token_urlsafe(32))
    token_ttl_seconds: int = 86_400
    max_upload_bytes: int = 1_048_576
    max_scratchpad_chars: int = 65_536
    llm_mode: LLMMode = "auto"
    openai_api_key: str | None = None
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    message_rate: float = 8.0
    message_burst: float = 16.0
    ai_rate: float = 1.0
    ai_burst: float = 3.0
    upload_rate: float = 1.0
    upload_burst: float = 3.0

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
        llm_mode: LLMMode
        if raw_mode == "openai":
            llm_mode = "openai"
        elif raw_mode == "stub":
            llm_mode = "stub"
        else:
            llm_mode = "auto"
        api_key = os.getenv("OPENAI_API_KEY", "").strip() or None
        database_path = Path(os.getenv("COLLABROOM_DB_PATH", "./data/collabroom.db"))
        env_secret = os.getenv("COLLABROOM_SECRET_KEY", "").strip()
        secret = env_secret or load_or_create_secret(database_path)
        return cls(
            database_path=database_path,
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
            message_rate=float(os.getenv("COLLABROOM_MESSAGE_RATE", "8")),
            message_burst=float(os.getenv("COLLABROOM_MESSAGE_BURST", "16")),
            ai_rate=float(os.getenv("COLLABROOM_AI_RATE", "1")),
            ai_burst=float(os.getenv("COLLABROOM_AI_BURST", "3")),
            upload_rate=float(os.getenv("COLLABROOM_UPLOAD_RATE", "1")),
            upload_burst=float(os.getenv("COLLABROOM_UPLOAD_BURST", "3")),
        )
