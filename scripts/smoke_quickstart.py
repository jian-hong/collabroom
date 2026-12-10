#!/usr/bin/env python3
"""Run the README 60-second quickstart commands exactly, then smoke the HTTP API."""

from __future__ import annotations

import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
EXPECTED = [
    "python3 -m venv .venv",
    ". .venv/bin/activate",
    "pip install -e .",
    "COLLABROOM_LLM_MODE=stub collabroom --host 127.0.0.1 --port 8000",
]


def extract_quickstart() -> str:
    text = README.read_text(encoding="utf-8")
    match = re.search(
        r"<!-- QUICKSTART:BEGIN -->.*?```bash\n(.*?)```.*?<!-- QUICKSTART:END -->",
        text,
        flags=re.S,
    )
    if not match:
        raise SystemExit("README is missing the QUICKSTART markers and bash fence.")
    return match.group(1).strip()


def wait_health(url: str, timeout_s: float = 20.0) -> None:
    deadline = time.time() + timeout_s
    last_error = ""
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_error = str(exc)
        time.sleep(0.2)
    raise SystemExit(f"Server did not become healthy: {last_error}")


def main() -> int:
    block = extract_quickstart()
    for line in EXPECTED:
        if line not in block.splitlines():
            raise SystemExit(f"README quickstart drifted from verified commands: {line}")

    with tempfile.TemporaryDirectory(prefix="collabroom-smoke-") as tmp:
        work = Path(tmp)
        env = os.environ.copy()
        env["COLLABROOM_LLM_MODE"] = "stub"
        env["COLLABROOM_DB_PATH"] = str(work / "collabroom.db")
        env["COLLABROOM_UPLOAD_DIR"] = str(work / "uploads")
        env["COLLABROOM_SECRET_KEY"] = "ci-smoke-secret-key-not-for-production"
        env.pop("OPENAI_API_KEY", None)

        subprocess.run(["python3", "-m", "venv", str(work / ".venv")], check=True)
        pip = work / ".venv" / "bin" / "pip"
        python = work / ".venv" / "bin" / "python"
        collabroom = work / ".venv" / "bin" / "collabroom"
        subprocess.run([str(pip), "install", "-e", str(ROOT)], check=True, cwd=ROOT)
        proc = subprocess.Popen(
            [str(collabroom), "--host", "127.0.0.1", "--port", "8000"],
            cwd=ROOT,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        try:
            wait_health("http://127.0.0.1:8000/api/health")
            req = urllib.request.Request(
                "http://127.0.0.1:8000/api/rooms",
                data=b'{"name":"Smoke Room","display_name":"CI"}',
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=5) as resp:
                if resp.status != 201:
                    raise SystemExit(f"Create room failed: HTTP {resp.status}")
            print("quickstart smoke: ok")
            print(f"python={python}")
            return 0
        finally:
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())
