"""The tasks daemon: fills the hero's htop pane from real commits.

Each task is a public project Tarang committed to lately. Its CPU% is that
project's share of his public commits in the window (30 days, widened only when
fewer than three projects qualify), and its flags are the most common kinds of
work in those commit subjects. Written to assets/status.json, which
scripts/render_hero.py reads. When GitHub is unreachable the previous tasks stay.

The motd and the "now" line (obsession) are hand-written text in status.json;
this script carries them over untouched, with the motd's original date.

Also owns the BUILD_PLATE block: one plain line inside the footer <pre>.

Contract: never blank anything. status.json is only rewritten after the whole
payload validated; a missing BUILD_PLATE marker is a warning, not a crash.
Run from the repo root:
    GITHUB_TOKEN=... python3 scripts/update_currently_building.py
    GITHUB_TOKEN=... python3 scripts/update_currently_building.py --tasks-only
"""

import argparse
import hashlib
import html
import json
import os
import re
import unicodedata
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from readme_blocks import replace_block
import commit_quip


PLATE_START = "<!-- BUILD_PLATE:START -->"
PLATE_END = "<!-- BUILD_PLATE:END -->"
# Generated text may never smuggle in a README marker, live or retired.
MARKER_RE = re.compile(r"<!--\s*[A-Z_]+:(?:START|END)\s*-->")

STATUS_PATH = "assets/status.json"

# Schema for the htop pane (see render_hero.py). Everything is enforced here.
MIN_PROCESSES, MAX_PROCESSES = 3, 3
COMMAND_MAX = 18
FLAGS_MAX = 22
MAX_FLAGS = 2
MOTD_MAX = 64
OBSESSION_MAX = 48

WINDOWS = (30, 90, 365)  # days
WORK_KIND = re.compile(r"([a-z]+)(?:\([^)]*\))?!?(?::|\s)", re.IGNORECASE)
FLAG_RE = re.compile(r"^--?[a-z0-9][a-z0-9-]*(?:=[a-z0-9._-]+)?$")

FALLBACK_OBSESSION = "agent trust systems"
FALLBACK_MOTD = "all evidence attached. the agent may now proceed."
SEED_PROCESSES = (
    {"command": "locus", "flags": "--slice --evidence", "cpu": 97},
    {"command": "tickmark", "flags": "--close --verify", "cpu": 91},
    {"command": "agent-access", "flags": "--scope --receipt", "cpu": 82},
)


# --- sanitizers ------------------------------------------------------------------


def ensure_no_markers(content: str) -> str:
    if MARKER_RE.search(content) or PLATE_START in content or PLATE_END in content:
        raise ValueError("Generated content unexpectedly contained README markers")
    return content


# Typographic punctuation folds to ASCII before accents are stripped, so
# "it’s" stays "it's" instead of losing the apostrophe.
PUNCTUATION = str.maketrans({"\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
                             "\u2013": "-", "\u2014": "-", "\u2026": "..."})


def sanitize_line(value: str, limit: int = 80) -> str:
    """Strip markdown/HTML-active and control characters from untrusted text, fold it
    to ASCII (no emoji or wide glyphs reach the 0.6em SVG grid), cap length."""
    text = str(value or "").translate(PUNCTUATION)
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    text = "".join(ch if ch.isprintable() else " " for ch in text)
    text = re.sub(r"<[^<>]*>", " ", text)  # whole tags first, so '<b>x</b>' leaves 'x', not 'bx/b'
    text = re.sub(r"[\[\]|<>`\\{}]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit].rstrip()


def clean_command(value: str) -> str:
    """Lowercase daemon-style name, at most COMMAND_MAX chars: 'Voice AI' -> 'voice-ai'."""
    text = sanitize_line(value, 80).lower()
    text = re.sub(r"[\s_/]+", "-", text)
    text = re.sub(r"[^a-z0-9.-]", "", text)
    text = re.sub(r"-{2,}", "-", text).strip("-.")
    if len(text) > COMMAND_MAX:
        cut = text[:COMMAND_MAX + 1].rfind("-")
        text = text[:cut] if cut >= 4 else text[:COMMAND_MAX]
    return text.strip("-.")


def clean_flags(value: str) -> str:
    """At most MAX_FLAGS well-formed flags, FLAGS_MAX chars total; drop the rest."""
    kept: list[str] = []
    for token in sanitize_line(value, 120).lower().split():
        if not FLAG_RE.match(token):
            continue
        if len(" ".join(kept + [token])) > FLAGS_MAX:
            break
        kept.append(token)
        if len(kept) == MAX_FLAGS:
            break
    return " ".join(kept)


def clean_cpu(value: object) -> int:
    try:
        cpu = round(float(value))  # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError):  # junk, NaN, Infinity (json.loads accepts both)
        cpu = 50
    return min(max(int(cpu), 1), 99)


def fit_motd(value: str) -> str:
    """One deadpan line, at most MOTD_MAX chars. Keeps the first sentence if the
    whole thing is too long; otherwise trails off at a word boundary."""
    text = sanitize_line(value, 240)
    if len(text) > 1 and text[0].isupper() and text[1].islower():
        text = text[0].lower() + text[1:]  # a log line, not a sentence ("AI" stays "AI")
    if len(text) <= MOTD_MAX:
        return text
    first = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    if 12 <= len(first) <= MOTD_MAX:
        return first
    cut = text[:MOTD_MAX - 3].rsplit(" ", 1)[0].rstrip(",;:- ")
    return f"{cut}..."


def clean_obsession(value: str) -> str:
    """At most 4 whole words and OBSESSION_MAX chars (never cut mid-word)."""
    kept: list[str] = []
    for word in sanitize_line(value, 240).split()[:4]:
        if len(" ".join(kept + [word])) > OBSESSION_MAX:
            break
        kept.append(word)
    return " ".join(kept) or sanitize_line(value, OBSESSION_MAX)


def clean_processes(processes: list[dict]) -> list[dict]:
    """Normalize, dedupe, keep the MAX_PROCESSES hungriest. Order: cpu desc."""
    cleaned: list[dict] = []
    seen: set[str] = set()
    for proc in processes:
        if not isinstance(proc, dict):
            continue
        command = clean_command(str(proc.get("command", "")))
        if not command or command in seen:
            continue
        seen.add(command)
        cleaned.append({
            "command": command,
            "flags": clean_flags(str(proc.get("flags", ""))),
            "cpu": clean_cpu(proc.get("cpu", 50)),
        })
    cleaned.sort(key=lambda p: -p["cpu"])
    return cleaned[:MAX_PROCESSES]


def stable_pid(command: str) -> int:
    """Same command, same PID, every run. render_hero.py uses the same formula."""
    digest = hashlib.sha256(command.encode("utf-8")).hexdigest()
    return int(digest, 16) % 9000 + 1000


# --- payloads ------------------------------------------------------------------


def work_flags(subjects: list[str]) -> str:
    """The two most common kinds of work: 'feat(ui): x' -> --feat, 'Add x' -> --add."""
    kinds = Counter(m[1].lower() for m in map(WORK_KIND.match, subjects) if m)
    return clean_flags(" ".join(f"--{kind}" for kind, _ in kinds.most_common(MAX_FLAGS)))


def tasks_from_commits(commits: list[dict], now: datetime) -> list[dict]:
    """The busiest projects; cpu = share of all commits in the window. Empty when
    even a year holds fewer than MIN_PROCESSES projects."""
    for days in WINDOWS:
        since = now - timedelta(days=days)
        subjects: dict[str, list[str]] = {}
        for commit in commits:
            if datetime.fromisoformat(commit["when"]) >= since:
                subjects.setdefault(commit["repo"], []).append(commit["subject"])
        if len(subjects) < MIN_PROCESSES:
            continue
        total = sum(map(len, subjects.values()))
        busiest = sorted(subjects, key=lambda repo: -len(subjects[repo]))
        return clean_processes([{"command": repo.rpartition("/")[2], "flags": work_flags(subjects[repo]),
                                 "cpu": 100 * len(subjects[repo]) / total} for repo in busiest])
    return []


def finalize_payload(payload: dict) -> dict:
    """The only gate to disk: everything that reaches status.json passes here."""
    processes = clean_processes(payload.get("processes", []))
    if len(processes) < MIN_PROCESSES:
        raise ValueError(f"only {len(processes)} renderable processes")
    motd = fit_motd(str(payload.get("motd", ""))) or FALLBACK_MOTD
    obsession = clean_obsession(str(payload.get("obsession", ""))) or FALLBACK_OBSESSION
    ensure_no_markers(json.dumps(processes) + motd + obsession)
    return {"processes": processes, "motd": motd, "obsession": obsession}


# --- outputs -------------------------------------------------------------------


def run_number() -> str:
    run = os.environ.get("GITHUB_RUN_NUMBER", "")
    return run if re.fullmatch(r"\d{1,9}", run or "") else "0"


def render_build_plate() -> str:
    """One plain line for inside the footer <pre> (so: html-escaped, no markdown)."""
    sha = os.environ.get("GITHUB_SHA", "")
    sha = sha[:7] if re.fullmatch(r"[0-9a-f]{7,40}", sha) else "local"
    line = f"build {run_number()} · {sha} · human: contributor"
    return ensure_no_markers(html.escape(line, quote=False))


def safe_replace_block(readme_path: str, start: str, end: str, content: str, label: str) -> None:
    try:
        changed = replace_block(readme_path, start, end, content)
    except (ValueError, OSError) as error:
        print(f"WARNING: skipped {label} block: {error}")
        return
    print(f"Updated {label} block" if changed else f"{label} block already current")


def load_previous_status(path: str) -> dict | None:
    """The last good status.json, re-gated, with its original timestamps; None if
    there is nothing usable."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        payload = finalize_payload(data)
    except (OSError, ValueError, TypeError, AttributeError):
        return None
    if "updated" in data:
        payload["updated"] = data["updated"]
    return payload


def write_status_json(payload: dict, now: datetime | None, path: str = STATUS_PATH) -> None:
    """now=None writes no fresh timestamp: a reused bio keeps its own dates, and a
    canned fallback gets none, so the hero's journal never dates it as news."""
    status = {
        "obsession": payload["obsession"],
        "motd": payload["motd"],
        "processes": payload["processes"],
    }
    if now is not None:
        status["updated"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    elif "updated" in payload:
        status["updated"] = payload["updated"]
    target = Path(path)
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(status, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    except OSError as error:
        print(f"WARNING: could not write {path}: {error}")
        return
    print(f"Wrote {path}:")
    print(json.dumps(status, indent=2, ensure_ascii=False))


SUMMARY_MAX = 38  # receipts wrap at the phone width; this keeps one to two lines


def describe_rewrite(old: dict | None, new: dict) -> str:
    """What this build actually changed in the bio, in a few words, so the
    CRONTAB receipts read as a changelog instead of the same line every time."""
    if not old:
        return "booted a fresh bio"
    parts: list[str] = []
    if old.get("obsession") != new["obsession"]:
        parts.append(f"pivoted to {new['obsession']}")
    old_cmds = [proc.get("command") for proc in old.get("processes", []) if isinstance(proc, dict)]
    new_cmds = [proc["command"] for proc in new["processes"]]
    spawned = [cmd for cmd in new_cmds if cmd not in old_cmds]
    killed = [cmd for cmd in old_cmds if cmd and cmd not in new_cmds]
    if spawned:
        parts.append(f"spawned {spawned[0]}")
    if killed:
        parts.append(f"killed {killed[0]}")
    retuned = [proc["command"] for proc in new["processes"]
               if proc["command"] in old_cmds and proc not in old.get("processes", [])]
    if not spawned and not killed and retuned:
        parts.append(f"retuned {retuned[0]}")
    if old.get("motd") != new["motd"] and not parts:
        parts.append("rewrote the motd")
    summary = ""
    for part in parts:
        candidate = f"{summary}, {part}" if summary else part
        if len(candidate) > SUMMARY_MAX:
            break
        summary = candidate
    return summary or "reread own bio, changed nothing"


def read_status(path: str) -> dict | None:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def build_message(previous: dict | None, payload: dict) -> tuple[str, str]:
    """(subject, body) for a real rewrite. The subject is the freshly written
    motd, so the log reads like the machine's diary ("the branches are growing.
    someone is watering them."); the body says what actually changed. If the
    motd did not change, the diff summary takes the subject instead."""
    summary = describe_rewrite(previous, payload)
    if previous and previous.get("motd") == payload["motd"]:
        return f"atlasd-build {run_number()}: {summary}", ""
    return f"atlasd-build {run_number()}: {payload['motd']}", f"changes: {summary}"


def write_github_output(message: str, body: str = "") -> None:
    """The commit message. Only a real rewrite starts with 'atlasd-build N:' (the
    CRONTAB receipts and the hero's journal grep for it)."""
    output_path = os.environ.get("GITHUB_OUTPUT")
    if not output_path:
        return
    message = sanitize_line(message, 120)
    body = sanitize_line(body, 200)
    text = f"{message}\n\n{body}" if body else message
    try:
        with open(output_path, "a", encoding="utf-8") as handle:
            handle.write(f"msg<<ATLASD_MSG_EOF\n{text}\nATLASD_MSG_EOF\n")
    except OSError as error:
        print(f"WARNING: could not write GITHUB_OUTPUT: {error}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--readme", default="README.md")
    parser.add_argument("--status", default=STATUS_PATH, help="where to write status.json (testing)")
    parser.add_argument("--tasks-only", action="store_true", help="refresh the tasks; leave the README and build plate")
    args = parser.parse_args()
    from fetch_commits import fetch  # here, not at the top: it imports render_hero, which imports this file

    previous = read_status(args.status)
    payload = load_previous_status(args.status) or {
        "processes": list(SEED_PROCESSES), "motd": FALLBACK_MOTD, "obsession": FALLBACK_OBSESSION}
    refreshed = False
    try:
        tasks = tasks_from_commits(fetch(os.environ["GITHUB_TOKEN"]), datetime.now(timezone.utc))
        if tasks:
            payload = {**finalize_payload({**payload, "processes": tasks}),
                       **({"updated": payload["updated"]} if "updated" in payload else {})}
            refreshed = True
        else:
            print("WARNING: too few active projects; keeping the previous tasks")
    except Exception as error:  # a bad API day must never blank the pane
        print(f"WARNING: commits unavailable ({type(error).__name__}: {error}); keeping the previous tasks")

    write_status_json(payload, None, args.status)
    if args.tasks_only:
        return
    plate = render_build_plate()
    print(f"--- BUILD_PLATE ---\n  {plate}")
    safe_replace_block(args.readme, PLATE_START, PLATE_END, plate, "BUILD_PLATE")
    if refreshed:
        write_github_output(*build_message(previous, payload))
    else:  # signed like every other daemon commit, never an atlasd-build receipt
        try:
            quip = commit_quip.message("offline", run_number(), commit_quip.recent_subjects(),
                                       commit_quip.load_quips())
        except (OSError, ValueError):
            quip = "atlasd: github offline, kept the old tasks."
        write_github_output(f"{quip} (build {run_number()})")


if __name__ == "__main__":
    main()
