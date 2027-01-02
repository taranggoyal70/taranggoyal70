"""Regression contracts for the generated GitHub profile.

The profile is mostly generated SVG and HTML, so these tests protect the facts
and geometry that are easy to break while changing the visual system.
"""

from __future__ import annotations

import json
import re
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import phosphor as ph  # noqa: E402
import render_hacklog as hacklog  # noqa: E402
import render_hero as hero  # noqa: E402
import fetch_commits  # noqa: E402
import render_crontab as crontab  # noqa: E402
import render_passwd as passwd  # noqa: E402
import render_chrome as chrome  # noqa: E402
import update_currently_building as builder  # noqa: E402
import atlasd_ops  # noqa: E402
import commit_quip  # noqa: E402
import render_lander as lander  # noqa: E402

PHONE_COLUMNS = ph.PHONE_COLS  # what a 390px phone shows in a README <pre> without scrolling


def visible(markup: str) -> list[str]:
    import html
    return [html.unescape(re.sub(r"<[^>]+>", "", line)) for line in markup.split("\n")]


class HeroContracts(unittest.TestCase):
    def test_win_meter_is_full_width_and_percentage_based(self) -> None:
        svg = hero.hackathon_meter(
            x=16,
            y=207,
            cell=5,
            gap=2,
            height=11,
            segments=58,
            motion=hero.Motion(False),
            attach=0,
        )
        all_cells = svg.count("h5v11h-5z")
        unlit = re.search(r'<path class="tr" d="([^"]*)"', svg)
        self.assertIsNotNone(unlit)
        unlit_cells = unlit.group(1).count("h5v11h-5z")  # type: ignore[union-attr]

        self.assertEqual(all_cells, 58)
        self.assertEqual(all_cells - unlit_cells, round(58 * ph.WON / ph.ENTERED))
        self.assertEqual((ph.WON, ph.ENTERED), (11, 17))
        self.assertEqual(round(100 * ph.WON / ph.ENTERED), 65)

    def test_desktop_name_and_cursor_stay_inside_left_pane(self) -> None:
        x0 = 16
        pixel_pitch = 6
        second_word_x = x0 + (6 * 6 - 1 + 3) * pixel_pitch
        cursor_x = second_word_x + 5 * 6 * pixel_pitch
        cursor_right = cursor_x + 5 * pixel_pitch

        self.assertLessEqual(cursor_right, hero.XS)
        self.assertGreaterEqual(hero.XS - cursor_right, 10)


class WinLedgerContracts(unittest.TestCase):
    def test_ten_public_wins_render_while_lifetime_count_stays_eleven(self) -> None:
        lines = (ROOT / "var/log/hackathons.log").read_text(encoding="utf-8").splitlines()
        ledger = hacklog.parse_log(lines)
        ships = hacklog.featured(ledger, count=10)
        records = json.loads((ROOT / "var/lib/ships.json").read_text(encoding="utf-8"))
        hacklog.attach_records(ships, records)

        self.assertIn("Claim OS", [ship.name for ship in ledger])
        self.assertEqual(len(ships), 10)
        self.assertEqual(
            [ship.name for ship in ships],
            [
                "BrightBlind",
                "Locus",
                "Studentlytics",
                "Crowd Symphony",
                "AI Firewall",
                "SecondVoice",
                "Morphic",
                "Gatekit",
                "Tickmark",
                "Nazava Analytics",
            ],
        )
        self.assertTrue(all(ship.tag == "WIN" for ship in ships))
        self.assertTrue(all(ship.repo for ship in ships))

        tickmark = next(ship for ship in ships if ship.name == "Tickmark")
        self.assertEqual(hacklog.award_label(tickmark, 24), "track 2")
        self.assertIn("Autonomous Office of the CFO", hacklog.alt_text(tickmark))
        self.assertTrue(all("..." not in hacklog.award_label(ship, 24) for ship in ships))

        rendered = hacklog.render(ships)
        self.assertEqual(len(rendered), 30)
        self.assertFalse(any(re.search(r"\b\d+ (?:stars?|forks?)\b", svg) for svg in rendered.values()))


class LogStreamContracts(unittest.TestCase):
    @staticmethod
    def item(repo: str, subject: str, day: int, private: object = False, parents: int = 1) -> dict:
        return {"sha": "a" * 40, "parents": [{}] * parents,
                "repository": {"full_name": repo, "private": private},
                "commit": {"message": subject + "\n\nbody",
                           "committer": {"date": f"2026-12-{day:02d}T10:00:00+05:30"}}}

    def test_only_public_work_is_listed_newest_first(self) -> None:
        unknown = self.item("me/unknown", "no visibility flag", 9)
        del unknown["repository"]["private"]
        got = fetch_commits.select([
            self.item("me/open", "old", 1),
            self.item("me/secret", "private work", 8, private=True),
            unknown,
            self.item(hero.REPO, "the bot itself", 7),
            self.item("me/open", "Merge pull request #1", 6, parents=2),
            self.item("me/open", "new", 5),
        ])
        self.assertEqual([c["subject"] for c in got], ["new", "old"])

    def test_commit_lines_are_clean_and_short(self) -> None:
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "commits.json"
            path.write_text(json.dumps([{"repo": "me/open", "when": "2026-12-05T00:00:00Z",
                                         "subject": "fix \u2014 \u202e<b>" + " word" * 40}]), encoding="utf-8")
            (entry,) = hero.commit_entries(path)
            self.assertEqual(hero.commit_entries(Path(tmp) / "missing.json"), [])
        self.assertEqual(entry.unit, "open")
        self.assertTrue(entry.msg.isascii() and entry.msg.endswith("..."), entry.msg)
        self.assertLessEqual(len(entry.msg), hero.MAX_SUBJECT)


class TaskContracts(unittest.TestCase):
    NOW = datetime(2026, 12, 31, tzinfo=timezone.utc)

    def commits(self, repo: str, subjects: list[str], days_ago: int = 1) -> list[dict]:
        when = (self.NOW - timedelta(days=days_ago)).isoformat()
        return [{"repo": f"me/{repo}", "when": when, "subject": subject} for subject in subjects]

    def test_cpu_is_each_projects_share_of_commits(self) -> None:
        commits = (self.commits("small", ["fix: a"]) + self.commits("Big", ["feat(ui): a", "feat: b", "Add c"])
                   + self.commits("mid", ["Show a", "docs: b"]) + self.commits("fourth", ["x"])
                   + self.commits("stale", ["feat: old"] * 9, days_ago=60))
        tasks = builder.tasks_from_commits(commits, self.NOW)
        self.assertEqual([(t["command"], t["cpu"]) for t in tasks], [("big", 43), ("mid", 29), ("small", 14)])
        self.assertEqual(tasks[0]["flags"], "--feat --add")

    def test_a_quiet_month_widens_the_window(self) -> None:
        commits = self.commits("a", ["fix: x"]) + self.commits("b", ["x"], 60) + self.commits("c", ["x"], 61)
        self.assertEqual(len(builder.tasks_from_commits(commits, self.NOW)), 3)
        self.assertEqual(builder.tasks_from_commits(commits[:2], self.NOW), [])


class ReadmeContracts(unittest.TestCase):
    def test_every_local_image_reference_exists(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"{ph.WON} wins from {ph.ENTERED}", readme)
        refs = re.findall(r'(?:src|srcset)="([^"?#]+)', readme)
        local = [ref for ref in refs if not ref.startswith(("http://", "https://"))]

        self.assertGreater(len(local), 0)
        missing = sorted({ref for ref in local if not (ROOT / ref).is_file()})
        self.assertEqual(missing, [])


class PhoneWidthContracts(unittest.TestCase):
    def test_terminal_blocks_fit_a_phone(self) -> None:
        receipts = [("a" * 40, "1234567", "build 99: " + "x" * 30 + " evidence trailing words")]
        blocks = [
            crontab.render(crontab.parse_workflows(ROOT / ".github/workflows"), receipts),
            passwd.render([(0, {"user": {"login": "a" * 39}, "starred_at": "2026-12-12T00:00:00Z"})], 1),
            passwd.render([], 0),
        ]
        for block in blocks:
            for line in visible(block):
                self.assertLessEqual(len(line), PHONE_COLUMNS, line)

    def test_dscl_rows_share_one_shell_column(self) -> None:
        rows = visible(passwd.render([], 0))[:4]
        self.assertEqual(len({row.index("/") for row in rows}), 1, rows)

    def test_star_link_is_its_own_closing_line(self) -> None:
        closing = visible(passwd.render([], 0))[-1]
        self.assertTrue(closing.endswith("# star this repo"), closing)

    def test_boot_oneliners_wrap_to_a_phone(self) -> None:
        for line in (SCRIPTS / "data/oneliners.txt").read_text(encoding="utf-8").splitlines():
            rows = ph.hang_wrap(line.strip())
            self.assertEqual(" ".join(" ".join(rows).split()), " ".join(line.split()))
            for row in rows:
                self.assertLessEqual(len(row), PHONE_COLUMNS, row)

    def test_readme_terminal_blocks_fit_a_phone(self) -> None:
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        blocks = re.findall(r"<pre>(.*?)</pre>", readme, re.S)
        blocks += re.findall(r"^```text\n(.*?)^```$", readme, re.S | re.M)
        blocks += re.findall(r"<summary><code>(.*?)</code></summary>", readme)
        self.assertGreaterEqual(len(blocks), 6)
        self.assertNotIn("```stl", readme, "the inline STL viewer is white in dark mode; use the lander SVG")
        for block in blocks:
            for line in visible(re.sub(r"<!--.*?-->", "", block)):
                self.assertLessEqual(len(line), PHONE_COLUMNS, line)


class TruthContracts(unittest.TestCase):
    def test_ships_pane_title_matches_the_cards_shown(self) -> None:
        self.assertTrue(chrome.PANE_TITLES[1].endswith(f"head -{hacklog.SHOW}"))

    def test_build_receipts_describe_the_diff(self) -> None:
        old = {"obsession": "a", "motd": "m", "processes": [
            {"command": "locus", "flags": "--slice", "cpu": 90},
            {"command": "tickmark", "flags": "--close", "cpu": 80}]}
        new = {"obsession": "a", "motd": "m", "processes": [
            {"command": "locus", "flags": "--slice", "cpu": 90},
            {"command": "pullreq", "flags": "--review", "cpu": 70}]}
        self.assertEqual(builder.describe_rewrite(old, new), "spawned pullreq, killed tickmark")
        self.assertEqual(builder.describe_rewrite(new, new), "reread own bio, changed nothing")
        self.assertEqual(builder.describe_rewrite(old, {**old, "motd": "n"}), "rewrote the motd")
        self.assertEqual(builder.describe_rewrite(None, new), "booted a fresh bio")


class VoiceContracts(unittest.TestCase):
    def test_every_daemon_kind_has_quips(self) -> None:
        banks = commit_quip.load_quips(ROOT / "scripts/data/commit_quips.txt")
        for kind in commit_quip.PREFIXES:
            self.assertGreaterEqual(len(banks.get(kind, [])), 3, kind)

    def test_quips_do_not_repeat_while_recent(self) -> None:
        bank = ["a.", "b.", "c."]
        used = commit_quip.pick(bank, "seed", [])
        again = commit_quip.pick(bank, "seed", [f"boot: re-rendered POST. {used}"])
        self.assertNotEqual(used, again)
        self.assertTrue(commit_quip.message("fsck", "x", [], {"fsck": ["ok."]}).endswith("ok. [skip ci]"))

    def test_build_commit_is_the_motd(self) -> None:
        old = {"obsession": "a", "motd": "old words.", "processes": [{"command": "locus", "flags": "", "cpu": 9}]}
        new = dict(old, motd="the coffee is cold. the build is hot.")
        subject, body = builder.build_message(old, new)
        self.assertTrue(subject.endswith(": the coffee is cold. the build is hot."), subject)
        self.assertEqual(body, "changes: rewrote the motd")

    def test_untouched_board_invites_instead_of_counting_zeros(self) -> None:
        view = {"operators": 0, "scans": 0, "panics": 0, "cleans": 0}
        self.assertNotIn("0 ", atlasd_ops.totals_text(view))
        self.assertNotIn("vacant", "".join(t for _, parts in atlasd_ops.hall_rows(
            {"fame": [], "shame": []}, 40, 2) for t, _ in parts))


class LanderContracts(unittest.TestCase):
    def test_lander_spins_from_the_stl(self) -> None:
        svg = lander.lander_svg("dark")
        self.assertEqual(svg.count('class="lf lf'), lander.FRAMES)
        self.assertIn("prefers-reduced-motion", svg)
        self.assertGreater(len(lander.feature_edges(lander.load_mesh(ROOT / "assets/lander.stl"))), 20)


if __name__ == "__main__":
    unittest.main()
