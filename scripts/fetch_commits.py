"""Fetch Tarang's newest public commits for the hero's `log stream` pane.

Writes assets/commits.json, which scripts/render_hero.py reads. The file changes
only when there is a new commit, so the workflow can poll often and redraw (and
commit) only when something happened.

Public repositories only: the query says is:public and every result is checked
again, because commit subjects from private work must never reach the profile.
This repo's own commits are left out (the bot would be logging itself), and so
are merge commits (the work they merge is already listed).

Any failure keeps the old file.

Run from the repo root: GITHUB_TOKEN=... python3 scripts/fetch_commits.py [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.parse
from pathlib import Path

from render_hero import COMMITS_PATH, REPO, USERNAME, parse_utc, request_json

KEEP = 4
PAGES = 3
SKIP_REPOS = {REPO.lower()}


def select(items: list[dict], keep: int = KEEP) -> list[dict]:
    """Newest first: public, not this repo, not a merge, one entry per subject."""
    found, seen = [], set()
    for item in items:
        repo = item.get("repository") or {}
        commit = item.get("commit") or {}
        full_name = str(repo.get("full_name", ""))
        if repo.get("private") is not False or full_name.lower() in SKIP_REPOS:
            continue
        if len(item.get("parents") or []) > 1:
            continue
        when = parse_utc((commit.get("committer") or {}).get("date"))
        lines = str(commit.get("message", "")).strip().splitlines()
        if not when or not lines or (full_name, lines[0]) in seen:
            continue
        seen.add((full_name, lines[0]))
        found.append({"repo": full_name, "sha": str(item.get("sha", ""))[:7],
                      "when": when.isoformat(), "subject": lines[0][:200]})
    found.sort(key=lambda c: c["when"], reverse=True)
    return found[:keep]


def fetch(token: str) -> list[dict]:
    """Every listable commit among the newest PAGES * 100, newest first."""
    items: list[dict] = []
    for page in range(1, PAGES + 1):
        query = urllib.parse.urlencode({"q": f"author:{USERNAME} is:public -repo:{REPO}", "sort": "committer-date",
                                        "order": "desc", "per_page": 100, "page": page})
        batch = request_json(f"https://api.github.com/search/commits?{query}", token)["items"]  # type: ignore[index]
        items += batch
        if len(batch) < 100:
            break
    return select(items, keep=len(items))


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch the newest public commits.")
    parser.add_argument("--dry-run", action="store_true", help="print the commits, write nothing")
    args = parser.parse_args()

    try:
        commits = fetch(os.environ["GITHUB_TOKEN"])[:KEEP]
    except Exception as error:
        print(f"WARNING: commits unavailable ({type(error).__name__}: {error}); keeping the old file")
        return
    if not commits:
        print("WARNING: no public commits found; keeping the old file")
        return
    content = json.dumps(commits, indent=2) + "\n"
    print(content, end="")
    path = Path(COMMITS_PATH)
    if args.dry_run or (path.is_file() and path.read_text(encoding="utf-8") == content):
        return
    path.write_text(content, encoding="utf-8")


if __name__ == "__main__":
    main()
