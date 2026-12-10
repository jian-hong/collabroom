"""Ensure the README 60-second quickstart block stays copy-pasteable."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"

EXPECTED_LINES = [
    "python3 -m venv .venv",
    ". .venv/bin/activate",
    "pip install -e .",
    "COLLABROOM_LLM_MODE=stub collabroom --host 127.0.0.1 --port 8000",
]


def test_readme_contains_verified_quickstart_commands() -> None:
    text = README.read_text(encoding="utf-8")
    start = text.find("<!-- QUICKSTART:BEGIN -->")
    end = text.find("<!-- QUICKSTART:END -->")
    assert start != -1 and end != -1 and end > start
    block = text[start:end]
    for line in EXPECTED_LINES:
        assert line in block, f"Missing quickstart line: {line}"
