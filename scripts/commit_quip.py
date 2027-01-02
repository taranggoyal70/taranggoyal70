"""Sign a daemon commit with a quip: `python3 scripts/commit_quip.py fsck`.

Prints `msg=<prefix> <quip><suffix>` for $GITHUB_OUTPUT. The quip comes from
scripts/data/commit_quips.txt, picked by the run id so reruns agree, and never
one that is still in the last RECENT commit subjects, so the log reads like a
machine with a mood instead of a loop. Any failure falls back to the bare
prefix: a missing quip must never block a commit.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

QUIPS_PATH = Path("scripts/data/commit_quips.txt")
RECENT = 40
PREFIXES = {
    "boot": ("boot: re-rendered POST.", ""),
    "fsck": ("fsck: sector scan complete.", " [skip ci]"),
    "passwd": ("passwd: new user registered.", ""),
    "redraw": ("fsck: board redrawn.", " [skip ci]"),
    "offline": ("atlasd: github offline, kept the old tasks.", ""),
}
SECTION = re.compile(r"^\[([a-z]+)\]$")


def load_quips(path: Path = QUIPS_PATH) -> dict[str, list[str]]:
    banks: dict[str, list[str]] = {}
    current = None
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = SECTION.match(line)
        if match:
            current = banks.setdefault(match[1], [])
        elif current is not None:
            current.append(line)
    return banks


def recent_subjects(count: int = RECENT) -> list[str]:
    try:
        out = subprocess.run(["git", "log", f"-{count}", "--format=%s"], capture_output=True,
                             text=True, timeout=30, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    return out.splitlines()


def pick(bank: list[str], seed: str, recent: list[str]) -> str | None:
    """Deterministic for a seed; skips quips the recent log already used."""
    if not bank:
        return None
    start = int(hashlib.sha256(seed.encode()).hexdigest(), 16) % len(bank)
    ordered = bank[start:] + bank[:start]
    fresh = [quip for quip in ordered if not any(quip in subject for subject in recent)]
    return (fresh or ordered)[0]


def message(kind: str, seed: str, recent: list[str], banks: dict[str, list[str]]) -> str:
    prefix, suffix = PREFIXES[kind]
    quip = pick(banks.get(kind, []), seed, recent)
    return f"{prefix} {quip}{suffix}" if quip else f"{prefix}{suffix}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("kind", choices=sorted(PREFIXES))
    parser.add_argument("--seed", default=os.environ.get("GITHUB_RUN_ID", ""))
    args = parser.parse_args()
    try:
        text = message(args.kind, args.seed, recent_subjects(), load_quips())
    except (OSError, ValueError) as error:
        print(f"WARNING: no quip ({error})", file=sys.stderr)
        prefix, suffix = PREFIXES[args.kind]
        text = prefix + suffix
    print(f"msg={text}")


if __name__ == "__main__":
    main()
