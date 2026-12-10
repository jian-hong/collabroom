"""Canonical backlog definitions and idempotent GitHub Issues sync helper."""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class BacklogItem:
    number: int
    title: str
    summary: str
    acceptance_criteria: tuple[str, ...]

    def to_issue_payload(self) -> dict[str, object]:
        bullets = "\n".join(f"- [ ] {criterion}" for criterion in self.acceptance_criteria)
        body = (
            f"## Summary\n\n{self.summary}\n\n"
            f"## Acceptance Criteria\n\n{bullets}\n\n"
            f"Tracked from `ROADMAP.md` item #{self.number}."
        )
        return {
            "title": self.title,
            "body": body,
            "labels": ["enhancement"],
        }


BACKLOG_ITEMS: tuple[BacklogItem, ...] = (
    BacklogItem(
        number=1,
        title="Role-based tools (viewer vs editor)",
        summary=(
            "Introduce viewer and editor participant roles so read-only participants "
            "can observe rooms without mutating state or running write tools."
        ),
        acceptance_criteria=(
            "Extend participant roles to support host, editor, and viewer.",
            "Block write tools, scratchpad edits, and file uploads for viewers.",
            "Add unit and WebSocket integration tests covering role enforcement.",
        ),
    ),
    BacklogItem(
        number=2,
        title="Voice notes stub",
        summary=(
            "Add a lightweight audio attachment and transcript stub flow so "
            "participants can drop short voice notes into a room."
        ),
        acceptance_criteria=(
            "Accept size-capped audio clips in the room upload pipeline.",
            (
                "Provide an offline stub transcription adapter alongside optional "
                "Whisper-compatible API configuration."
            ),
            "Render inline playback and transcript preview in the room timeline.",
        ),
    ),
    BacklogItem(
        number=3,
        title="Export session transcript",
        summary=(
            "Allow participants to export the room chat history, tool calls, "
            "and scratchpad as Markdown or JSON."
        ),
        acceptance_criteria=(
            "Add GET /api/rooms/{room_id}/export?format=md|json authenticated endpoint.",
            "Include messages, tool call inputs/outputs, and current scratchpad snapshot.",
            "Add download trigger in the workspace header.",
        ),
    ),
    BacklogItem(
        number=4,
        title="Plug routevault as the LLM backend",
        summary=(
            "Add first-class configuration and docs for routing LLM requests "
            "through routevault as an OpenAI-compatible gateway."
        ),
        acceptance_criteria=(
            "Support optional routevault headers and model routing metadata in the LLM client.",
            "Document local docker-compose wiring with routevault.",
            "Add mock transport tests verifying header forwarding and fallback handling.",
        ),
    ),
    BacklogItem(
        number=5,
        title="Yjs / CRDT shared editor",
        summary=(
            "Upgrade the shared scratchpad from last-write-wins snapshots to "
            "conflict-free collaborative editing with Yjs."
        ),
        acceptance_criteria=(
            "Sync Yjs document updates over a dedicated binary or encoded WebSocket channel.",
            "Persist compacted CRDT state snapshots in SQLite.",
            "Verify concurrent edits from two clients merge without lost characters.",
        ),
    ),
    BacklogItem(
        number=6,
        title="Rate limits per room",
        summary=(
            "Enforce configurable token-bucket rate limits per room and per "
            "participant for messages, AI turns, and uploads."
        ),
        acceptance_criteria=(
            "Implement in-memory token bucket limiter keyed by room_id and participant_id.",
            "Return HTTP 429 or structured WebSocket rate_limited errors with retry_after.",
            "Add deterministic clock unit tests for burst and refill behavior.",
        ),
    ),
    BacklogItem(
        number=7,
        title="Moderated mode (approve tool calls)",
        summary=(
            "Allow room hosts to require explicit approval before tool calls "
            "execute in moderated rooms."
        ),
        acceptance_criteria=(
            "Add awaiting_approval state to the room turn state machine.",
            "Broadcast pending tool call proposals with Approve / Reject controls for hosts.",
            "Resume or cancel the assistant turn based on host decision.",
        ),
    ),
    BacklogItem(
        number=8,
        title="Mobile-friendly CSS",
        summary=(
            "Refine responsive layout with tabbed drawers so presence, chat, "
            "and scratchpad work cleanly on narrow viewports."
        ),
        acceptance_criteria=(
            "Add single-pane tab switcher below 768px viewport width.",
            "Prevent virtual keyboard overlap on the chat composer.",
            "Verify layout across mobile viewport sizes.",
        ),
    ),
    BacklogItem(
        number=9,
        title="OAuth login optional",
        summary=(
            "Support optional GitHub or OIDC sign-in while keeping anonymous "
            "invite-code joins as the zero-config default."
        ),
        acceptance_criteria=(
            "Add optional OAuth callback endpoints gated behind environment flags.",
            "Bind verified account identity to issued room tokens when enabled.",
            "Keep anonymous display-name flow working unchanged when OAuth is disabled.",
        ),
    ),
    BacklogItem(
        number=10,
        title="Prometheus metrics",
        summary=(
            "Expose optional /metrics instrumentation for active rooms, "
            "WebSocket connections, tool call latency, and upload bytes."
        ),
        acceptance_criteria=(
            "Track gauges and histograms without external collector requirement.",
            "Gate /metrics endpoint behind COLLABROOM_ENABLE_METRICS.",
            "Add scrape format tests.",
        ),
    ),
    BacklogItem(
        number=11,
        title="Snapshot / restore room state",
        summary=(
            "Support exporting a portable room snapshot archive and restoring "
            "it into a fresh instance."
        ),
        acceptance_criteria=(
            (
                "Bundle room metadata, messages, tool calls, scratchpad, and "
                "uploaded files into a zip archive."
            ),
            "Validate schema version and size limits on restore.",
            "Add round-trip snapshot and restore integration test.",
        ),
    ),
    BacklogItem(
        number=12,
        title="Example: pair-programming with an agent",
        summary=(
            "Provide a runnable walkthrough showing two developers collaborating "
            "with an AI coding helper on shared files and notes."
        ),
        acceptance_criteria=(
            "Add examples/pair_programming/ sample files and scripted prompt guide.",
            (
                "Demonstrate reading an uploaded snippet, calculating complexity "
                "metrics, and updating the scratchpad."
            ),
            "Link walkthrough from README.",
        ),
    ),
    BacklogItem(
        number=13,
        title="Stress test: 20 clients",
        summary=(
            "Add an async load harness simulating 20 concurrent WebSocket clients in a single room."
        ),
        acceptance_criteria=(
            "Measure broadcast fan-out latency and message ordering across 20 clients.",
            "Assert zero dropped events and clean disconnect teardown.",
            "Document benchmark command and baseline numbers.",
        ),
    ),
    BacklogItem(
        number=14,
        title="Docs: threat model (local network)",
        summary=(
            "Document security assumptions, trust boundaries, invite-code entropy, "
            "upload caps, and BYOK handling for LAN deployments."
        ),
        acceptance_criteria=(
            "Add docs/THREAT_MODEL.md covering assets, adversaries, and mitigations.",
            "Document reverse-proxy TLS recommendations when exposing beyond localhost.",
            "Link threat model from README security notice.",
        ),
    ),
    BacklogItem(
        number=15,
        title="Helm sketch",
        summary=(
            "Provide a minimal Helm chart sketch for single-replica StatefulSet "
            "deployment with persistent SQLite + uploads PVC."
        ),
        acceptance_criteria=(
            "Add deploy/helm/collabroom/ templates for StatefulSet, Service, Secret, and PVC.",
            "Document single-replica SQLite constraint in chart values and README.",
            "Validate chart rendering with helm lint in CI when present.",
        ),
    ),
)

Requester = Callable[[str, str, dict[str, object] | None, str], object]


def _default_github_requester(
    method: str, url: str, payload: dict[str, object] | None, token: str
) -> object:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {
        "Accept": "application/vnd.github+json",
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "collabroom-backlog-sync",
    }
    if body is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def sync_backlog_issues(
    *,
    repo: str,
    token: str,
    dry_run: bool = False,
    requester: Requester = _default_github_requester,
) -> list[dict[str, object]]:
    """Create missing backlog GitHub issues labeled enhancement without closing or duplicating."""
    base = f"https://api.github.com/repos/{repo}"
    existing_titles: set[str] = set()
    if not dry_run:
        page = 1
        while True:
            raw = requester(
                "GET",
                f"{base}/issues?state=all&per_page=100&page={page}",
                None,
                token,
            )
            if not isinstance(raw, list) or not raw:
                break
            for entry in raw:
                if isinstance(entry, dict) and "pull_request" not in entry:
                    title = entry.get("title")
                    if isinstance(title, str):
                        existing_titles.add(title.strip().lower())
            if len(raw) < 100:
                break
            page += 1

    results: list[dict[str, object]] = []
    for item in BACKLOG_ITEMS:
        payload = item.to_issue_payload()
        if item.title.strip().lower() in existing_titles:
            results.append({"number": item.number, "title": item.title, "action": "skipped"})
            continue
        if dry_run:
            results.append({"number": item.number, "title": item.title, "action": "dry_run"})
            continue
        created = requester("POST", f"{base}/issues", payload, token)
        url = created.get("html_url") if isinstance(created, dict) else None
        issue_num = created.get("number") if isinstance(created, dict) else None
        results.append(
            {
                "number": item.number,
                "title": item.title,
                "action": "created",
                "issue_number": issue_num,
                "html_url": url,
            }
        )
    return results
