"""A challenge: one cell of the physics level as something a visitor can open, switch the grip of and judge again."""

import copy
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import _env
from cyberstudio.paths import WEB_ROOT
from cyberstudio.play import challenge
from cyberstudio.play.level import EVIDENCE, load_level, physics_ready

PLAY = WEB_ROOT / "assets" / "play"
PHYSICS = physics_ready()[0]


def rollout(run: dict) -> dict:
    return json.loads((WEB_ROOT / run["replay"].lstrip("/")).read_text(encoding="utf-8"))


class DescriptionTests(unittest.TestCase):
    """Nothing here simulates: a challenge is read from the level and from the rollouts that ship with it."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.all = challenge.builtin()
        cls.first = next(c for c in cls.all["challenges"] if c["id"] == cls.all["default"])

    def test_the_default_is_one_cell_with_two_rollouts_that_end_differently(self):
        c = self.first
        self.assertEqual((self.all["schema"], c["schema"]), (challenge.LIST_SCHEMA, challenge.SCHEMA))
        self.assertEqual((c["question"], c["evidence"], c["gap"]), ("Can you get this piece inside the circle?", EVIDENCE, None))
        self.assertEqual([r["kind"] for r in c["runs"]], ["recorded simulation"] * 2)
        by = {r["id"]: r for r in c["runs"]}
        self.assertEqual((c["pair"]["first"], c["pair"]["other"]), ("reference", "random-search"))
        self.assertEqual((by["reference"]["verdict"]["ok"], by["random-search"]["verdict"]["ok"]), (False, True))
        self.assertNotEqual(by["reference"]["label"], by["random-search"]["label"])
        self.assertEqual(c["links"], {"try": f"/try?c={c['ref']}", "play": f"/play?c={c['ref']}", "workspace": f"/workspace?c={c['ref']}",
                                      "public": f"{challenge.PUBLIC_COPY}/try/?c={c['ref']}", "public_list": f"{challenge.PUBLIC_COPY}/api/play/challenge.json"})
        self.assertTrue(challenge.PUBLIC_COPY.startswith("https://"))   # a link handed to another person never points at this machine

    def test_the_two_rollouts_were_made_under_the_same_conditions(self):
        c = self.first
        a, b = (rollout(r) for r in c["runs"])
        for key in ("level", "pad_friction", "start", "steps", "step_s", "reference"):
            self.assertEqual(a[key], b[key], key)
        self.assertEqual((a["pad_friction"], a["start"]), (c["condition"]["pad_friction"], c["condition"]["start"]))
        self.assertEqual(c["condition"]["start_mm"], self.level.doc["score"]["starts_mm"][a["start"]])
        self.assertNotEqual(a["object"], b["object"])   # the piece does not move the same way: the difference can be seen

    def test_the_version_is_the_start_of_the_hash_of_the_level(self):
        full = self.level.fingerprint()
        self.assertEqual((self.all["version"], self.all["level_sha256"], self.first["level_sha256"]), (full[:challenge.VERSION_DIGITS], full, full))
        self.assertEqual(self.first["ref"], f"{self.first['id']}@{full[:challenge.VERSION_DIGITS]}")

    def test_the_official_verdict_of_every_shipped_rollout_is_the_one_the_rollout_carries(self):
        checks, seen = self.level.doc["score"]["checks"], 0
        for item in challenge.kept(self.level):
            cell = json.loads((PLAY / item["file"]).read_text(encoding="utf-8"))["cell"]
            got = challenge.judge(cell, checks)
            self.assertEqual({k: bool(cell[k]) for k in ("lifted", "carried", "placed", "ok")}, got, item["file"])
            seen += 1
        self.assertGreaterEqual(seen, 3)

    def test_a_circle_of_your_own_judges_the_same_rollout_again_and_changes_nothing(self):
        c, checks = self.first, self.first["success"]
        a = c["adjustable"][0]
        self.assertEqual((a["kind"], a["official"], a["max"], a["steps"][0]), ("standard", checks["placed"]["final_xy_max_m"] * 1000.0, a["official"], a["official"]))
        self.assertLess(a["min"], a["official"])
        passing = next(r for r in c["runs"] if r["verdict"]["ok"])
        cell, before = passing["cell"], copy.deepcopy(passing["cell"])
        self.assertEqual(cell["final_xy_mm"], 3.9)
        self.assertTrue(challenge.judge(cell, checks, 10.0)["ok"])
        self.assertEqual(challenge.judge(cell, checks, a["official"]), challenge.judge(cell, checks))
        self.assertTrue(challenge.judge(cell, checks, 20.0)["ok"])
        # A separate boundary fixture lies between the 10 mm and 20 mm circles.
        fixture = dict(cell, final_xy_mm=12.0)
        self.assertTrue(challenge.judge(fixture, checks, 40.0)["ok"])
        self.assertTrue(challenge.judge(fixture, checks, 20.0)["ok"])
        strict = challenge.judge(fixture, checks, 10.0)
        self.assertEqual((strict["lifted"], strict["carried"], strict["placed"], strict["ok"]), (True, True, False, False))
        self.assertEqual(cell, before)
        self.assertTrue(passing["verdict"]["ok"])   # the verdict of the level is not rewritten
        failing = next(r for r in c["runs"] if not r["verdict"]["ok"])
        self.assertFalse(challenge.judge(failing["cell"], checks, 10000.0)["ok"])   # a piece that was dropped is not saved by a wide circle

    def test_a_cell_with_one_rollout_says_that_there_is_no_comparison(self):
        alone = [c for c in self.all["challenges"] if c["id"] != self.all["default"]]
        self.assertTrue(alone)
        for c in alone:
            self.assertEqual((len(c["runs"]), c["pair"]), (1, None), c["id"])
            self.assertIn("no comparison to show", c["gap"])
            self.assertEqual(challenge.resolve(c["id"])["id"], c["id"])

    def test_a_rollout_filed_under_another_cell_is_not_offered(self):
        c = self.first
        other = (c["condition"]["rung"] + 1) % len(self.level.doc["score"]["pad_friction"])
        moved = [dict(item, rung=other) for item in challenge.kept(self.level) if (item["rung"], item["start"]) == (c["condition"]["rung"], c["condition"]["start"])]
        with mock.patch.object(challenge, "kept", return_value=moved):
            self.assertEqual(challenge.describe(self.level, other, c["condition"]["start"])["runs"], [])


class ReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.default = challenge.builtin()["default"]

    def test_a_reference_opens_with_and_without_the_version(self):
        full = self.level.fingerprint()
        for ref in (self.default, f"{self.default}@{full[:8]}", f"{self.default}@{full[:12]}", f"{self.default}@{full}", f"  {self.default}  "):
            self.assertEqual(challenge.resolve(ref)["id"], self.default, ref)

    def test_a_reference_that_cannot_be_opened_says_why_and_is_not_replaced(self):
        full = self.level.fingerprint()
        other = ("0" if full[0] != "0" else "1") + full[1:]
        cases = {
            "": "format", "pinch": "format", "pinch-2": "format", "Pinch-0-8": "format", "pinch-2-5@xyz": "format", "pinch-2-5@abc": "format", "../pinch-2-5": "format",
            "nolevel-2-1": "level",
            "pinch-99-1": "cell", "pinch-2-99": "cell", "pinch-0-0": "cell",
            f"{self.default}@{other[:12]}": "version", f"{self.default}@{other}": "version", f"{self.default}@{full[:12]}{'0' if full[12] != '0' else '1'}": "version",   # the first digits alone are not enough
        }
        for ref, reason in cases.items():
            with self.assertRaises(challenge.Unresolved) as caught:
                challenge.resolve(ref)
            self.assertEqual(caught.exception.reason, reason, ref)
            self.assertTrue(str(caught.exception))
        with self.assertRaises(challenge.Unresolved) as caught:
            challenge.resolve(f"{self.default}@{other[:12]}")
        self.assertIn(challenge.version(self.level), str(caught.exception))   # says the version this copy has
        with self.assertRaises(challenge.Unresolved) as caught:
            challenge.resolve("pinch-0-0")
        self.assertIn("holds no rollout", str(caught.exception))

    def test_the_browser_reads_a_reference_with_the_same_pattern_and_the_same_rule(self):
        js = (WEB_ROOT / "assets" / "challenge.js").read_text(encoding="utf-8")
        self.assertIn("/" + challenge._REF.pattern + "/", js)
        self.assertIn("doc.level_sha256.startsWith(m[4])", js)
        self.assertIn("final_xy_mm <= limit && cell.final_speed_mm_s <= checks.placed.final_speed_max_m_s * 1000", js)


class ScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="cyberstudio-try-"))
        cls.base = f"http://127.0.0.1:{_env.free_port()}"
        cls.proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--port", cls.base.rsplit(":", 1)[1]],
                                    cwd=_env.ROOT, env=_env.child_env(cls.home), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _env.wait_http(cls.base + "/api/meta")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)

    def test_the_first_screen_asks_one_question_and_keeps_the_pipeline_one_link_away(self):
        with urllib.request.urlopen(self.base + "/", timeout=20) as res:
            home = res.read().decode("utf-8")
        self.assertIn('id="to-try" href="/try?run=reference"', home)
        self.assertIn("From human motion to robot skills", home)
        with urllib.request.urlopen(self.base + "/try?c=pinch-2-5&run=reference", timeout=20) as res:
            page = res.read().decode("utf-8")
        self.assertIn('id="trial-template"', page)
        self.assertEqual(page.count('id="question"'), 1)
        self.assertIn('id="task">Lift, carry and place the piece.', page)
        self.assertIn('href="/" id="nav-how">Pipeline</a>', page)
        self.assertIn('id="tuned-motion"', page)
        self.assertIn('id="codex-start-link"', page)
        self.assertIn('src="/assets/physics-desk.js"', page)
        self.assertNotIn("<form", page)
        with urllib.request.urlopen(self.base + "/assets/physics-desk.js", timeout=20) as res:
            desk = res.read().decode("utf-8")
        self.assertIn("window.startPhysicsTrial(visit)", desk)
        for name in ("twin", "challenge", "physics-try"):
            self.assertIn(f"'{name}'", desk)
            with urllib.request.urlopen(self.base + f"/assets/{name}.js", timeout=20) as res:
                script = res.read().decode("utf-8")
            self.assertTrue(script, name)
            if name == "challenge":
                self.assertIn("Try another grip", script)
            if name == "physics-try":
                self.assertIn("Challenge.list()", script)
                self.assertIn("Lift the Christmas tree base and set it down inside the circle.", script)
        status, trial = _env.http_json(self.base + "/api/play/challenge?c=pinch-2-5")
        self.assertEqual((status, trial["question"]), (200, "Can you get this piece inside the circle?"))

    def test_the_app_answers_with_the_challenges_and_refuses_what_it_cannot_open(self):
        status, listed = _env.http_json(self.base + "/api/play/challenge")
        self.assertEqual((status, listed["schema"], listed["default"]), (200, challenge.LIST_SCHEMA, challenge.builtin()["default"]))
        self.assertEqual(listed, json.loads(json.dumps(challenge.builtin())))
        ref = listed["challenges"][0]["ref"]
        status, one = _env.http_json(self.base + "/api/play/challenge?c=" + ref)
        self.assertEqual((status, one["ref"], one["schema"]), (200, ref, challenge.SCHEMA))
        for c in listed["challenges"]:
            for run in c["runs"]:
                with urllib.request.urlopen(self.base + run["replay"], timeout=20) as res:
                    self.assertEqual(json.loads(res.read())["cell"], run["cell"])
        for bad, reason in ((listed["default"] + "@00000000", "version"), ("pinch-0-0", "cell"), ("nolevel-2-1", "level"), ("nonsense", "format")):
            status, out = _env.http_json(self.base + "/api/play/challenge?c=" + bad)
            self.assertEqual((status, out["reason"], out["ref"]), (404, reason, bad), out)
            self.assertNotIn("runs", out)


class FramesTests(unittest.TestCase):
    """Pictures of the rollouts, for a browser that cannot draw in 3D."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.all = challenge.builtin()
        cls.first = next(c for c in cls.all["challenges"] if c["id"] == cls.all["default"])

    def test_the_default_challenge_has_pictures_of_both_rollouts_made_from_this_version(self):
        c = self.first
        self.assertEqual(c["frames"], f"/assets/play/frames/{c['id']}.json")
        doc = json.loads((WEB_ROOT / c["frames"].lstrip("/")).read_text(encoding="utf-8"))
        self.assertEqual((doc["schema"], doc["challenge"], doc["level_sha256"], doc["circle_mm"]), ("cyberstudio.frames/v1", c["id"], self.level.fingerprint(), c["adjustable"][0]["official"]))
        self.assertEqual(set(doc["runs"]), {r["id"] for r in c["runs"]})
        for run in c["runs"]:
            took, seconds = doc["runs"][run["id"]], rollout(run)["steps"] * rollout(run)["step_s"]
            self.assertEqual(len(took["times"]), len(took["files"]))
            self.assertGreaterEqual(len(took["files"]), 8)
            self.assertEqual(took["times"], sorted(took["times"]))
            self.assertEqual(took["times"][0], 0)
            self.assertAlmostEqual(took["times"][-1], seconds, places=2)   # the last picture is the end of the run, where the verdict is read
            for name in took["files"]:
                self.assertTrue(name.startswith("/assets/play/frames/"), name)
                self.assertEqual((WEB_ROOT / name.lstrip("/")).read_bytes()[:2], b"\xff\xd8", name)
        size = sum(p.stat().st_size for p in (PLAY / "frames").iterdir())
        self.assertLess(size, 1_500_000)   # they ship with the package

    def test_pictures_of_another_version_of_the_level_are_not_offered(self):
        c = self.first
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "assets" / "play" / "frames"
            folder.mkdir(parents=True)
            with mock.patch.object(challenge, "WEB_ROOT", Path(tmp)):
                self.assertIsNone(challenge.describe(self.level, c["condition"]["rung"], c["condition"]["start"])["frames"])   # no manifest
                (folder / f"{c['id']}.json").write_text(json.dumps({"level_sha256": "0" * 64}), encoding="utf-8")
                self.assertIsNone(challenge.describe(self.level, c["condition"]["rung"], c["condition"]["start"])["frames"])
                (folder / f"{c['id']}.json").write_text("not json", encoding="utf-8")
                self.assertIsNone(challenge.describe(self.level, c["condition"]["rung"], c["condition"]["start"])["frames"])
                (folder / f"{c['id']}.json").write_text(json.dumps({"level_sha256": self.level.fingerprint()}), encoding="utf-8")
                self.assertEqual(challenge.describe(self.level, c["condition"]["rung"], c["condition"]["start"])["frames"], c["frames"])

    def test_a_challenge_without_pictures_says_so(self):
        for c in self.all["challenges"]:
            if c["id"] != self.all["default"]:
                self.assertIsNone(c["frames"], c["id"])


NEXT_STEP = """
globalThis.window = globalThis;
await import(process.argv[1]);
const base = { loaded: true, known: true, pair: true, circle: 40, official: 40, tighter: 20, officialOk: false, otherFails: false };
const cases = {
  watching: { ...base, known: false }, alone_watching: { ...base, known: false, pair: false },
  improved: { ...base, ok: true, act: 'run', before: false, officialOk: true },
  passed: { ...base, ok: true, act: 'run', before: null, officialOk: true },
  passed_smallest: { ...base, ok: true, act: 'standard', circle: 5, tighter: null, officialOk: true },
  regressed: { ...base, ok: false, act: 'run', before: true },
  no_improvement: { ...base, ok: false, act: 'run', before: false },
  no_improvement_yours: { ...base, ok: false, act: 'run', before: false, circle: 10 },
  yours_other_untried: { ...base, ok: false, act: 'standard', circle: 10, officialOk: true },
  yours_none_passes: { ...base, ok: false, act: 'standard', circle: 10, officialOk: true, otherFails: true },
  failed: { ...base, ok: false, act: 'run', before: null }, failed_alone: { ...base, ok: false, act: 'run', before: null, pair: false },
  no_recording: { loaded: false },
};
// What the page offers when something can take over: a search on this machine, or the way to a machine that can.
const start = { kind: 'start', rollouts: 300, about_s: 14 }, none = { ...base, ok: false, act: 'standard', circle: 10, officialOk: true, otherFails: true };
const hands = {
  start: { ...none, hand: start }, more: { ...none, hand: { kind: 'more', rollouts: 300, about_s: 14 } },
  running: { ...none, hand: { kind: 'running' } }, found: { ...none, hand: { kind: 'found', met: true } }, found_closer: { ...none, hand: { kind: 'found', met: false } },
  closer: { ...none, hand: { kind: 'closer', name: 'Grip 2' } }, install: { ...none, hand: { kind: 'install' } },
  carried: { ...none, carried: true, hand: start }, carried_static: { ...none, carried: true, hand: { kind: 'install' } },
  no_improvement: { ...base, ok: false, act: 'run', before: false, circle: 10, hand: start },
  other_untried: { ...none, otherFails: false, hand: start }, regressed: { ...base, ok: false, act: 'run', before: true, hand: start },
  failed: { ...base, ok: false, act: 'run', before: null, hand: start }, failed_alone: { ...base, ok: false, act: 'run', before: null, pair: false, hand: start },
  improved: { ...base, ok: true, act: 'run', before: false, officialOk: true, hand: start },
};
const all = o => Object.fromEntries(Object.entries(o).map(([k, x]) => [k, Challenge.next(x)]));
console.log(JSON.stringify({ plain: all(cases), hands: all(hands) }));
"""


@unittest.skipUnless(shutil.which("node"), "node is not on this machine")
class NextStepTests(unittest.TestCase):
    """After a result the page offers one next step. The rule is in challenge.js and is run here in Node."""

    @classmethod
    def setUpClass(cls):
        ran = subprocess.run([shutil.which("node"), "--input-type=module", "-e", NEXT_STEP, str(WEB_ROOT / "assets" / "challenge.js")], capture_output=True, text=True, timeout=60)
        if ran.returncode:
            raise AssertionError(ran.stderr[-600:])
        both = json.loads(ran.stdout)
        cls.out, cls.hands = both["plain"], both["hands"]

    def test_every_outcome_has_one_step_and_one_sentence(self):
        got = {k: (v["id"], v["action"]) for k, v in self.out.items()}
        self.assertEqual(got, {
            "watching": ("watching", "grip"), "alone_watching": ("watching", None),
            "improved": ("improved", "stricter"), "passed": ("passed", "stricter"), "passed_smallest": ("passed", "share"),
            "regressed": ("regressed", "grip"), "no_improvement": ("no-improvement", "play"), "no_improvement_yours": ("no-improvement", "reset"),
            "yours_other_untried": ("your-standard", "grip"), "yours_none_passes": ("your-standard", "share"),
            "failed": ("failed", "grip"), "failed_alone": ("failed", "play"), "no_recording": ("no-recording", "play"),
        })
        for key, step in self.out.items():
            self.assertEqual(set(step), {"id", "action", "label", "say"}, key)
            self.assertTrue(step["label"], key)
            if key not in ("watching", "alone_watching"):
                self.assertTrue(step["say"].endswith("."), key)

    def test_no_recording_is_not_called_a_failure_and_one_cell_is_not_called_a_skill(self):
        out = self.out
        self.assertIn("not a failure", out["no_recording"]["say"])
        self.assertNotIn("fail", out["no_recording"]["say"].replace("not a failure", ""))
        for key in ("improved", "passed", "passed_smallest"):
            self.assertIn("One cell of the level passes. That is not the skill.", out[key]["say"], key)
            self.assertNotRegex(out[key]["say"].lower(), r"master|learned|solved|can now", key)
        self.assertTrue(out["regressed"]["say"].startswith("Worse:"))
        self.assertTrue(out["no_improvement"]["say"].startswith("No improvement:"))
        self.assertTrue(out["improved"]["say"].startswith("Better:"))
        self.assertIn("The level itself still passes this run", out["yours_none_passes"]["say"])

    def test_when_no_recorded_grip_passes_one_press_lets_a_search_try(self):
        got = {k: (v["id"], v["action"], v["label"]) for k, v in self.hands.items()}
        self.assertEqual(got, {
            "start": ("your-standard", "agent", "Let a search try: allow 300 simulations"),
            "more": ("your-standard", "agent", "Let the search go further: allow 300 simulations"),
            "running": ("searching", "task", "View progress"), "found": ("found", "watch", "Watch the grip the search found"),
            "found_closer": ("found", "watch", "Watch the grip the search found"),
            # A search here may only shift the wrist at the release, so a grip that fails before it is not searched.
            "closer": ("your-standard", "closer", "Go back to Grip 2: it only misses the circle"),
            "install": ("your-standard", "install", "Continue on my computer"),
            "carried": ("carried", "agent", "Let a search try: allow 300 simulations"), "carried_static": ("your-standard", "install", "Continue on my computer"),
            "no_improvement": ("no-improvement", "agent", "Let a search try: allow 300 simulations"),
            # A grip that was not watched yet, a grip that passed before, and a pass come first.
            "other_untried": ("your-standard", "grip", "Try the other grip under this circle"), "regressed": ("regressed", "grip", "Go back to the grip that passed"),
            "failed": ("failed", "grip", "Try another grip"), "failed_alone": ("failed", "agent", "Let a search try: allow 300 simulations"),
            "improved": ("improved", "stricter", "Make it stricter: 20 mm"),
        })
        for key, step in self.hands.items():
            self.assertEqual(set(step), {"id", "action", "label", "say"}, key)
            self.assertTrue(step["say"].endswith("."), key)
            # The search is CyberStudio's own. A button never calls it an agent, and never names an AI app.
            self.assertNotRegex(step["label"].lower(), r"agent|codex|claude|\bai\b", key)
        self.assertIn("your 10 mm circle, on this machine, inside 300 simulations (about 14 s)", self.hands["start"]["say"])
        self.assertIn("goes on from the grip it found", self.hands["more"]["say"])
        self.assertIn("ends inside your 10 mm circle", self.hands["found"]["say"])
        self.assertIn("closer to the centre, still outside your 10 mm circle", self.hands["found_closer"]["say"])
        self.assertIn("may only shift the wrist at the release", self.hands["closer"]["say"])
        self.assertIn("Nothing is switched before you choose it", self.hands["closer"]["say"])
        self.assertIn("cannot try a new grip", self.hands["install"]["say"])
        self.assertIn("was carried here to be tried", self.hands["carried"]["say"])


class ChatTests(unittest.TestCase):
    """The workspace chat drives another task. Asked for the physics level it says so, and runs nothing."""

    @classmethod
    def setUpClass(cls):
        from cyberstudio.server import route_natural_chat
        from cyberstudio.workspace import PhysicalWorkspace
        cls.ask = staticmethod(route_natural_chat)
        cls.ws = PhysicalWorkspace("carried")
        cls.ws.ensure_initialized()
        cls.ref = next(c for c in challenge.builtin()["challenges"] if c["id"] == challenge.builtin()["default"])["ref"]

    def untouched(self, before):
        after = self.ws.load_state()
        for key in ("last_report", "active_skill", "budget_spent_usd", "practice_runs", "skills"):
            self.assertEqual(after.get(key), before.get(key), key)

    def test_a_carried_challenge_is_named_and_nothing_is_run(self):
        before = self.ws.load_state()
        for message in ("try the other grip on this piece", "play this challenge", "can you get the piece inside the circle?", f"run {self.ref}", "practice pinch-2-5 overnight"):
            out = self.ask(self.ws, message, challenge=self.ref)
            self.assertEqual(out["action"], {"type": "unsupported", "task": "physics_level", "challenge": self.ref, "play": f"/play?c={self.ref}"}, message)
            self.assertIn("Nothing was run.", out["reply"])
            self.assertIn("did not start Assembling Christmas in its place", out["reply"])
            self.assertIn(self.ref, out["reply"])
            self.untouched(before)
        self.assertEqual(self.ws.load_state()["chat_log"][-1]["text"], out["reply"])   # the answer is in the chat, where it was asked

    def test_a_challenge_named_in_the_message_needs_no_carried_one(self):
        out = self.ask(self.ws, "open pinch-2-5 please")
        self.assertEqual((out["action"]["type"], out["action"]["challenge"]), ("unsupported", self.ref))
        out = self.ask(self.ws, "play the physics level")
        self.assertEqual((out["action"]["type"], out["action"]["challenge"], out["action"]["play"]), ("unsupported", None, "/play"))

    def test_a_challenge_this_copy_cannot_open_is_said_as_it_is(self):
        before = self.ws.load_state()
        out = self.ask(self.ws, "try another grip", challenge="pinch-2-5@00000000")
        self.assertEqual((out["action"]["type"], out["action"]["challenge"]), ("unsupported", None))
        self.assertIn("cannot be opened here", out["reply"])
        self.assertIn("version", out["reply"])
        self.untouched(before)

    def test_the_task_of_this_chat_is_not_taken_for_the_physics_level(self):
        for message in ("practice the whole task overnight", "where does it break?", "replay the 12 stages", "grab the knife", "report 2024-12-24"):
            out = self.ask(self.ws, message)
            self.assertNotEqual((out["action"] or {}).get("type"), "unsupported", message)
        # With a carried challenge the words of this chat still mean this chat.
        out = self.ask(self.ws, "where does it break?", challenge=self.ref)
        self.assertNotEqual((out["action"] or {}).get("type"), "unsupported")

    @unittest.skipUnless(PHYSICS, "needs numpy and mujoco")
    def test_the_grip_and_the_circle_that_came_with_the_challenge_go_into_the_plan(self):
        before = self.ws.load_state()
        ask = lambda message, carried: self.ask(self.ws, message, challenge=self.ref, intent="improve", carried=carried)["action"]
        out = self.ask(self.ws, "improve it", challenge=self.ref, intent="improve", carried={"run": "random-search", "circle_mm": 10})
        plan = out["action"]["plan"]
        self.assertEqual((out["action"]["needs"], out["action"]["simulations"], out["action"]["task"]), ("grant", 0, None))
        self.assertEqual((plan["goal"]["circle_mm"], plan["start"]["run"], plan["mode"], [o["rollouts"] for o in plan["offered"]]), (10.0, "random-search", "cell", [300]))
        for part in ("inside the 10 mm circle", "run random-search", '"improve with at most 300 simulations"', "Nothing was run."):
            self.assertIn(part, out["reply"])
        # A circle the message says wins over the one on show; the grip stays.
        said = ask("improve it inside a 12 mm circle", {"run": "random-search", "circle_mm": 10})["plan"]
        self.assertEqual((said["goal"]["circle_mm"], said["start"]["run"]), (12.0, "random-search"))
        # Nothing on show, or something that is no grip and no number: the version kept and the circle of the level, as before.
        for carried in (None, {}, {"run": 5, "circle_mm": "abc"}, {"run": " ", "circle_mm": True}):
            plain = ask("improve it", carried)["plan"]
            self.assertEqual((plain["goal"]["circle_mm"], plain["start"]["run"], plain["mode"]), (plain["goal"]["official_mm"], "reference", "grid"), carried)
        # What cannot be planned is refused with the reason, and nothing takes its place.
        for carried, why in (({"circle_mm": float("nan")}, "The circle of a goal is between"), ({"circle_mm": 1e9}, "The circle of a goal is between"), ({"run": "no-such-run"}, "")):
            got = self.ask(self.ws, "improve it", challenge=self.ref, intent="improve", carried=carried)
            self.assertEqual((got["action"].get("error"), got["action"]["task"], got["action"].get("plan")), ("refused", None, None), carried)
            self.assertTrue(got["reply"].startswith("Nothing was started: "), got["reply"])
            self.assertIn(why, got["reply"])
        # A challenge named in the message is not the one on show, so what was on show does not go with it.
        named = self.ask(self.ws, f"improve {self.ref}", carried={"run": "random-search", "circle_mm": 10})["action"]["plan"]
        self.assertEqual((named["start"]["run"], named["mode"]), ("reference", "grid"))
        self.untouched(before)

    def test_a_message_the_chat_cannot_run_says_that_nothing_was_run(self):
        out = self.ask(self.ws, "fold my laundry")
        self.assertIsNone(out["action"])
        self.assertTrue(out["reply"].startswith("I found nothing in that message that I can run, so nothing was run."))


if __name__ == "__main__":
    unittest.main()
