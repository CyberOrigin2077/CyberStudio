"""The public board: the trials of the judge, what the judge does with an issue, the ranking, and how an entry gets there.
No test here posts anything or reads the network: the board is a file, and the GitHub command line is a stand-in."""

import contextlib
import copy
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

import _env
from cyberstudio import cli, mcp_server
from cyberstudio.play import board, public, run
from cyberstudio.play.level import PlayError, load_level, physics_ready

PHYSICS = physics_ready()[0]
NEEDS = "the physics level needs numpy and mujoco"
SECRET = "a secret of the tests"
_TRIALS = public.trials


def a_few_trials(level, secret):
    """Every twentieth trial of the judge: nine on the public frictions and three held back."""
    return _TRIALS(level, secret)[::20]


def row(level, entry_id, rate, entered, on="aaaaaaaa", sha=None, **more):
    return {"schema": public.ROW_SCHEMA, "level": level.id, "level_sha256": sha or level.fingerprint(), "entry_id": entry_id, "account": "someone", "issue": 1,
            "success_rate_pct": rate, "noise_pp": 5.0, "trials_id": on, "entered_utc": entered, "judged_utc": entered, "policy": {"kind": "schedule"}, **more}


class BoardFileTests(unittest.TestCase):
    """What holds on any Python: the trials, the text of an entry and the ranking need the standard library only."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.starter = cls.level.doc["starter"]["policy"]
        cls.tmp = Path(tempfile.mkdtemp(prefix="cyberstudio-public-"))

    def board_at(self, name="board.json", rows=()):
        """A published board in a file, and the environment that points at it."""
        data = self.tmp / name.replace(".json", "")
        for r in rows:
            public._save(data, r)
        public.write_ranking(self.level, data)
        return mock.patch.dict(os.environ, {"CYBERSTUDIO_BOARD_URL": str(data / "pinch" / "board.json")})

    def test_the_trials_come_from_the_secret_and_from_the_level(self):
        spec, ladder = self.level.doc["score"]["public"], self.level.doc["score"]["pad_friction"]
        plan = public.trials(self.level, SECRET)
        self.assertEqual(plan, public.trials(self.level, SECRET))
        self.assertNotEqual(plan, public.trials(self.level, SECRET + "."))
        shown = [t for t in plan if t["row"] is not None]
        held = [t for t in plan if t["row"] is None]
        self.assertEqual((len(shown), len(held), len(plan)), (len(ladder) * spec["starts"], spec["held_back"]["trials"], 240))
        self.assertIn(str(len(plan)), spec["what"])
        starts = [t["dxy"] for t in shown[:spec["starts"]]]
        for i, friction in enumerate(ladder):      # every public friction is played on the same starts, and the piece weighs what the level says
            rung = [t for t in shown if t["row"] == i]
            self.assertEqual(([t["dxy"] for t in rung], {t["pad_friction"] for t in rung}, {t["mass_kg"] for t in rung}), (starts, {friction}, {None}))
        box = spec["start_box_mm"] / 1000.0
        self.assertTrue(all(abs(v) <= box for t in plan for v in t["dxy"]))
        low, high = spec["held_back"]["pad_friction"]
        light, heavy = spec["held_back"]["mass_kg"]
        self.assertTrue(all(low <= t["pad_friction"] <= high and light <= t["mass_kg"] <= heavy for t in held))
        self.assertFalse({tuple(s) for s in starts} & {tuple(v / 1000.0 for v in s) for s in self.level.doc["score"]["starts_mm"]})
        name = public.trials_id(self.level, SECRET)
        self.assertRegex(name, r"^[0-9a-f]{8}$")
        self.assertNotEqual(name, public.trials_id(self.level, SECRET + "."))
        self.assertNotIn(SECRET, json.dumps(plan) + name)

    def test_an_entry_is_read_from_the_text_of_an_issue(self):
        doc = {"schema": board.ENTRY_SCHEMA, "level": "pinch", "policy": self.starter}
        self.assertEqual(public.read_entry("Hello.\n\n```json\n" + json.dumps(doc) + "\n```\nBye."), doc)
        self.assertEqual(public.read_entry("```\n[1, 2]\n```\n```\n" + json.dumps(doc, indent=1) + "\n```"), doc)
        self.assertEqual(public.read_entry(json.dumps(doc)), doc)
        for text in ("", "no entry here", "```json\n{not json}\n```", "[1, 2, 3]", "x" * (public.MAX_BODY + 1)):
            with self.assertRaises(PlayError, msg=text[:30]):
                public.read_entry(text)

    def test_the_text_of_an_entry_is_one_the_judge_reads(self):
        with mock.patch.dict(os.environ, {"CYBERSTUDIO_BOARD_REPO": "someone/board"}):
            out = public.entry_text(self.level, {**self.starter, "note": "mine"}, author="alice", agent={"via": "test", "model": "model-x"})
        doc = public.read_entry(out["body"])
        policy, entry_id = board._policy(self.level, doc)
        self.assertEqual((entry_id, out["title"], out["repository"]), (out["entry_id"], f"[entry] pinch {entry_id}", "someone/board"))
        self.assertEqual((doc["author"]["name"], doc["agent"]["model"], doc["agent"]["declared"]), ("alice", "model-x", True))
        self.assertNotIn("score", doc)                         # nothing an entry says about its own score is sent
        link = urllib.parse.urlparse(out["link"])
        query = urllib.parse.parse_qs(link.query)
        self.assertEqual((link.netloc, link.path, query["title"], query["body"]), ("github.com", "/someone/board/issues/new", [out["title"]], [out["body"]]))
        self.assertEqual(public.entry_text(self.level, self.starter)["entry_id"], entry_id)       # the note and the author do not make a new entry
        self.assertEqual(public.where("pinch")["repository"], public.DEFAULT_REPO)
        # a long policy has no link, and one that no issue can hold is refused before anything is written
        joints = len(self.level.doc["control"]["joints"])
        long = {"kind": "schedule", "knots": [{"step": s, "action": [0.25] * joints} for s in range(0, 320, 5)]}
        self.assertEqual(public.entry_text(self.level, long)["link"], "")
        huge = {"kind": "sum", "parts": [{"kind": "schedule", "knots": [{"step": s, "action": [0.1234567 + s * 1e-7 + p * 1e-5] * joints} for s in range(0, 320, 5)]} for p in range(4)]}
        with self.assertRaisesRegex(PlayError, "GitHub issue"):
            public.entry_text(self.level, huge)

    def test_the_ranking_lists_the_rows_on_the_trials_in_use_best_first(self):
        level = self.level
        rows = [row(level, "b", 40.0, "2026-01-02T00:00:00Z"), row(level, "a", 40.0, "2026-01-01T00:00:00Z"), row(level, "c", 70.0, "2026-01-03T00:00:00Z"),
                row(level, "d", 39.0, "2026-01-04T00:00:00Z", noise_pp=35.0), row(level, "old-trials", 99.0, "2025-12-01T00:00:00Z", on="bbbbbbbb"),
                row(level, "old-level", 99.0, "2026-02-01T00:00:00Z", sha="0" * 64)]
        out = public.ranking(level, rows)
        self.assertEqual([(r["rank"], r["entry_id"], r["tied_with_leader"]) for r in out["rows"]], [(1, "c", True), (2, "a", False), (3, "b", False), (4, "d", True)])
        self.assertEqual((out["entries"], out["earlier_entries"], out["trials_id"], out["schema"]), (4, 2, "aaaaaaaa", public.BOARD_SCHEMA))
        self.assertEqual((out["trials"], out["daily_limit"], out["level_sha256"]), (240, public.DAILY, level.fingerprint()))
        self.assertNotIn("policy", json.dumps(out["rows"]))                        # the policies stay in the row files
        self.assertIn("Simulation only", out["limits"][0]["text"])
        empty = public.ranking(level, [])
        self.assertEqual((empty["rows"], empty["trials_id"]), ([], ""))

    def test_the_board_is_read_where_it_is_published_and_is_not_open_before(self):
        with mock.patch.dict(os.environ, {"CYBERSTUDIO_BOARD_URL": str(self.tmp / "nothing" / "board.json")}):
            with self.assertRaisesRegex(public.NotOpen, "not open yet"):
                public.fetch("pinch")
            kept = sorted((public.HOME / "play" / "pinch").glob("outbox/*"))
            with self.assertRaisesRegex(public.NotOpen, "Nothing was posted"):
                public.enter(self.level, {**self.starter, "knots": self.starter["knots"][:1]})
            self.assertEqual(sorted((public.HOME / "play" / "pinch").glob("outbox/*")), kept)        # and nothing was written
            ran = _env.cli("play", "board", "--public", CYBERSTUDIO_BOARD_URL=os.environ["CYBERSTUDIO_BOARD_URL"])
            self.assertEqual(ran.returncode, 1)
            self.assertIn("not open yet", ran.stderr)
        wrong = self.tmp / "wrong.json"
        wrong.write_text(json.dumps({"schema": "something/else"}), encoding="utf-8")
        with mock.patch.dict(os.environ, {"CYBERSTUDIO_BOARD_URL": str(wrong)}):
            with self.assertRaisesRegex(PlayError, "is not a"):
                public.fetch("pinch")
            wrong.write_text(json.dumps({"schema": public.BOARD_SCHEMA, "rows": [{"rank": 1}]}), encoding="utf-8")
            with self.assertRaisesRegex(PlayError, "cannot read"):
                public.fetch("pinch")
        with self.board_at("read", [row(self.level, "abc", 50.0, "2026-01-01T00:00:00Z", successes=120, trials=240, by_friction=[24, 24, 24, 24, 24, 0, 0],
                                        held_back={"successes": 0, "trials": 72}, author="Someone \x1b[31mred", agent={"model": "model-x"})]):
            got = public.fetch("pinch")
            self.assertEqual((got["rows"][0]["entry_id"], got["source"]), ("abc", os.environ["CYBERSTUDIO_BOARD_URL"]))
            ran = _env.cli("play", "board", "--public", CYBERSTUDIO_BOARD_URL=os.environ["CYBERSTUDIO_BOARD_URL"])
            self.assertEqual(ran.returncode, 0, ran.stderr)
            for text in ("public board", "50.0%", "120/240", "0/72", "someone (Someone", "model-x", "cyberstudio play submit policy.json --public", "Simulation only"):
                self.assertIn(text, ran.stdout)
            self.assertNotIn("\x1b", ran.stdout)                                # what an entry declares cannot colour a terminal
            # an agent reads the same board, and needs neither numpy nor mujoco for it
            with mock.patch("cyberstudio.play.level.physics_ready", return_value=(False, "missing")):
                seen = mcp_server.execute_tool("get_physics_board", {"public": True})
            self.assertEqual((seen["rows"][0]["entry_id"], seen["same_level_here"]), ("abc", True))
            self.assertIn("Simulation only", seen["note"])

    def test_an_entry_is_posted_only_by_the_command_line_of_github_and_only_when_asked(self):
        gh = self.tmp / "gh"
        log = self.tmp / "gh.log"
        gh.write_text(f"#!/bin/sh\necho \"$@\" >> '{log}'\necho 'https://github.com/someone/board/issues/7'\n", encoding="utf-8")
        gh.chmod(gh.stat().st_mode | stat.S_IEXEC)
        with self.board_at("enter"), mock.patch.dict(os.environ, {"CYBERSTUDIO_BOARD_REPO": "someone/board"}):
            with mock.patch("shutil.which", return_value=str(gh)):
                kept = public.enter(self.level, self.starter, author="alice", post=False)
                self.assertEqual((kept["posted"], kept["issue"], log.exists(), kept["note"]), (False, "", False, ""))
                self.assertIn("press the green button", kept["say"])
                self.assertEqual(Path(kept["file"]).read_text(encoding="utf-8"), kept["body"])
                sent = public.enter(self.level, self.starter, author="alice")
            self.assertEqual((sent["posted"], sent["issue"]), (True, "https://github.com/someone/board/issues/7"))
            self.assertEqual(log.read_text(encoding="utf-8").split()[:6], ["issue", "create", "--repo", "someone/board", "--title", "[entry]"])
            with mock.patch("shutil.which", return_value=None):
                none = public.enter(self.level, self.starter)
            self.assertEqual((none["posted"], bool(none["link"])), (False, True))
        with self.board_at("listed", [row(self.level, public.entry_text(self.level, self.starter)["entry_id"], 50.0, "2026-01-01T00:00:00Z", successes=120, trials=240,
                                          by_friction=[24, 24, 24, 24, 24, 0, 0], held_back={"successes": 0, "trials": 72})]):
            with mock.patch("shutil.which", return_value=str(gh)), self.assertRaisesRegex(PlayError, "already on the public board"):
                public.enter(self.level, self.starter)
        with self.board_at("enter"), mock.patch.dict(os.environ, {"CYBERSTUDIO_BOARD_REPO": "someone/board"}):
            failing = self.tmp / "gh-fails"
            failing.write_text("#!/bin/sh\necho 'not signed in' >&2\nexit 4\n", encoding="utf-8")
            failing.chmod(failing.stat().st_mode | stat.S_IEXEC)
            with mock.patch("shutil.which", return_value=str(failing)):
                failed = public.enter(self.level, self.starter)
            self.assertEqual((failed["posted"], failed["problem"]), (False, "not signed in"))
        with self.board_at("stale", [row(self.level, "abc", 50.0, "2026-01-01T00:00:00Z", sha="0" * 64)]):
            with mock.patch.dict(os.environ, {"CYBERSTUDIO_BOARD_URL": os.environ["CYBERSTUDIO_BOARD_URL"]}):
                board_doc = json.loads(Path(os.environ["CYBERSTUDIO_BOARD_URL"]).read_text(encoding="utf-8"))
                board_doc["level_sha256"] = "0" * 64
                Path(os.environ["CYBERSTUDIO_BOARD_URL"]).write_text(json.dumps(board_doc), encoding="utf-8")
                self.assertIn("another version", public.enter(self.level, self.starter, post=False)["note"])

    def test_the_workflow_of_the_board_runs_the_judge_and_never_puts_issue_text_in_a_shell(self):
        text = (_env.ROOT.parent / ".github" / "workflows" / "board.yml").read_text(encoding="utf-8")
        self.assertIn(f"startsWith(github.event.issue.title, '{public.TITLE}')", text)
        self.assertIn(f"secrets.{public.SECRET_ENV}", text)
        self.assertIn(f"refs/heads/{public.BRANCH}", text)
        for command in ("play judge --data _board --entry", "play judge --data _board --rejudge"):
            self.assertIn(command, text)
        run_block = text.split("run: |", 1)[1]
        self.assertNotIn("${{", run_block)                     # what GitHub knows reaches the script through the environment only
        self.assertNotIn("issue.body", text)
        self.assertNotIn("issue.title }}", text)
        self.assertRegex(text, r"numpy==\d+\.\d+\.\d+ mujoco==\d+\.\d+\.\d+")
        self.assertNotIn("concurrency:", text)                  # a queue of one would drop entries that arrive together


class ScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.home = Path(tempfile.mkdtemp(prefix="cyberstudio-public-screen-"))
        cls.file = cls.home / "data" / "pinch" / "board.json"
        cls.base = f"http://127.0.0.1:{_env.free_port()}"
        cls.proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--port", cls.base.rsplit(":", 1)[1]], cwd=_env.ROOT,
                                    env=_env.child_env(cls.home, CYBERSTUDIO_BOARD_URL=str(cls.file), CYBERSTUDIO_BOARD_REPO="someone/board", PATH="/usr/bin:/bin"),
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _env.wait_http(cls.base + "/api/meta")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)

    def test_the_screen_shows_the_public_board_and_prepares_an_entry_without_posting(self):
        status, level = _env.http_json(self.base + "/api/play/level")
        self.assertEqual((status, level["public_board"]["repository"], level["public_board"]["url"]), (200, "someone/board", str(self.file)))
        status, closed = _env.http_json(self.base + "/api/play/public")
        self.assertEqual((status, closed["open"], closed["repository"]), (200, False, "someone/board"))
        self.assertIn("not open yet", closed["note"])
        if PHYSICS:
            status, refused = _env.http_json(self.base + "/api/play/submit", {"policy": self.level.doc["starter"]["policy"], "public": True})
            self.assertEqual(status, 400, refused)
            self.assertIn("Nothing was posted", refused["error"])
        public.write_ranking(self.level, self.home / "data")
        status, shown = _env.http_json(self.base + "/api/play/public")
        self.assertEqual((status, shown["open"], shown["schema"], shown["rows"], shown["level_here"]), (200, True, public.BOARD_SCHEMA, [], self.level.fingerprint()))
        if PHYSICS:
            status, out = _env.http_json(self.base + "/api/play/submit", {"policy": self.level.doc["starter"]["policy"], "public": True})
            self.assertEqual(status, 200, out)
            self.assertTrue(out["entry"]["link"].startswith("https://github.com/someone/board/issues/new?title=%5Bentry%5D+pinch+"))
            self.assertIn("Not posted from here", out["entry"]["say"])
            self.assertTrue((self.home / "play" / "pinch" / "outbox" / f"{out['entry']['entry_id']}.md").is_file())
            self.assertFalse((self.home / "play" / "pinch" / "entries").exists())          # the board of this machine is not touched


@unittest.skipUnless(PHYSICS, NEEDS)
class JudgeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.starter = run.normalize(cls.level, cls.level.doc["starter"]["policy"])
        cls.patch = mock.patch.object(public, "trials", a_few_trials)
        cls.patch.start()

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()

    def policy(self, n):
        """The starter policy with one number changed: another policy, so another entry."""
        doc = copy.deepcopy(self.starter)
        doc["knots"][0]["action"][0] = round(doc["knots"][0]["action"][0] + 0.01 * n, 4)
        return doc

    def issue(self, policy, **more):
        return "An entry.\n\n```json\n" + json.dumps({"schema": board.ENTRY_SCHEMA, "level": "pinch", "policy": policy, **more}) + "\n```\n"

    def test_the_judge_plays_a_policy_on_its_trials_and_says_how_many_held_and_not_which(self):
        with self.assertRaisesRegex(PlayError, public.SECRET_ENV):
            public.judge(self.level, self.starter, "")
        got = public.judge(self.level, self.starter, SECRET)
        self.assertEqual((got["trials"], got["held_back"]["trials"], len(got["by_friction"])), (12, 3, 7))
        self.assertEqual(got["successes"], sum(got["by_friction"]) + got["held_back"]["successes"])
        self.assertEqual((got["trials_id"], got["made_with"]), (public.trials_id(self.level, SECRET), run.made_with()))
        self.assertEqual(got, public.judge(self.level, self.starter, SECRET))
        self.assertFalse({"cells", "grid", "starts_mm", "dxy"} & set(got))

    def test_an_issue_becomes_a_row_or_an_answer_that_says_why_not(self):
        data = Path(tempfile.mkdtemp(prefix="cyberstudio-judge-"))
        t0 = 1_800_000_000.0
        with self.assertRaisesRegex(PlayError, public.SECRET_ENV):
            public.intake(self.issue(self.starter), "alice", 1, data, "")
        with mock.patch.object(public, "_now", lambda: "2027-01-15T08:00:00Z"):          # t0 as the judge writes it
            first = public.intake(self.issue(self.policy(1), score={"successes": 999}, author={"name": "Team <b>A</b>"}, agent={"model": "model-x @someone"}), "alice", 11, data, SECRET, now=t0)
            self.assertTrue(first["accepted"], first["reason"])
            row_file = data / "pinch" / "entries" / f"{first['row']['entry_id']}.json"
            stored = json.loads(row_file.read_text(encoding="utf-8"))
            self.assertEqual((stored["account"], stored["issue"], stored["baseline"], stored["trials"], stored["author"]), ("alice", 11, False, 12, "Team <b>A</b>"))
            self.assertLessEqual(stored["successes"], 12)                              # the score an entry states is not the one that is kept
            for text in ("**Judged.**", "@alice", f"`{stored['entry_id']}`", "Held-back trials", "model-x someone", "Simulation only"):
                self.assertIn(text, first["reply"])
            self.assertNotIn("knots", first["reply"])
            self.assertNotIn("@someone", first["reply"])                                # a declared name cannot mention anyone
            shown = json.loads((data / "pinch" / "board.json").read_text(encoding="utf-8"))
            self.assertEqual(sorted((r["account"], r["baseline"]) for r in shown["rows"]), [("CyberStudio", True), ("CyberStudio", True), ("alice", False)])
            self.assertEqual((first["of"], shown["rows"][first["rank"] - 1]["entry_id"]), (3, stored["entry_id"]))
            # the same policy again, whoever sends it; and what is not an entry
            again = public.intake(self.issue({**self.policy(1), "note": "with a note"}), "bob", 12, data, SECRET, now=t0)
            self.assertEqual((again["accepted"], "already on the board" in again["reason"], "issue #11" in again["reason"]), (False, True, True))
            baseline = json.loads(next((self.level.dir / "entries").glob("*.json")).read_text(encoding="utf-8"))["policy"]
            self.assertIn("a baseline of the level", public.intake(self.issue(baseline), "bob", 13, data, SECRET, now=t0)["reason"])
            for body, why in (("hello", "No entry found"), (self.issue(self.starter).replace("pinch", "nope"), "names no level"),
                              (self.issue({"kind": "python", "source": "import os"}), "Unknown policy kind"),
                              (json.dumps({"schema": "something/else"}), "Not a")):
                out = public.intake(body, "bob", 14, data, SECRET, now=t0)
                self.assertEqual((out["accepted"], out["row"]), (False, None))
                self.assertIn(why, out["reason"])
                self.assertIn("**Not entered.**", out["reply"])
            self.assertFalse(public.intake(self.issue(self.policy(9)), "not an account", 15, data, SECRET, now=t0)["accepted"])
            self.assertEqual(len(list((data / "pinch" / "entries").glob("*.json"))), 3)
            # three entries in 24 hours, and the fourth waits
            for n in (2, 3):
                self.assertTrue(public.intake(self.issue(self.policy(n)), "alice", 20 + n, data, SECRET, now=t0 + 60 * n)["accepted"])
            late = public.intake(self.issue(self.policy(4)), "alice", 24, data, SECRET, now=t0 + 3600)
            self.assertEqual((late["accepted"], "3 is the limit" in late["reason"], "@alice" in late["reason"]), (False, True, True))
            self.assertTrue(public.intake(self.issue(self.policy(4)), "bob", 25, data, SECRET, now=t0 + 3600)["accepted"])       # the limit is per account
        with mock.patch.object(public, "_now", lambda: "2027-01-16T09:30:00Z"):
            self.assertTrue(public.intake(self.issue(self.policy(5)), "alice", 26, data, SECRET, now=t0 + 25.5 * 3600)["accepted"])
        # a new secret: every row is judged again on the new trials, and who entered when stays
        before = {r["entry_id"]: r for r in public.read_rows(data, "pinch")}
        out = public.rejudge(self.level, data, SECRET + " rotated")
        after = {r["entry_id"]: r for r in public.read_rows(data, "pinch")}
        self.assertEqual((out["rejudged"], out["left_as_they_were"], out["entries"], out["trials_id"]), (len(before), 0, 7, public.trials_id(self.level, SECRET + " rotated")))
        self.assertEqual({k: (r["account"], r["issue"], r["entered_utc"]) for k, r in after.items()}, {k: (r["account"], r["issue"], r["entered_utc"]) for k, r in before.items()})
        self.assertEqual({r["trials_id"] for r in after.values()}, {out["trials_id"]})
        self.assertEqual(public.rejudge(self.level, data, SECRET + " rotated")["rejudged"], 0)

    def test_the_command_of_the_judge_answers_in_a_file_for_the_issue(self):
        data = Path(tempfile.mkdtemp(prefix="cyberstudio-judge-cli-"))
        entry = data / "entry.md"
        entry.write_text(self.issue(self.policy(7), agent={"model": "model-y"}), encoding="utf-8")

        def judge(*args):
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()) as err:
                code = cli.main(["play", "judge", *args])
            return code, out.getvalue(), err.getvalue()

        with mock.patch.dict(os.environ, {public.SECRET_ENV: ""}):
            self.assertEqual(judge("--data", str(data / "board"), "--rejudge")[0], 1)
        with mock.patch.dict(os.environ, {public.SECRET_ENV: SECRET}):
            self.assertEqual(judge("--data", str(data / "board"))[0], 2)
            code, out, err = judge("--data", str(data / "board"), "--rejudge", "--reply", str(data / "opened.md"))
            self.assertEqual((code, json.loads(out)["pinch"]["baselines_judged"], json.loads(out)["pinch"]["entries"]), (0, 2, 2), err)
            self.assertIn("2 entries", (data / "opened.md").read_text(encoding="utf-8"))
            code, out, err = judge("--data", str(data / "board"), "--entry", str(entry), "--account", "carol", "--issue", "31", "--reply", str(data / "reply.md"))
            answer = json.loads(out)
            self.assertEqual((code, answer["accepted"], answer["of"]), (0, True, 3), err)
            self.assertIn(f"`{answer['entry_id']}` by @carol", (data / "reply.md").read_text(encoding="utf-8"))
            code, out, err = judge("--data", str(data / "board"), "--entry", str(entry), "--account", "dave", "--issue", "32", "--reply", str(data / "reply.md"))
            self.assertEqual((code, json.loads(out)["accepted"]), (0, False), err)        # a refusal is an answer, not a failure of the judge
            self.assertIn("**Not entered.**", (data / "reply.md").read_text(encoding="utf-8"))
            # and the board that was written is the one everybody reads
            with mock.patch.dict(os.environ, {"CYBERSTUDIO_BOARD_URL": str(data / "board" / "pinch" / "board.json")}):
                shown = public.fetch("pinch")
                self.assertEqual([r["account"] for r in shown["rows"] if not r["baseline"]], ["carol"])
                self.assertEqual(shown["rows"][0]["agent"]["model"] if shown["rows"][0]["account"] == "carol" else "model-y", "model-y")
                link = mcp_server.execute_tool("submit_physics_policy", {"policy": self.policy(8), "public": True, "author": "erin"})
                self.assertEqual((link["posted"], link["issue"], "body" in link), (False, "", False))
                self.assertIn("issues/new?title=%5Bentry%5D+pinch+", link["link"])
                self.assertIn("Entries are public", link["say"])


if __name__ == "__main__":
    unittest.main()
