"""Why a run fails, what may be done with two versions, a result as a file for another machine, and one set of words."""

import io
import json
import re
import shlex
import tempfile
import time
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import _env
from cyberstudio import cli, doctor, intent, mcp_server, skillpack, vocab
from cyberstudio.paths import WEB_ROOT
from cyberstudio.play import attempts, challenge, chat, explain, pack, software, task
from cyberstudio.play import run as play_run
from cyberstudio.play.level import INSTALL_HINT, PlayError, load_level, physics_ready

PHYSICS = physics_ready()[0]
NEEDS = "needs numpy and mujoco"
GOAL = "pinch-2-5"
# The long form of the README: the root README is the short one and points here.
LONG_FORM = _env.ROOT.parent / "docs" / "IN_DEPTH.md"
NOT = re.compile(r"\b(nothing|never|not|no|nowhere)\b", re.I)


def claims_sent(text):
    """The sentences of a text that say something was sent, and do not say that it was not."""
    return [s for s in re.split(r"(?<=[.:;!?])\s+", text) if re.search(r"\b(sent|submitted)\b", s, re.I) and not NOT.search(s)]


def shortest_path():
    text = LONG_FORM.read_text(encoding="utf-8")
    return text.split("\n## One challenge, three ways\n", 1)[1].split("\n## ", 1)[0]


class ExplainTests(unittest.TestCase):
    """The two runs that ship with a challenge are explained from the rollout that was recorded. Nothing simulates."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.ref = challenge.resolve(GOAL)["ref"]

    def test_reference_fails_on_lift_at_the_first_required_height(self):
        doc = explain.for_run(self.level, GOAL, "reference")
        self.assertEqual((doc["schema"], doc["challenge"], doc["run"], doc["simulations"], doc["verdict"]["ok"]), (explain.SCHEMA, self.ref, "reference", 0, False))
        self.assertEqual([(c["check"], c["ok"]) for c in doc["checks"]], [("lifted", False), ("carried", False), ("placed", False)])
        first = doc["first_violation"]
        self.assertEqual((first["check"], first["field"], first["located"]), ("lifted", "lift_mm", "step"))
        self.assertEqual((first["value"], first["limit"]), (30.1, 69.9))
        self.assertEqual(first["step"], 140)
        self.assertEqual(first["t_s"], 2.8)
        self.assertEqual(doc["frame"]["step"], 140)
        self.assertEqual(doc["data"]["replay"], "/api/play/replay?run=reference&rung=2&start=5")
        self.assertIn("replayed and not computed now", doc["source"])

    def test_fixture_lift_failure_has_a_measured_time_and_frame(self):
        at = attempts.where(self.level, GOAL)
        source = explain.shipped(self.level, at, "reference")
        cell = dict(source["cell"], lifted=False, lift_mm=38.2)
        series = explain.series_of(source)
        series["object_z_mm"] = dict(series["object_z_mm"], simulation=[0.0]*series["steps"])
        doc = explain.build(self.level, at, "reference", cell, "lift fixture", series=series)
        first = doc["first_violation"]
        self.assertEqual((first["check"], first["field"], first["located"], first["step"]), ("lifted", "lift_mm", "step", 140))
        self.assertEqual(first["t_s"], 2.8)
        self.assertLess(first["value"], first["limit"])
        self.assertIn("needs", first["measured"])
        self.assertEqual(doc["frame"], {"step": 140, "t_s": first["t_s"], "open": f"/try?c={self.ref}&run=reference&at=140"})

    def circle_fixture(self, radius):
        at = attempts.where(self.level, GOAL)
        source = explain.shipped(self.level, at, "random-search")
        cell = dict(source["cell"], final_xy_mm=12.0)
        return explain.build(self.level, at, "random-search", cell, "12 mm boundary fixture", radius, explain.series_of(source))

    def test_a_cause_is_a_guess_and_what_was_not_sampled_is_not_filled_in(self):
        doc = explain.for_run(self.level, GOAL, "reference")
        facts = {f["id"] for f in doc["facts"]}
        gone = {u["field"] for u in doc["unavailable"]}
        self.assertEqual(gone, {"pad_slip", "friction_margin", "turn_by_step", "joint_torque"})
        self.assertTrue(doc["causes"])
        for cause in doc["causes"]:
            self.assertEqual(cause["status"], "guess")
            self.assertTrue(set(cause["rests_on"]) <= facts, cause)      # a guess rests on something that was measured
            self.assertIn(cause["would_settle"], gone)                   # and names what would settle it, which is not there
        for fact in doc["facts"]:
            self.assertNotIn(fact["field"], gone)
            self.assertTrue(fact["about"] and fact["say"])
        said = "\n".join(doc["say"])
        self.assertIn("A guess, not a finding", said)
        self.assertIn("nothing here measured why", said)
        self.assertIn("Not available", said)
        self.assertIn("Nothing was run for this answer", said)

    def test_a_run_that_passes_has_nothing_to_explain_until_the_circle_is_stricter(self):
        doc = explain.for_run(self.level, GOAL, "random-search")
        self.assertEqual((doc["verdict"]["ok"], doc["first_violation"], doc["frame"], doc["causes"]), (True, None, None, []))
        self.assertTrue(explain.for_run(self.level, GOAL, "random-search", 10)["verdict"]["ok"])
        self.assertTrue(self.circle_fixture(40)["verdict"]["ok"])
        strict = self.circle_fixture(10)
        first = strict["first_violation"]
        self.assertEqual((strict["verdict"]["ok"], first["check"], first["located"], first["step"]), (False, "placed", "end", 332))   # the last step of a rollout
        self.assertEqual((strict["circle_mm"], strict["official_mm"]), (10.0, 40.0))
        self.assertTrue(strict["frame"]["open"].endswith(f"&run=random-search&circle=10&at={first['step']}"))
        self.assertEqual({c["status"] for c in strict["causes"]}, {"guess"})

    def test_a_rounded_number_on_the_line_of_the_circle_is_said_as_that(self):
        on = self.circle_fixture(12)
        self.assertEqual((on["cell"]["final_xy_mm"], on["circle_mm"], on["on_the_line"], on["simulations"]), (12.0, 12.0, True, 0))
        self.assertEqual(sum(line.startswith("On the line: this number is kept to one decimal, and 12 mm reads exactly on the 12 mm circle.") for line in on["say"]), 1)
        for circle in (None, 10, 13):
            off = self.circle_fixture(circle)
            self.assertFalse(off["on_the_line"], circle)
            self.assertFalse(any(line.startswith("On the line") for line in off["say"]), circle)

    def test_a_challenge_or_a_run_this_copy_does_not_have_is_refused_and_not_explained(self):
        with self.assertRaises(challenge.Unresolved):
            explain.for_run(self.level, "pinch-9-9", "reference")
        with self.assertRaisesRegex(PlayError, "No run 'nope'"):
            explain.for_run(self.level, GOAL, "nope")

    def test_the_command_line_and_an_agent_get_the_same_explanation_without_the_two_packages(self):
        missing = (False, f"Physics levels need numpy and mujoco, which are not installed. Install with: {INSTALL_HINT}")
        with mock.patch("cyberstudio.play.explain.physics_ready", return_value=missing), mock.patch("cyberstudio.play.level.physics_ready", return_value=missing):
            told = mcp_server.execute_tool("explain_physics_run", {"challenge": GOAL, "run": "reference"})
        self.assertEqual((told["first_violation"]["check"], told["frame"]["step"], told["simulations"]), ("lifted", 140, 0))
        self.assertEqual(told["data"]["watch"], f"/try?c={self.ref}&run=reference")
        self.assertEqual({c["status"] for c in told["causes"]}, {"guess"})
        shown = _env.cli("play", "explain", "reference", "--challenge", GOAL)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        for words in ("First check that fails", "Lifted: rose 30.1 mm (needs 70 mm)", "A guess, not a finding", "Not available", "the turn of the piece step by step (kept as one largest value)"):
            self.assertIn(words, " ".join(shown.stdout.split()), words)
        self.assertEqual(claims_sent(shown.stdout), [])


@unittest.skipUnless(PHYSICS, NEEDS)
class KeepTests(unittest.TestCase):
    """Keep the new version, go back one version, try again: the same three steps for a page, the chat and an agent."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.found = challenge.resolve(GOAL)
        # Its own index and task folder: other tests keep and improve the same challenge.
        cls.home = Path(tempfile.mkdtemp(prefix="cyberstudio-keep-"))
        cls.patches = [mock.patch.object(attempts, "HOME", cls.home), mock.patch.object(task, "HOME", cls.home)]
        for p in cls.patches:
            p.start()
        cls.done = task.start(cls.level, GOAL, rollouts=400, seed=0, wait=True)   # seed 0 meets the goal

    @classmethod
    def tearDownClass(cls):
        for p in cls.patches:
            p.stop()

    def say(self, message):
        return chat.act(self.found, intent.parse(message), {"via": "http", "client": "test"})

    def labels(self, offers):
        return [(o["intent"], o["label"]) for o in offers]

    def test_keep_is_the_seventh_thing_the_chat_reads(self):
        self.assertEqual(intent.INTENTS, ("reproduce", "explain", "improve", "compare", "keep", "undo", "stop"))
        for message, want in (("keep the new version", "keep"), ("keep it", "keep"), ("go back one version", "undo"), ("don't keep it", None)):
            self.assertEqual(intent.parse(message)["intent"], want, message)

    def test_the_comparison_comes_back_with_three_steps_and_a_link_to_the_same_trial(self):
        level, t = self.level, self.done
        keep, back, again = (vocab.VERBS[v]["label"] for v in ("keep", "back", "again"))
        self.assertEqual((t["result"]["improved"], t["open"]), (True, f"/try?c={self.found['ref']}&task={t['id']}"))
        self.assertEqual((t["baseline"]["first_violation"]["check"], t["best"]["first_violation"]), ("lifted", None))
        out = self.say("compare the two")
        act = out["action"]
        self.assertEqual((act["intent"], act["task"], act["before"], act["after"], act["open"]), ("compare", t["id"], t["baseline"]["run"], t["best"]["run"], t["open"]))
        self.assertEqual(self.labels(act["offers"]), [("keep", keep), ("improve", again)])
        self.assertIn(t["open"], out["reply"])
        self.assertNotIn(str(self.home), out["reply"])                      # a link to the trial, not a path to a file
        # Keep: the new version is the one the next task starts from, and the step on offer turns into going back.
        out = self.say("keep the new version")
        self.assertEqual((out["action"]["changed"], attempts.kept(level, GOAL)["run"]), (True, t["best"]["run"]))
        self.assertEqual(self.labels(out["action"]["offers"]), [("undo", back), ("improve", again)])
        self.assertEqual(self.say("keep the new version")["action"]["changed"], False)   # twice writes nothing
        # Go back: the version before is there again, and the new one was not deleted.
        out = self.say("go back one version")
        self.assertEqual((out["action"]["changed"], attempts.kept(level, GOAL)["original"]), (True, True))
        self.assertEqual(self.labels(out["action"]["offers"]), [("keep", keep), ("improve", again)])
        self.assertIsNotNone(play_run.policy_of(level, t["best"]["run"]))

    def test_a_version_that_is_no_better_never_takes_the_place_of_the_one_before(self):
        level, t = self.level, self.done
        # The same task, as it would read had its best candidate been no better than the start.
        raw = json.loads(task._file(level.id, t["id"]).read_text(encoding="utf-8"))
        raw["id"] = "t-00000000aa"
        raw["result"] = {**raw["result"], "improved": False, "keep": "original"}
        raw["state"] = "no_improvement"
        task._file(level.id, raw["id"]).write_text(json.dumps(raw), encoding="utf-8")
        try:
            worse = task.get(level, raw["id"])
            self.assertEqual(self.labels(chat.offers(level, GOAL, worse)), [("improve", vocab.VERBS["again"]["label"])])   # keep is not on offer
            with self.assertRaisesRegex(PlayError, "found no better version"):
                task.keepable(level, raw["id"], worse["best"]["run"])
            with self.assertRaisesRegex(PlayError, "found no better version"):
                mcp_server.execute_tool("keep_physics_version", {"challenge": GOAL})
            self.assertTrue(attempts.kept(level, GOAL)["original"])
            task.keepable(level, raw["id"], "random-search")   # another run is the person's to keep
        finally:
            task._file(level.id, raw["id"]).unlink()
        # The task that did find a better one: an agent keeps it when asked, and goes back.
        kept = mcp_server.execute_tool("keep_physics_version", {"challenge": GOAL}, workspace_url="http://127.0.0.1:9")
        self.assertEqual((kept["run"], kept["changed"], kept["simulations"], kept["open"]), (t["best"]["run"], True, 0, "http://127.0.0.1:9" + t["open"]))
        back = mcp_server.execute_tool("keep_physics_version", {"challenge": GOAL, "action": "undo"})
        self.assertEqual((back["changed"], back["left"], attempts.kept(level, GOAL)["original"]), (True, t["best"]["run"], True))

    def test_a_page_of_one_goal_is_not_handed_the_task_of_another(self):
        level, t = self.level, self.done
        # The same task, as it would read had it been started later for a 10 mm circle.
        raw = json.loads(task._file(level.id, t["id"]).read_text(encoding="utf-8"))
        raw.update(id="t-00000000cc", created=raw["created"] + 60, goal={**raw["goal"], "circle_mm": 10.0})
        task._file(level.id, raw["id"]).write_text(json.dumps(raw), encoding="utf-8")
        try:
            official = t["goal"]["circle_mm"]
            self.assertEqual(task.latest(level, GOAL)["id"], raw["id"])   # with no circle named: the newest one, as before
            self.assertEqual(task.latest(level, GOAL, circle_mm=official)["id"], t["id"])
            self.assertEqual(task.shown(level, GOAL, circle_mm="10")["id"], raw["id"])
            self.assertIsNone(task.shown(level, GOAL, circle_mm=25))
            rest = {o["id"]: o for o in task.others(level, GOAL, skip=t["id"])}
            self.assertNotIn(t["id"], rest)
            self.assertEqual((rest[raw["id"]]["circle_mm"], rest[raw["id"]]["open"]), (10.0, t["open"].replace(t["id"], raw["id"])))
            self.assertIn(t["id"], [o["id"] for o in task.others(level, GOAL, skip=raw["id"])])
            with self.assertRaisesRegex(PlayError, "must be a number"):
                task.latest(level, GOAL, circle_mm="wide")
        finally:
            task._file(level.id, raw["id"]).unlink()

    def test_a_later_task_that_was_stopped_early_does_not_hide_the_version_that_was_compared(self):
        level, t = self.level, self.done
        # A task started after it and stopped before it tried a candidate: it measured the start and found nothing.
        raw = json.loads(task._file(level.id, t["id"]).read_text(encoding="utf-8"))
        raw.update(id="t-00000000bb", state="stopped", exit="stopped", best=None, result=None, created=raw["created"] + 60)
        task._file(level.id, raw["id"]).write_text(json.dumps(raw), encoding="utf-8")
        try:
            self.assertEqual(task.latest(level, GOAL)["id"], raw["id"])
            act = self.say("compare the two")["action"]
            self.assertEqual((act["task"], act["offers"][0]["intent"]), (t["id"], "keep"))
            out = self.say("keep the new version")["action"]           # the step on offer keeps what was shown
            self.assertEqual((out["changed"], out["task"], attempts.kept(level, GOAL)["run"]), (True, t["id"], t["best"]["run"]))
            self.assertTrue(self.say("go back one version")["action"]["changed"])
        finally:
            task._file(level.id, raw["id"]).unlink()


@unittest.skipUnless(PHYSICS, NEEDS)
class PackTests(unittest.TestCase):
    """One result as a file for another machine: read first, played again only when asked, and never executed."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.fails = pack.build(cls.level, GOAL, "reference")
        cls.passes = pack.build(cls.level, GOAL, "random-search")

    @staticmethod
    def remake(data, edit):
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            files = {i.filename: z.read(i) for i in z.infolist()}
        edit(files)
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for name, content in files.items():
                z.writestr(name, content)
        return out.getvalue()

    @staticmethod
    def manifest(files, change):
        doc = json.loads(files["manifest.json"])
        change(doc)
        files["manifest.json"] = pack._json(doc)

    def test_a_package_holds_five_documents_and_no_code(self):
        for got, verdict, points in ((self.fails, False, 9), (self.passes, True, 22)):
            with zipfile.ZipFile(io.BytesIO(got["data"])) as z:
                names = z.namelist()
                docs = {n: json.loads(z.read(n)) for n in names}
            self.assertEqual(names, ["manifest.json", "challenge.json", "policy.json", "certificate.json", "explain.json"])
            m = docs["manifest.json"]
            self.assertEqual((m["schema"], m["holds_code"], m["challenge"], m["claims"]["cell"]["ok"]), (pack.SCHEMA, False, challenge.resolve(GOAL)["ref"], verdict))
            self.assertEqual(sum(map(sum, m["claims"]["grid"])), points)
            self.assertEqual(set(m["made_with"]), {"cyberstudio", "mujoco", "numpy", "platform", "python"})
            self.assertEqual([f["name"] for f in m["files"]], names[1:])
            self.assertLess(got["bytes"], pack.MAX_BYTES)
            self.assertRegex(got["name"], r"^pinch-2-5\.[0-9a-f]{12}\.challenge\.zip$")
            self.assertEqual(docs["explain.json"]["schema"], explain.SCHEMA)
            self.assertEqual(claims_sent(got["say"]), [])
        self.assertEqual(self.fails["manifest"]["claims"]["first_violation"], "lifted")

    def test_a_failure_and_a_success_both_reproduce_and_reading_one_plays_nothing(self):
        for got, words in ((self.fails, "does not end inside the 40 mm circle"), (self.passes, "ends inside the 40 mm circle")):
            read = pack.check(got["data"], rerun=False)
            self.assertEqual((read["state"], read["ok"], read["reason"], read["simulations"]), ("not_checked", None, "not_asked", 0))
            self.assertEqual([(s["id"], s["ok"]) for s in read["steps"]], [("files", True), ("version", True), ("conditions", True), ("policy", True), ("rerun", None)])
            again = pack.check(got["data"])
            self.assertEqual((again["state"], again["ok"], again["reason"], again["simulations"]), ("reproduced", True, None, 63))
            self.assertIn(words, again["say"])
        self.assertIn("A run that fails is a result too", pack.check(self.fails["data"])["say"])

    def test_a_package_that_is_not_whole_is_refused_with_the_reason_and_nothing_runs(self):
        def code(files):
            files["policy.json"] = pack._json({"form": "python", "source": "print(1)"})
            sha = pack._sha(files["policy.json"])
            self.manifest(files, lambda m: [f.update(sha256=sha) for f in m["files"] if f["name"] == "policy.json"])

        cases = {
            "missing_file": lambda f: f.pop("explain.json"),
            "unexpected_file": lambda f: f.update({"run.py": b"import os"}),
            "edited": lambda f: f.update({"certificate.json": f["certificate.json"].replace(b'"points": ', b'"points": 1')}),
            "version": lambda f: self.manifest(f, lambda m: m.update(level_sha256="0" * 64)),
            "format": lambda f: self.manifest(f, lambda m: m.update(schema="cyberstudio.challenge-pack/v9")),
            "code": code,
        }
        with mock.patch("cyberstudio.play.run.play", side_effect=AssertionError("a refused package was played")):
            for reason, edit in cases.items():
                out = pack.check(self.remake(self.fails["data"], edit))
                self.assertEqual((out["state"], out["ok"], out["reason"], out["simulations"]), ("refused", False, reason, 0), out["say"])
                self.assertIn("Nothing was run", out["say"])
            for reason, data in (("not_a_package", b"hello"), ("too_large", b"0" * (pack.MAX_BYTES + 1))):
                out = pack.check(data)
                self.assertEqual((out["state"], out["reason"]), ("refused", reason), out["say"])
        with self.assertRaises(pack.Refused):
            pack.from_base64("!!")

    def test_a_package_that_states_another_result_differs_when_it_is_played_again(self):
        lie = {"lifted": True, "carried": True, "placed": True, "ok": True}
        out = pack.check(self.remake(self.fails["data"], lambda f: self.manifest(f, lambda m: m["claims"].update(verdict=lie))))
        self.assertEqual((out["state"], out["ok"], out["reason"], out["simulations"]), ("differs", False, "not_reproduced", 63))
        self.assertIn("Not reproduced", out["say"])
        self.assertIn("The software is the same on both sides", out["say"])

    def test_without_the_two_packages_a_package_is_read_and_says_what_to_install(self):
        missing = (False, f"Physics levels need numpy and mujoco, which are not installed. Install with: {INSTALL_HINT}")
        with mock.patch("cyberstudio.play.pack.physics_ready", return_value=missing):
            out = pack.check(self.passes["data"])
        self.assertEqual((out["state"], out["ok"], out["reason"], out["simulations"]), ("not_checked", None, "physics_missing", 0))
        self.assertIn(INSTALL_HINT, out["say"])

    def test_another_simulator_release_is_named_with_the_command_that_installs_the_same_one(self):
        made = json.loads(zipfile.ZipFile(io.BytesIO(self.passes["data"])).read("manifest.json"))["made_with"]["mujoco"]
        self.assertEqual((software.here(), software.recorded_with(self.level.id), software.other_release()), (made, made, None))
        self.assertTrue(software.pin("4.0.0").endswith("-m pip install mujoco==4.0.0"))
        # The physics extra installs the release that recorded the shipped runs, where the Python can run it.
        self.assertIn(f"\"mujoco=={made}; python_version >= '3.11'\"", (_env.ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        # A package made with another release that states another result: the difference is put on the release.
        lie = {"lifted": True, "carried": True, "placed": True, "ok": True}
        other = self.remake(self.fails["data"], lambda f: self.manifest(f, lambda m: (m["claims"].update(verdict=lie), m["made_with"].update(mujoco="4.0.0"))))
        out = pack.check(other)
        self.assertEqual((out["state"], out["reason"], out["software_differs"]), ("differs", "software", ["mujoco"]))
        self.assertIn(f"mujoco 4.0.0 there, {made} here", out["say"])
        self.assertIn("-m pip install mujoco==4.0.0`", out["say"])
        # A release that cannot read the model of the level: no verdict, the reason, and what to install.
        broken = PlayError("The policy failed during a rollout: ValueError: XML Error: Schema violation: unrecognized attribute: 'input'")
        with mock.patch.object(software, "here", return_value="3.3.7"), mock.patch.object(attempts, "scored", side_effect=broken):
            out = pack.check(self.passes["data"])
            warn = doctor._physics_check()
            hint = software.other_release()["say"]
        self.assertEqual((out["state"], out["ok"], out["reason"], out["simulations"]), ("not_checked", None, "software", 0))
        for part in ("could not be checked here", "unrecognized attribute", f"MuJoCo 3.3.7 and the package was made with MuJoCo {made}", f"-m pip install mujoco=={made}`", "Nothing in the package was executed"):
            self.assertIn(part, out["say"])
        self.assertEqual(out["steps"][-1]["ok"], None)
        self.assertEqual(warn["status"], "warn")
        self.assertIn(f"recorded with MuJoCo {made}", warn["detail"])
        self.assertIn(f"mujoco=={made}", warn["hint"] + hint)
        # The same release and it still does not play: said as about this machine, and still not a verdict.
        with mock.patch.object(attempts, "scored", side_effect=broken):
            out = pack.check(self.passes["data"])
        self.assertEqual((out["state"], out["ok"], out["reason"]), ("not_checked", None, "not_played"))
        self.assertIn("not about the release", out["say"])

    def test_the_command_line_writes_a_package_and_verifies_it(self):
        where = Path(tempfile.mkdtemp(prefix="cyberstudio-pack-"))
        made = _env.cli("play", "pack", "reference", "--challenge", GOAL, "--out", str(where))
        self.assertEqual(made.returncode, 0, made.stderr)
        self.assertEqual(claims_sent(made.stdout), [])
        self.assertIn("sent nowhere", made.stdout)
        file = where / self.fails["name"]
        self.assertTrue(file.is_file(), made.stdout)
        ok = _env.cli("verify", str(file))
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        self.assertIn("The package reproduces on this machine", ok.stdout)
        self.assertIn(f"/try?c={challenge.resolve(GOAL)['ref']}&run={self.fails['manifest']['run']}", " ".join(ok.stdout.split()))
        read = _env.cli("verify", str(file), "--no-run")
        self.assertEqual(read.returncode, 0, read.stdout + read.stderr)
        self.assertIn("Nothing was played again", read.stdout)
        file.write_bytes(self.remake(file.read_bytes(), lambda f: f.pop("policy.json")))
        bad = _env.cli("verify", str(file))
        self.assertNotEqual(bad.returncode, 0, bad.stdout)
        self.assertIn("policy.json is missing", bad.stdout + bad.stderr)

    def test_an_agent_exports_a_package_and_checks_one_and_says_exported(self):
        made = mcp_server.execute_tool("pack_physics_challenge", {"challenge": GOAL, "run": "random-search"})
        self.assertTrue(made["file"].endswith(self.passes["name"]) and Path(made["file"]).is_file())
        self.assertEqual(claims_sent(made["say"] + " " + made["note"]), [])
        got = mcp_server.execute_tool("check_physics_challenge", {"file": made["file"]}, workspace_url="http://127.0.0.1:9")
        self.assertEqual((got["state"], got["simulations"]), ("reproduced", 63))
        self.assertTrue(got["watch"].startswith("http://127.0.0.1:9/try?c="))
        self.assertEqual(mcp_server.execute_tool("check_physics_challenge", {"file": made["file"], "rerun": False})["state"], "not_checked")
        with self.assertRaisesRegex(PlayError, r"\.challenge\.zip"):
            mcp_server.execute_tool("check_physics_challenge", {"file": "/etc/hosts"})

    @unittest.skipUnless(LONG_FORM.is_file(), "the long form of the README is not in this copy")
    def test_the_packages_the_readme_names_are_the_ones_this_copy_writes(self):
        text = shortest_path()
        for got in (self.fails, self.passes):
            self.assertIn(f"cyberstudio verify {got['name']}", text)


class VocabTests(unittest.TestCase):
    """One set of words for what a result rests on and for what a button does."""

    def test_the_pages_load_the_words_this_module_holds(self):
        self.assertEqual((WEB_ROOT / "assets" / "vocab.js").read_text(encoding="utf-8"), vocab.javascript(), "run `python -m cyberstudio.vocab`")
        for page in ("index.html", "play.html"):
            self.assertIn("assets/vocab.js", (WEB_ROOT / page).read_text(encoding="utf-8"), page)
        # Try loads its dependencies in order when the user opens the tab.
        trial = (WEB_ROOT / "try.html").read_text(encoding="utf-8")
        self.assertIn('src="/assets/physics-desk.js"', trial)
        desk = (WEB_ROOT / "assets" / "physics-desk.js").read_text(encoding="utf-8")
        dependencies = re.search(r"for\s*\(const file of \[([^]]+)\]", desk)
        self.assertIsNotNone(dependencies)
        scripts = re.findall(r"'([^']+)'", dependencies.group(1))
        self.assertIn("vocab", scripts)
        self.assertIn("physics-try", scripts)
        self.assertLess(scripts.index("vocab"), scripts.index("physics-try"))
        self.assertIn("script.src='/assets/'+file+'.js'", desk)
        self.assertIn("Vocab.label(", (WEB_ROOT / "assets" / "physics-try.js").read_text(encoding="utf-8"))

    def test_five_kinds_of_evidence_and_every_level_is_filed_under_one(self):
        self.assertEqual(list(vocab.EVIDENCE), ["keyframes", "practice", "recorded", "computed", "real"])
        self.assertEqual(set(vocab.LEVELS), set(skillpack.EVIDENCE_LEVELS))
        self.assertTrue(set(vocab.LEVELS.values()) <= set(vocab.EVIDENCE))
        self.assertEqual((vocab.kind_of("surrogate"), vocab.kind_of("physics_rollout"), vocab.kind_of("real_hardware")), ("practice", "recorded", "real"))
        self.assertEqual(vocab.label("computed", "THIS MACHINE"), "SIMULATED JUST NOW \u00b7 THIS MACHINE")
        self.assertEqual(len({k["label"] for k in vocab.EVIDENCE.values()}), 5)

    def test_a_file_written_here_is_exported_and_no_word_says_it_was_sent(self):
        self.assertFalse({"send", "submit"} & set(vocab.VERBS))
        self.assertEqual((vocab.VERBS["keep"]["label"], vocab.VERBS["back"]["label"], vocab.VERBS["again"]["label"]), ("Keep the new version", "Go back one version", "Try again"))
        self.assertEqual(vocab.REAL_TEST["label"], "Export real-robot test package")
        tools = {t["name"]: t for t in mcp_server.TOOLS_SCHEMA}
        self.assertIn("export_real_eval", tools)
        self.assertNotIn("submit_real_eval", tools)
        said = [vocab.REAL_TEST["say"], *[v["say"] for v in vocab.VERBS.values()],
                *[tools[name]["description"].replace("never 'sent' or 'submitted'", "").replace("never 'sent'", "") for name in ("export_real_eval", "pack_physics_challenge")]]
        for text in said:
            self.assertEqual(claims_sent(text), [], text)
        # The workspace names the entry once, and no button there says submit or send for it.
        page = (WEB_ROOT / "index.html").read_text(encoding="utf-8")
        self.assertIn("Export real-robot test package", page)
        self.assertNotRegex(page, r"(?i)submit (to )?real|real[- ]eval(uation)? ticket|send to (the )?(real|lab)")


@unittest.skipUnless(LONG_FORM.is_file(), "the long form of the README is not in this copy")
class ReadmeTests(unittest.TestCase):
    """The shortest path in the long form of the README: every command is one this version has, on the challenge all three ways share."""

    def test_every_command_of_the_shortest_path_is_one_this_version_reads(self):
        text = shortest_path()
        lines = [ln.split("  #", 1)[0].strip() for block in re.findall(r"```bash\n(.*?)```", text, re.S) for ln in block.splitlines()]
        commands = [ln for ln in lines if ln.startswith("cyberstudio ")]
        self.assertGreaterEqual(len(commands), 8, commands)
        parser = cli.build_parser()
        for line in commands:
            try:
                parser.parse_args(shlex.split(line)[1:])
            except SystemExit:
                self.fail(f"the long form of the README names a command this version does not read: {line}")
        self.assertIn('pip install "./CyberAgent[physics]"', text)
        self.assertRegex((_env.ROOT / "pyproject.toml").read_text(encoding="utf-8"), r"(?m)^physics\s*=\s*\[")

    def test_the_web_the_local_app_and_the_agent_open_the_same_challenge(self):
        text = shortest_path()
        found = challenge.resolve(GOAL)
        self.assertEqual((found["pair"]["first"], found["pair"]["other"]), ("reference", "random-search"))
        for words in (f"/CyberStudio/try/?c={GOAL}", f"127.0.0.1:8791/try?c={GOAL}", f"--challenge {GOAL}", f"improve {GOAL} with a budget of 300 simulations"):
            self.assertIn(words, text)
        asked = intent.parse(f"improve {GOAL} with a budget of 300 simulations, then tell me how it ended.")
        self.assertEqual(asked["intent"], "improve")
        whole = LONG_FORM.read_text(encoding="utf-8")
        self.assertIn(f"an MCP server with {len(mcp_server.TOOLS_SCHEMA)} tools", whole)
        self.assertIn(f"The {len(mcp_server.TOOLS_SCHEMA)} MCP tools", whole)


if __name__ == "__main__":
    unittest.main()
