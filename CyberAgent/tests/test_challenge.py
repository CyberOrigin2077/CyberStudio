"""A challenge: one cell of the physics level as something a visitor can open, switch the grip of and judge again."""

import copy
import json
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
from cyberstudio.play.level import EVIDENCE, load_level

PLAY = WEB_ROOT / "assets" / "play"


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
        self.assertEqual(c["links"], {"try": f"/try?c={c['ref']}", "play": f"/play?c={c['ref']}"})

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
        self.assertLess(10.0, cell["final_xy_mm"])
        self.assertLess(cell["final_xy_mm"], 20.0)
        self.assertEqual(challenge.judge(cell, checks, a["official"]), challenge.judge(cell, checks))
        self.assertTrue(challenge.judge(cell, checks, 20.0)["ok"])
        strict = challenge.judge(cell, checks, 10.0)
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
            "": "format", "pinch": "format", "pinch-2": "format", "Pinch-2-1": "format", "pinch-2-1@xyz": "format", "pinch-2-1@abc": "format", "../pinch-2-1": "format",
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
        with urllib.request.urlopen(self.base + "/try", timeout=20) as res:
            page = res.read().decode("utf-8")
        for text in ("Can you get this piece inside the circle?", "Give your AI a body.", "Try another grip", 'id="nav-how"', "/assets/twin.js", "/assets/challenge.js"):
            self.assertIn(text, page)
        self.assertNotIn("<form", page)
        with urllib.request.urlopen(self.base + "/", timeout=20) as res:
            self.assertIn('id="to-try" href="/try"', res.read().decode("utf-8"))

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


if __name__ == "__main__":
    unittest.main()
