"""The physics level: its files, policies written as data and, where numpy and mujoco are installed, the rollouts, the certificates and the board."""

import copy
import json
import re
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import _env
from cyberstudio import mcp_server, skillpack
from cyberstudio.paths import WEB_ROOT
from cyberstudio.play import board, run
from cyberstudio.play import policy as policies
from cyberstudio.play.level import EVIDENCE, INSTALL_HINT, PlayError, list_levels, load_level, physics_ready

PHYSICS = physics_ready()[0]
NEEDS = "the physics level needs numpy and mujoco"


class LevelTests(unittest.TestCase):
    """What holds on any Python: the standard library is enough to read the level and to check a policy."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()

    def test_the_level_describes_itself(self):
        self.assertEqual(list_levels(), ["pinch"])
        self.assertEqual(self.level.problems(), [])
        s = self.level.summary()
        score, control = s["score"], self.level.doc["control"]
        self.assertEqual((s["evidence"], EVIDENCE in skillpack.EVIDENCE_LEVELS), ("physics_rollout", True))
        self.assertEqual(score["of"], len(score["pad_friction"]) * len(score["starts_mm"]))
        self.assertEqual((s["observation"]["size"], s["action"]["size"]), (18, len(control["joints"])))
        self.assertEqual(sum(len(e["index"]) for e in s["observation"]["entries"]), 18)
        self.assertEqual(s["timeline"]["steps"], control["steps"] + control["settle_steps"])
        self.assertRegex(s["level_sha256"], r"^[0-9a-f]{64}$")
        self.assertIn(s["model_pad_friction"], score["pad_friction"])
        for scored in (s["baseline"], *self.level.doc["examples"]):
            self.assertEqual(sum(map(sum, scored["grid"])), scored["points"])
            self.assertEqual([sum(row) for row in scored["grid"]], scored["by_friction"])
        self.assertIn("Simulation only", s["limits"][0])
        self.assertNotIn("/Users/", json.dumps(self.level.doc))
        with self.assertRaises(PlayError):
            load_level("no-such-level")

    def test_a_policy_written_as_data_is_checked_and_never_run(self):
        joints = self.level.doc["control"]["joints"]
        by_name = run.normalize(self.level, {"kind": "schedule", "note": "mine", "knots": [{"step": 120, "action": {"wrist_tx": 0.5}}, {"step": 10, "action": {}}]})
        as_list = run.normalize(self.level, {"kind": "schedule", "knots": [{"step": 10, "action": [0] * len(joints)}, {"step": 120, "action": [0.5] + [0] * (len(joints) - 1)}]})
        self.assertEqual([k["step"] for k in by_name["knots"]], [10, 120])
        self.assertEqual(by_name["knots"][1]["action"][joints.index("wrist_tx")], 0.5)
        self.assertEqual(policies.sha256(by_name), policies.sha256(as_list))   # the note and the way it was written change nothing
        self.assertEqual(run.normalize(self.level, {"kind": "linear"})["bias"], [0.0] * len(joints))
        steps = self.level.doc["timeline"]["steps"]
        for bad in (None, [], {"kind": "python"}, {"kind": "schedule", "knots": []}, {"schema": "other/v1", "kind": "linear"},
                    {"kind": "schedule", "knots": [{"step": steps, "action": {}}]},
                    {"kind": "schedule", "knots": [{"step": 1, "action": {"elbow": 1}}]},
                    {"kind": "schedule", "knots": [{"step": 1, "action": {"wrist_tx": float("nan")}}]},
                    {"kind": "schedule", "knots": [{"step": 1, "action": {}}, {"step": 1, "action": {}}]},
                    {"kind": "schedule", "knots": [{"step": i, "action": {}} for i in range(policies.MAX_KNOTS + 1)]},
                    {"kind": "mlp", "layers": [{"weights": [[0.0] * 18], "bias": [0.0]}]},
                    {"kind": "sum", "parts": [{"kind": "sum", "parts": [{"kind": "linear"}]}]}):
            with self.assertRaises(PlayError, msg=str(bad)[:80]):
                run.normalize(self.level, bad)

    def test_what_ships_with_the_level_belongs_to_it(self):
        entries = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (self.level.dir / "entries").glob("*.json")}
        self.assertEqual(sorted(entries), ["random-search", "reference"])
        for name, entry in entries.items():
            self.assertEqual((entry["schema"], entry["level"]), (board.ENTRY_SCHEMA, "pinch"), name)
            self.assertNotIn("score", entry, name)   # a bundled entry states no score: the board plays it
            run.normalize(self.level, entry["policy"])
        grids = {"reference": self.level.doc["baseline"]["grid"]}
        for example in self.level.doc["examples"]:
            self.assertIn(Path(example["entry"]).stem, entries)
            grids[example["id"]] = example["grid"]
        self.assertEqual(run.policy_of(self.level, "reference"), None)
        self.assertEqual(run.policy_of(self.level, "random-search"), entries["random-search"]["policy"])
        for name in ("../level", "0123456789ab", "nope"):
            with self.assertRaises(PlayError):
                run.policy_of(self.level, name)
        # the rollouts the static copy shows are the cells the level says they are
        kept = json.loads((WEB_ROOT / "assets" / "play" / "pinch.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(kept["replays"]), 2)
        steps = self.level.doc["timeline"]["steps"]
        for item in kept["replays"]:
            doc = json.loads((WEB_ROOT / "assets" / "play" / item["file"]).read_text(encoding="utf-8"))
            self.assertEqual((doc["schema"], doc["level"], doc["steps"]), (run.REPLAY_SCHEMA, "pinch", steps), item["file"])
            self.assertEqual(doc["pad_friction"], self.level.doc["score"]["pad_friction"][item["rung"]])
            self.assertEqual(bool(doc["cell"]["ok"]), bool(grids[item["run"]][item["rung"]][item["start"]]), item["file"])
            self.assertEqual(len(doc["pose"]), steps * doc["bodies"] * 7)

    def test_without_the_two_packages_the_level_is_described_and_a_run_says_what_to_install(self):
        missing = (False, f"Physics levels need numpy and mujoco, which are not installed. Install with: {INSTALL_HINT}")
        with mock.patch("cyberstudio.play.level.physics_ready", return_value=missing):
            told = mcp_server.execute_tool("get_physics_level", {})
            self.assertEqual((told["physics_available"], told["score"]["of"]), (False, 63))
            self.assertIn(INSTALL_HINT, told["physics_missing"])
            for tool in ("run_physics_policy", "search_physics_policy", "get_physics_board", "submit_physics_policy"):
                with self.assertRaisesRegex(RuntimeError, re.escape(INSTALL_HINT), msg=tool):
                    mcp_server.execute_tool(tool, {"policy": {"kind": "linear"}})

    def test_the_agent_is_told_the_evidence_of_the_level(self):
        self.assertIn("physics_rollout", mcp_server.INSTRUCTIONS)
        names = [t["name"] for t in mcp_server.TOOLS_SCHEMA]
        for tool in ("get_physics_level", "run_physics_policy", "search_physics_policy", "get_physics_board", "submit_physics_policy"):
            self.assertIn(tool, names)
        self.assertNotIn("code", json.dumps(next(t for t in mcp_server.TOOLS_SCHEMA if t["name"] == "run_physics_policy")["inputSchema"]))


class ScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="cyberstudio-play-"))
        cls.base = f"http://127.0.0.1:{_env.free_port()}"
        cls.proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--port", cls.base.rsplit(":", 1)[1]],
                                    cwd=_env.ROOT, env=_env.child_env(cls.home), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _env.wait_http(cls.base + "/api/meta")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)

    def test_the_screen_and_the_level_are_served(self):
        with urllib.request.urlopen(self.base + "/play", timeout=20) as res:
            self.assertIn(b"CyberStudio \xc2\xb7 CyberPhysics \xc2\xb7 Play", res.read())
        status, level = _env.http_json(self.base + "/api/play/level")
        self.assertEqual((status, level["id"], level["physics_available"], level["runs"]), (200, "pinch", PHYSICS, []))
        self.assertEqual([e["id"] for e in level["examples"]], ["random-search"])
        status, out = _env.http_json(self.base + "/api/play/replay?run=nope")
        self.assertEqual(status, 400 if PHYSICS else 503, out)
        status, out = _env.http_json(self.base + "/api/play/no-such-address")
        self.assertEqual(status, 404, out)

    @unittest.skipIf(PHYSICS, "numpy and mujoco are installed here")
    def test_without_the_two_packages_a_run_is_refused_with_what_to_install(self):
        status, out = _env.http_json(self.base + "/api/play/run", {"policy": {"kind": "linear"}})
        self.assertEqual((status, out["physics_missing"]), (503, True))
        self.assertIn(INSTALL_HINT, out["error"])
        status, shown = _env.http_json(self.base + "/api/play/board")
        self.assertEqual((status, shown["physics_available"], shown["rows"]), (200, False, []))

    @unittest.skipUnless(PHYSICS, NEEDS)
    def test_the_screen_scores_a_policy_and_replays_one_cell_of_it(self):
        level = load_level()
        status, out = _env.http_json(self.base + "/api/play/run", {"policy": level.doc["starter"]["policy"]})
        self.assertEqual((status, out["score"]["points"]), (200, level.doc["starter"]["points"]), out)
        self.assertEqual(Path(out["file"]).resolve(), (self.home / "play" / "pinch" / "runs" / f"{out['run']}.json").resolve())
        self.assertTrue(Path(out["file"]).is_file())
        status, cell = _env.http_json(self.base + f"/api/play/replay?run={out['run']}&rung=0&start=0")
        self.assertEqual((status, cell["schema"], bool(cell["cell"]["ok"])), (200, run.REPLAY_SCHEMA, bool(out["score"]["grid"][0][0])))
        status, kept = _env.http_json(self.base + f"/api/play/policy?run={out['run']}")
        self.assertEqual((status, kept["policy"]["kind"]), (200, "schedule"))
        status, bad = _env.http_json(self.base + "/api/play/run", {"policy": {"kind": "python", "source": "import os"}})
        self.assertEqual(status, 400, bad)
        self.assertIn("Unknown policy kind", bad["error"])
        status, level_now = _env.http_json(self.base + "/api/play/level")
        self.assertEqual([r["run"] for r in level_now["runs"]], [out["run"]])


@unittest.skipUnless(PHYSICS, NEEDS)
class RolloutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.starter = cls.level.doc["starter"]
        cls.got = run.play(cls.level, cls.starter["policy"], agent={"via": "test", "model": "model-x"})

    def test_the_reference_alone_scores_what_the_level_says(self):
        score = run.evaluate(self.level)
        self.assertEqual(score["grid"], self.level.doc["baseline"]["grid"])
        self.assertEqual(len(score["cells"]), score["of"])
        # every number a check judges is in the cell, so that a failed check can be read from it
        limits = self.level.doc["score"]["checks"]["placed"]
        for cell in score["cells"]:
            self.assertEqual(cell["placed"], cell["final_xy_mm"] <= limits["final_xy_max_m"] * 1000 + .05 and cell["final_speed_mm_s"] <= limits["final_speed_max_m_s"] * 1000 + .05, cell)

    def test_a_run_writes_a_certificate_and_an_edited_one_is_caught(self):
        cert = self.got["certificate"]
        self.assertEqual((self.got["score"]["points"], self.got["score"]["by_friction"]), (self.starter["points"], self.starter["by_friction"]))
        self.assertEqual(json.loads(Path(self.got["file"]).read_text(encoding="utf-8")), cert)
        self.assertEqual((cert["schema"], cert["evidence"], cert["level_sha256"]), (run.CERT_SCHEMA, "physics_rollout", self.level.fingerprint()))
        self.assertEqual((cert["agent"]["model"], cert["agent"]["declared"]), ("model-x", True))
        self.assertIn("mujoco", cert["made_with"])
        self.assertEqual(run.local_runs(self.level)[0]["run"], self.got["run"])
        edited = copy.deepcopy(cert)
        edited["score"]["points"] += 1
        out = run.verify_cert(edited)
        self.assertEqual((out["ok"], out["points"], out["edited_fields"]), (False, self.starter["points"], ["points"]))
        self.assertFalse(run.verify_cert({"schema": "cyberstudio.cert/v1"})["ok"])

    def test_the_command_line_scores_a_policy_and_verifies_its_certificate(self):
        home = Path(tempfile.mkdtemp(prefix="cyberstudio-play-cli-"))
        policy = home / "policy.json"
        policy.write_text(json.dumps(self.starter["policy"]), encoding="utf-8")
        ran = _env.cli("play", "run", str(policy), home=home)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        self.assertIn(f"{self.starter['points']} of 63", ran.stdout)
        self.assertIn("Simulation only", ran.stdout)
        cert = home / "play" / "pinch" / "runs" / f"{self.got['run']}.json"
        checked = _env.cli("verify", str(cert), home=home)
        self.assertEqual(checked.returncode, 0, checked.stdout + checked.stderr)
        changed = json.loads(cert.read_text(encoding="utf-8"))
        changed["score"]["grid"][0][0] = 1 - changed["score"]["grid"][0][0]
        cert.write_text(json.dumps(changed), encoding="utf-8")
        self.assertNotEqual(_env.cli("verify", str(cert), home=home).returncode, 0)
        self.assertEqual(sorted(p.name for p in home.iterdir()), ["play", "policy.json"])

    def test_a_policy_written_as_code_is_run_only_when_the_reader_trusts_it(self):
        path = Path(tempfile.mkdtemp(prefix="cyberstudio-play-code-")) / "policy.py"
        path.write_text("def policy(observation):\n    return [0.0] * 27\n", encoding="utf-8")
        got = run.play(self.level, python_file=str(path), save=False)
        self.assertEqual((got["score"]["points"], got["certificate"]["policy"]["form"]), (self.level.doc["baseline"]["points"], "python"))
        refused = run.verify_cert(got["certificate"])
        self.assertEqual((refused["ok"], refused["needs_trust"]), (False, True))
        self.assertTrue(run.verify_cert(got["certificate"], trust_code=True)["ok"])
        with self.assertRaises(PlayError):
            board.submit("pinch", got["certificate"]["policy"])

    def test_one_rollout_is_recorded_for_the_screen(self):
        ladder = self.level.doc["score"]["pad_friction"]
        doc = run.replay(self.level, None, start=0, pad_friction=ladder[3])
        self.assertEqual((doc["steps"], len(doc["pose"]), len(doc["force_n"])), (333, 333 * doc["bodies"] * 7, 6))
        self.assertEqual(bool(doc["cell"]["ok"]), bool(self.level.doc["baseline"]["grid"][3][0]))
        self.assertEqual(len(doc["object_error_mm"]), 333)
        with self.assertRaises(PlayError):
            run.replay(self.level, None, start=99)

    def test_the_board_plays_every_entry_again_and_lists_a_policy_once(self):
        placed = board.submit("pinch", self.starter["policy"], author="alice", agent={"via": "test", "model": "model-x"})
        spec = self.level.doc["score"]
        self.assertEqual((placed["of"], placed["author"], placed["score"]["trials"]), (3, "alice", spec["board"]["starts"] * len(spec["pad_friction"])))
        rows = board.board("pinch")["rows"]
        self.assertEqual(sorted(r["author"] for r in rows), ["CyberStudio", "CyberStudio", "alice"])
        self.assertTrue(all(r["rerun"] and r["evidence"] == "physics_rollout" for r in rows))
        self.assertEqual([r["rank"] for r in rows], [1, 2, 3])
        with self.assertRaisesRegex(PlayError, "already on the board"):
            board.submit("pinch", {**self.starter["policy"], "note": "the same policy with another note"}, author="bob")
        self.assertNotEqual(board.starts_for(self.level, placed["entry_id"]), board.starts_for(self.level, rows[0]["entry_id"] if rows[0]["entry_id"] != placed["entry_id"] else rows[1]["entry_id"]))

    def test_the_same_seed_finds_the_same_policy(self):
        first, again = (run.search(self.level, rollouts=90, seed=5) for _ in range(2))
        self.assertEqual(first["policy"], again["policy"])
        self.assertEqual((first["policy"]["kind"], first["rollouts"] <= 90), ("schedule", True))
        with self.assertRaises(PlayError):
            run.search(self.level, rollouts=10, start={"kind": "linear"})

    def test_an_agent_scores_a_policy_over_mcp_and_gets_no_body(self):
        home = Path(tempfile.mkdtemp(prefix="cyberstudio-play-mcp-"))
        code = ("import json\nfrom cyberstudio import mcp_server as m\nfrom cyberstudio.play.level import load_level\n"
                "out = m.execute_tool('run_physics_policy', {'policy': load_level().doc['starter']['policy'], 'agent_model': 'model-x'})\n"
                "print(json.dumps({k: out[k] for k in ('points', 'of', 'grid', 'evidence', 'reference_alone_points', 'certificate_file', 'watch')} | {'cells': len(out['cells'])}))")
        ran = subprocess.run([sys.executable, "-c", code], cwd=_env.ROOT, env=_env.child_env(home), capture_output=True, text=True, timeout=120)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        out = json.loads(ran.stdout)
        self.assertEqual((out["points"], out["of"], out["evidence"], out["reference_alone_points"]), (self.starter["points"], 63, "physics_rollout", self.level.doc["baseline"]["points"]))
        self.assertEqual(([len(row) for row in out["grid"]], out["cells"]), ([9] * 7, 63))
        self.assertIn(f"/play?run={self.got['run']}", out["watch"])
        self.assertEqual([p.name for p in home.iterdir()], ["play"])


if __name__ == "__main__":
    unittest.main()
