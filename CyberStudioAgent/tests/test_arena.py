import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _env
from cyberstudio import arena
from cyberstudio.arena import ArenaError
from cyberstudio.engine import CYBERHUB_SKILLS, POLICY_ORDER
from cyberstudio.workspace import PhysicalWorkspace

UNITS = list(POLICY_ORDER) + ["chain"]


def far_from(skill_id):
    """Settings far from the ones the skill package publishes."""
    return [round((t + 0.5) % 1.0, 4) for t in CYBERHUB_SKILLS[skill_id]["target_params"]]


class ArenaCase(unittest.TestCase):
    """Each test gets an empty local board, so only the bundled baselines are listed at the start."""

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix="cyberstudio-arena-"))
        self.addCleanup(shutil.rmtree, self.home, ignore_errors=True)
        patcher = mock.patch.object(arena, "HOME", self.home)
        patcher.start()
        self.addCleanup(patcher.stop)

    def drop(self, doc, name="handmade.json"):
        folder = arena.local_entries_dir()
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_text(json.dumps(doc), encoding="utf-8")


class SeasonTests(ArenaCase):
    def test_season_opens_every_policy_and_the_chain(self):
        season = arena.load_season()
        self.assertEqual(season["open_units"], UNITS)
        self.assertEqual(season["status"], "skeleton")
        units = arena.units()
        self.assertEqual([u["id"] for u in units], UNITS)
        self.assertEqual(len(units[-1]["stages"]), 12)
        self.assertEqual(units[0]["starts_from"], "the demonstrated start")
        self.assertIn("cut-tape", units[1]["starts_from"])

    def test_unknown_season_and_unit_are_refused(self):
        for bad in ("s9", "../s0", ""):
            with self.assertRaises(ArenaError):
                arena.load_season(bad)
        with self.assertRaises(ArenaError):
            arena.board(unit="no-such-unit")

    def test_every_rule_and_limit_is_one_plain_text(self):
        for item in arena.RULES:
            self.assertEqual(sorted(item), ["id", "text"])
        for item in arena.RULES + arena.LIMITS:
            self.assertTrue(all(isinstance(v, str) and v for v in item.values()) and item["text"])
        self.assertIn("no ranking weight", arena.LIMITS[0]["text"])

    def test_bundled_baselines_all_load_and_are_scored_here(self):
        board = arena.board()
        self.assertEqual(board["rejected"], [])
        self.assertEqual(board["entries"], 32)
        for unit in UNITS:
            rows = board["boards"]["surrogate"][unit]
            self.assertEqual(len(rows), 4, unit)
            self.assertTrue(all(r["baseline"] and r["rerun"] for r in rows), unit)
            self.assertEqual([r["rank"] for r in rows], [1, 2, 3, 4])
            self.assertTrue(rows[0]["tied_with_leader"])
            self.assertEqual(rows[-1]["success_rate_pct"], 0.0, unit)
            self.assertEqual(board["boards"]["policy_evaluation"][unit], [])
        chain = board["boards"]["surrogate"]["chain"][0]
        self.assertEqual(chain["trials"], 512)
        self.assertIn("fixed_start", chain)

    def test_bundled_baselines_state_no_score_of_their_own(self):
        for path in (arena.SEASONS_ROOT / "s0" / "entries").glob("*.json"):
            self.assertNotIn("score", json.loads(path.read_text(encoding="utf-8")), path.name)


class ScoringTests(ArenaCase):
    def test_same_settings_always_get_the_same_trials(self):
        params = far_from("open-box")
        first = arena.make_entry("open-box", params=params, author="a")
        arena._SCORE_CACHE.clear()
        second = arena.make_entry("open-box", params=params, author="b", agent={"model": "another"})
        self.assertEqual(first["entry_id"], second["entry_id"])
        self.assertEqual(first["score"], second["score"])
        other = arena.make_entry("open-box", params=[min(1.0, p + 0.01) for p in params])
        self.assertNotEqual(other["entry_id"], first["entry_id"])

    def test_a_score_written_in_the_entry_is_never_used(self):
        entry = arena.make_entry("cut-tape", params=far_from("cut-tape"), author="eve")
        real = entry["score"]["success_rate_pct"]
        self.assertLess(real, 50.0)
        entry["score"] = {"success_rate_pct": 100.0, "successes": 1536, "trials": 1536}
        self.drop(entry)
        rows = arena.board(unit="cut-tape")["boards"]["surrogate"]["cut-tape"]
        row = next(r for r in rows if r["author"] == "eve")
        self.assertEqual(row["success_rate_pct"], real)
        self.assertTrue(row["stated_score_differs"])
        self.assertGreater(row["rank"], 1)
        check = arena.verify_entry(entry)
        self.assertFalse(check["ok"])
        self.assertIn("score.success_rate_pct", check["differs"])

    def test_bad_settings_are_refused(self):
        good = far_from("cut-tape")
        for params in (good[:5], good + [0.5], [1.5] + good[1:], [float("nan")] + good[1:], [True] + good[1:], "0.5", None):
            with self.assertRaises(ArenaError, msg=repr(params)):
                arena.make_entry("cut-tape", params=params)
        with self.assertRaises(ArenaError):
            arena.make_entry("no-such-unit", params=good)
        with self.assertRaises(ArenaError):
            arena.make_entry("chain", policies={sid: good for sid in POLICY_ORDER[:-1]})
        with self.assertRaises(ArenaError):
            arena.evaluate({"schema": arena.ENTRY_SCHEMA, "unit": "cut-tape", "evidence": "real_hardware", "params": good})

    def test_identical_settings_are_listed_once_whoever_submits(self):
        params = far_from("glue-base")
        placed = arena.add_entry(arena.make_entry("glue-base", params=params, author="alice", agent={"model": "model-x"}))
        self.assertEqual((placed["of"], placed["author"]), (5, "alice"))
        with self.assertRaises(ArenaError) as ctx:
            arena.add_entry(arena.make_entry("glue-base", params=params, author="bob"))
        self.assertIn("alice", str(ctx.exception))
        reference = json.loads((arena.SEASONS_ROOT / "s0" / "entries" / "glue-base-reference.json").read_text(encoding="utf-8"))
        with self.assertRaises(ArenaError):
            arena.add_entry(arena.make_entry("glue-base", params=reference["params"], author="carol"))
        board = arena.board()
        self.assertEqual(board["entries"], 33)
        self.assertIn("model-x", [m["name"] for m in board["by_model"]])
        self.assertIn("alice", [a["name"] for a in board["by_author"]])

    def test_a_copied_entry_file_is_refused_not_listed_twice(self):
        entry = arena.make_entry("tidy-up", params=far_from("tidy-up"), author="alice")
        self.drop(entry, "a.json")
        self.drop(dict(entry, author={"name": "mallory"}), "b.json")
        self.drop({"schema": "something-else"}, "c.json")
        board = arena.board(unit="tidy-up")
        self.assertEqual(len(board["boards"]["surrogate"]["tidy-up"]), 5)
        self.assertEqual(sorted(r["file"] for r in board["rejected"]), ["b.json", "c.json"])

    def test_rows_carry_noise_and_ties(self):
        rows = arena.board(unit="chain")["boards"]["surrogate"]["chain"]
        self.assertTrue(all(r["noise_pp"] > 0 for r in rows))
        self.assertTrue(rows[1]["tied_with_leader"])
        self.assertFalse(rows[-1]["tied_with_leader"])

    def test_attribution_is_declared_and_cut_to_size(self):
        entry = arena.make_entry("lift-box", params=far_from("lift-box"), author="  A\x00lice\n" + "x" * 200, agent={"model": "m" * 300, "client": "c"})
        self.assertLessEqual(len(entry["author"]["name"]), 60)
        self.assertNotRegex(entry["author"]["name"], r"[\x00-\x1f]")
        self.assertIs(entry["author"]["declared"], True)
        self.assertEqual(len(entry["agent"]["model"]), 80)
        self.assertIs(entry["agent"]["declared"], True)
        self.assertEqual(arena.make_entry("lift-box", params=far_from("lift-box"))["author"]["name"], "anonymous")


class PhysicsEntryTests(ArenaCase):
    def test_physics_entry_goes_on_its_own_board_and_is_marked_not_rerun(self):
        entry = arena.make_entry("cut-tape", physics_log=_env.EVAL_LOG, checkpoint="model_3000.pt", author="lab")
        self.assertEqual(entry["evidence"], "policy_evaluation")
        self.assertEqual((entry["score"]["success_rate_pct"], entry["score"]["successes"], entry["score"]["trials"]), (97.8, 1001, 1024))
        self.assertIs(entry["score"]["rerun"], False)
        placed = arena.add_entry(entry)
        self.assertEqual((placed["evidence"], placed["rank"], placed["of"]), ("policy_evaluation", 1, 1))
        self.assertIn("does not repeat that run", placed["note"])
        board = arena.board(unit="cut-tape")
        self.assertEqual(len(board["boards"]["policy_evaluation"]["cut-tape"]), 1)
        self.assertEqual(len(board["boards"]["surrogate"]["cut-tape"]), 4)
        check = arena.verify_entry(entry)
        self.assertTrue(check["ok"], check)
        self.assertIs(check["rerun"], False)

    def test_physics_entry_needs_a_checkpoint_a_log_and_a_physics_task(self):
        with self.assertRaises(ArenaError):
            arena.make_entry("cut-tape", physics_log=_env.EVAL_LOG)
        with self.assertRaises(ArenaError):
            arena.make_entry("cut-tape", physics_log="training step 100", checkpoint="m.pt")
        with self.assertRaises(ArenaError):
            arena.make_entry("cut-tape", physics_log="x" * (arena.MAX_LOG_BYTES + 1), checkpoint="m.pt")
        with self.assertRaises(ArenaError):
            arena.make_entry("glue-base", physics_log=_env.EVAL_LOG, checkpoint="m.pt")

    def test_no_physics_entry_for_the_full_chain(self):
        with self.assertRaises(ArenaError) as ctx:
            arena.make_entry("chain", physics_log=_env.EVAL_LOG, checkpoint="m.pt")
        self.assertIn("12 stages", str(ctx.exception))


class VerifyTests(ArenaCase):
    def setUp(self):
        super().setUp()
        self.entry = arena.make_entry("pour-parts", params=far_from("pour-parts"), author="alice")

    def test_untouched_entry_verifies(self):
        out = arena.verify_entry(self.entry)
        self.assertTrue(out["ok"], out)
        self.assertTrue(out["same_environment"])
        self.assertIs(out["attribution_checked"], False)

    def test_edited_score_or_settings_are_detected(self):
        edited = copy.deepcopy(self.entry)
        edited["score"]["successes"] += 1
        self.assertIn("score.successes", arena.verify_entry(edited)["differs"])
        edited = copy.deepcopy(self.entry)
        edited["params"][0] = round(edited["params"][0] + 0.2, 4) % 1.0
        out = arena.verify_entry(edited)
        self.assertFalse(out["ok"])
        self.assertIn("entry_id", out["differs"])

    def test_other_documents_are_refused(self):
        self.assertFalse(arena.verify_entry({"schema": "cyberstudio.cert/v1"})["ok"])
        self.assertFalse(arena.verify_entry(dict(self.entry, unit="no-such-unit"))["ok"])
        with self.assertRaises(ArenaError):
            arena.add_entry({"schema": "cyberstudio.cert/v1"})


class BodyEntryTests(ArenaCase):
    def test_a_body_enters_what_it_practiced(self):
        ws = PhysicalWorkspace("arenabody")
        ws.ensure_initialized()
        with self.assertRaises(ArenaError):
            arena.submit_from_body(ws, "chain")
        with self.assertRaises(ArenaError):
            arena.submit_from_body(ws, "no-such-unit")
        ws.practice("cut-tape", seed=3)
        placed = arena.submit_from_body(ws, "cut-tape", author="alice", agent={"via": "mcp", "client": "some-client", "model": "model-x"})
        self.assertEqual((placed["unit"], placed["evidence"], placed["of"]), ("cut-tape", "surrogate", 5))
        self.assertEqual((placed["agent"]["client"], placed["agent"]["model"]), ("some-client", "model-x"))
        self.assertTrue(Path(placed["file"]).is_file())
        self.assertIn("no ranking weight", placed["note"])
        self.assertIn(f"Arena entry `{placed['entry_id']}`", ws.read_file("MEMORY.md"))
        with self.assertRaises(ArenaError):
            arena.submit_from_body(ws, "cut-tape", author="bob")

    def test_the_chain_is_entered_with_all_seven_policies(self):
        ws = PhysicalWorkspace("arenachain")
        ws.ensure_initialized()
        ws.practice(seed=5)
        placed = arena.submit_from_body(ws, "chain", author="alice")
        self.assertEqual((placed["unit"], placed["of"], placed["score"]["trials"]), ("chain", 5, 512))
        stored = json.loads(Path(placed["file"]).read_text(encoding="utf-8"))
        self.assertEqual(sorted(stored["policies"]), sorted(POLICY_ORDER))
        self.assertTrue(arena.verify_entry(stored)["ok"])


class ArenaCliTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="cyberstudio-arena-cli-"))
        cls.addClassCleanup(shutil.rmtree, cls.home, ignore_errors=True)

    def run_cli(self, *args, **extra):
        return _env.cli("arena", *args, home=self.home, **extra)

    def test_rules_and_board_print(self):
        rules = self.run_cli("rules")
        self.assertEqual(rules.returncode, 0, rules.stderr)
        self.assertIn("The environment scores, not the submitter", rules.stdout)
        self.assertIn("Known limits", rules.stdout)
        board = self.run_cli("board", "--unit", "chain", "--json")
        self.assertEqual(board.returncode, 0, board.stderr)
        doc = json.loads(board.stdout)
        self.assertEqual(list(doc["boards"]["surrogate"]), ["chain"])
        self.assertEqual(self.run_cli("board", "--unit", "nope").returncode, 1)

    def test_submit_then_verify_in_other_processes(self):
        self.assertEqual(self.run_cli("submit", "--unit", "open-box", "--body", "clibody").returncode, 1)
        practice = _env.cli("practice", "--skill", "open-box", "--seed", "12", "--body", "clibody", "--json", home=self.home)
        self.assertEqual(practice.returncode, 0, practice.stderr)
        first = self.run_cli("submit", "--unit", "open-box", "--body", "clibody", "--author", "alice", "--agent-model", "model-x", PYTHONHASHSEED="1")
        self.assertEqual(first.returncode, 0, first.stderr)
        placed = json.loads(first.stdout)
        self.assertEqual((placed["author"], placed["agent"]["model"], placed["agent"]["via"]), ("alice", "model-x", "cli"))
        again = self.run_cli("submit", "--unit", "open-box", "--body", "clibody", "--author", "bob")
        self.assertEqual(again.returncode, 1)
        self.assertIn("listed once", again.stderr)
        self.assertEqual(self.run_cli("verify", placed["file"], PYTHONHASHSEED="2").returncode, 0)
        edited = json.loads(Path(placed["file"]).read_text(encoding="utf-8"))
        edited["score"]["success_rate_pct"] = 100.0 if edited["score"]["success_rate_pct"] != 100.0 else 99.0
        bad = self.home / "edited_entry.json"
        bad.write_text(json.dumps(edited), encoding="utf-8")
        self.assertEqual(self.run_cli("verify", str(bad)).returncode, 1)
        self.assertEqual(self.run_cli("add", str(bad)).returncode, 1)
        self.assertEqual(self.run_cli("verify").returncode, 2)


if __name__ == "__main__":
    unittest.main()
