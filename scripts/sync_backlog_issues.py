#!/usr/bin/env python3
"""Sync collabroom ROADMAP backlog items to GitHub Issues labeled enhancement."""

from __future__ import annotations

import argparse
import json
import os
import sys

from collabroom.backlog import sync_backlog_issues


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo",
        default=os.getenv("GITHUB_REPOSITORY", "jian-hong/collabroom"),
        help="Target GitHub owner/repo (default: jian-hong/collabroom).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Print planned issue actions without calling GitHub.",
    )
    args = parser.parse_args(argv)

    token = os.getenv("GITHUB_TOKEN", "").strip()
    if not args.dry_run and not token:
        print(
            "Error: GITHUB_TOKEN environment variable is required unless --dry-run is set.",
            file=sys.stderr,
        )
        return 1

    results = sync_backlog_issues(repo=args.repo, token=token, dry_run=args.dry_run)
    print(json.dumps(results, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
