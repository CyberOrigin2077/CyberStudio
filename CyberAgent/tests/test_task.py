"""A task with a budget: one grant, a search inside it, and an exit that says exactly how it ended."""

import json
import os
import subprocess
import sys
import time
import unittest
from unittest import mock

import _env
from cyberstudio.play import attempts, challenge, task
from cyberstudio.play import goal_evidence as evidence
from cyberstudio.play import goal_solver as solver
from cyberstudio.play import run as play_run
from cyberstudio.play.level import PlayError, load_level

try:
    import mujoco  # noqa: F401
    import numpy  # noqa: F401
    PHYSICS = True
except ImportError:
    PHYSICS = False
try:
    import fcntl
except ImportError:
    fcntl = None

GOAL = "pinch-2-1"


def wait_for(level, tid, until, seconds=60.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        doc = task.get(level, tid)
        if until(doc):
            return doc
        time.sleep(0.05)
    raise AssertionError(f"task {tid} never got there: {task.get(level, tid)['progress']}")


class IndexTests(unittest.TestCase):
    """The index of attempts and the kept version. Nothing here simulates."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()

    def test_any_cell_of_the_level_can_be_named_and_a_wrong_one_is_refused(self):
        at = attempts.where(self.level, "pinch-6-8")   # a cell that ships with no rollout
        self.assertEqual((at["rung"], at["start"], at["ref"]), (6, 8, f"pinch-6-8@{challenge.version(self.level)}"))
        for ref, reason in (("pinch-9-0", "cell"), ("spin-0-0", "format"), ("pinch-2-1@00000000", "version"), ("pen spinning", "format")):
            with self.assertRaises(challenge.Unresolved) as ctx:
                attempts.where(self.level, ref)
            self.assertEqual(ctx.exception.reason, reason, ref)

    def test_a_kept_version_can_be_taken_back_and_nothing_is_deleted(self):
        level = self.level
        self.assertEqual(attempts.kept(level, GOAL), {"challenge": GOAL, "body": None, "run": "reference", "since": None, "original": True, "previous": None, "depth": 0})
        first = attempts.keep(level, GOAL, "random-search")
        self.assertEqual((first["run"], first["previous"], first["changed"], first["original"]), ("random-search", "reference", True, False))
        self.assertFalse(attempts.keep(level, GOAL, "random-search")["changed"])   # keeping it twice writes nothing
        with self.assertRaises(PlayError):
            attempts.keep(level, GOAL, "0123456789ab")   # a run this machine does not hold
        # Another challenge and another body each have their own kept version.
        self.assertTrue(attempts.kept(level, "pinch-3-1")["original"])
        self.assertTrue(attempts.kept(level, GOAL, body="Eve")["original"])
        back = attempts.undo(level, GOAL)
        self.assertEqual((back["run"], back["left"], back["changed"], back["original"]), ("reference", "random-search", True, True))
        self.assertFalse(attempts.undo(level, GOAL)["changed"])   # nothing older to go back to
        rows = [json.loads(line) for line in attempts.path(level.id).read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["type"] for r in rows if r.get("challenge") == GOAL and r["type"] != "attempt"], ["keep", "undo"])

    def test_a_plan_says_the_goal_the_change_and_the_budget_before_anything_runs(self):
        had = len(task.tasks(self.level))
        p = task.plan(self.level, GOAL, rollouts=600)
        self.assertEqual((p["challenge"], p["grant"], p["start"]["run"]), (GOAL, {"rollouts": 600, "candidates": None, "where": "this machine"}, "reference"))
        for part in ("Goal: the piece ends inside the 40 mm circle in cell pinch-2-1", "May change: the policy only", "at most 600 simulations", "Nothing is sent anywhere"):
            self.assertIn(part, p["say"])
        self.assertEqual(task.plan(self.level, GOAL)["grant"]["rollouts"], None)   # no budget is assumed
        self.assertIn("not given yet", task.plan(self.level, GOAL)["say"])
        self.assertEqual([o["rollouts"] for o in p["offered"]], [300, 600, 1500])
        for bad in ({"rollouts": 50}, {"rollouts": 100000}, {"rollouts": "many"}, {"circle_mm": 2}, {"circle_mm": 60}, {"candidates": 0}, {"start_run": "0123456789ab"}):
            with self.assertRaises(PlayError, msg=str(bad)):
                task.plan(self.level, GOAL, **{"rollouts": 600, **bad})
        with self.assertRaises(PlayError):
            task.start(self.level, GOAL, rollouts=None)   # a task never starts without a grant
        for bad in ("t-0123456789\n", "t-0123456789/../x", "../t-0123456789", ""):   # an id is matched whole before it names a file
            with self.assertRaises(PlayError, msg=repr(bad)):
                task.get(self.level, bad)
        self.assertEqual(len(task.tasks(self.level)), had)   # a plan and a refusal start nothing

    def test_a_plan_names_what_the_search_climbs_and_the_goal_it_was_made_for(self):
        level = self.level
        official, mine = task.plan(level, GOAL), task.plan(level, GOAL, circle_mm=10)
        # Without a word about it, a circle of your own is searched in its cell and the circle of the level on the grid.
        self.assertEqual((official["mode"], mine["mode"], task.plan(level, GOAL, circle_mm=10, mode="grid")["mode"], task.plan(level, GOAL, mode="cell")["mode"]),
                         ("grid", "cell", "grid", "cell"))
        self.assertEqual([(m["id"], m["label"], m["minimum"]) for m in mine["modes"]], [("cell", "Solve my challenge", 168), ("grid", "Improve across the grid", 200)])
        self.assertEqual((mine["searches"], official["searches"]), ("the cell of the goal, one simulation for each candidate, in at most 4 rounds of at most 40; it never spends more than 288", "the whole grid, 9 to 63 simulations for each candidate"))
        self.assertIn("Searches: the cell of the goal, one simulation for each candidate, in at most 4 rounds of at most 40; it never spends more than 288.", mine["say"])
        self.assertIn("May change: the policy only, in one place: the targets of the two wrist translations, from 8 control steps before the release to 4 after it.", mine["say"])
        self.assertEqual((mine["objective"], official["objective"], mine["controller"], mine["spend"], official["spend"]),
                         ("cell_v1", "grid_v1", "search", {"baseline": 63, "goal_checks": 2, "search": 160, "recheck": 63, "most": 288}, None))
        self.assertEqual(([o["rollouts"] for o in mine["offered"]], [o["rollouts"] for o in official["offered"]]), ([300], [300, 600, 1500]))
        self.assertEqual((mine["minimum"], official["minimum"]), (168, 200))
        self.assertEqual(task.plan(level, GOAL, rollouts=168, circle_mm=10)["grant"]["rollouts"], 168)
        for bad in ({"rollouts": 168}, {"rollouts": 167, "circle_mm": 10}, {"rollouts": 100, "circle_mm": 10}, {"mode": "fast"}):
            with self.assertRaises(PlayError, msg=str(bad)):
                task.plan(level, GOAL, **bad)
        # The name of a goal: the same for another budget, another one for another circle, way to search or start.
        names = [p["context_id"] for p in (mine, task.plan(level, GOAL, circle_mm=10, rollouts=600), official, task.plan(level, GOAL, circle_mm=10, mode="grid"),
                                           task.plan(level, GOAL, circle_mm=10, start_run="random-search"), task.plan(level, "pinch-3-1", circle_mm=10))]
        for name in names:
            self.assertRegex(name, r"^c-[0-9a-f]{16}$")
        self.assertEqual(names[0], names[1])
        self.assertEqual(len(set(names)), 5)
        had = len(task.tasks(level))
        with self.assertRaises(PlayError) as ctx:   # a request made from a plan that no longer holds starts nothing
            task.start(level, GOAL, rollouts=300, circle_mm=10, context_id=official["context_id"])
        self.assertIn("a plan that no longer holds", str(ctx.exception))
        self.assertEqual(len(task.tasks(level)), had)

    def test_a_number_that_is_no_number_is_refused_with_the_reason_and_nothing_is_spent(self):
        level, had = self.level, len(task.tasks(self.level))
        nan, inf = float("nan"), float("inf")
        circle, budget, count = "The circle of a goal is between", "rollouts must be a whole number", "candidates must be a whole number"
        for bad, why in (({"circle_mm": nan}, circle), ({"circle_mm": inf}, circle), ({"circle_mm": -1}, circle), ({"circle_mm": "nan"}, circle), ({"circle_mm": "abc"}, "circle_mm must be a number"),
                         ({"rollouts": nan}, budget), ({"rollouts": inf}, budget), ({"rollouts": "inf"}, budget), ({"rollouts": "abc"}, budget), ({"rollouts": -1}, "A budget is between"),
                         ({"candidates": nan}, count), ({"candidates": inf}, count), ({"candidates": "abc"}, count), ({"candidates": -1}, "The number of candidates is between")):
            for ask in (task.plan, task.start):
                with self.assertRaises(PlayError, msg=str(bad)) as ctx:
                    ask(level, GOAL, **{"rollouts": 300, "circle_mm": 10, "start_run": "random-search", **bad})
                self.assertIn(why, str(ctx.exception), bad)
        for seed in (inf, nan, "abc"):
            with self.assertRaises(PlayError, msg=str(seed)) as ctx:
                task.start(level, GOAL, rollouts=300, circle_mm=10, start_run="random-search", seed=seed)
            self.assertIn("seed must be a whole number", str(ctx.exception))
        self.assertEqual(len(task.tasks(level)), had)
        self.assertIsNone(task.running(level))

    def test_a_task_whose_program_stopped_is_written_down_as_interrupted(self):
        level = self.level
        p = task.plan(level, "pinch-4-4", rollouts=600)
        doc = {"schema": task.SCHEMA, "id": "t-00000000aa", "key": None, "level": level.id, "level_sha256": level.fingerprint(), "challenge": p["challenge"], "ref": p["ref"],
               "body": None, "goal": p["goal"], "may_change": task.MAY_CHANGE, "start": p["start"], "seed": 0, "grant": {**p["grant"], "given_utc": "x"},
               "source": {}, "say": p["say"], "state": "running", "exit": None, "exit_say": None, "interrupted": False, "error": None, "resumes": 0,
               "spent": {"rollouts": 120, "baseline": 63, "search": 57, "goal_checks": 0, "recheck": 0},
               "progress": {"phase": "search", "rollouts": 120, "of": 600, "candidates": 2, "kept": 0, "best_fitness": 6.0},
               "baseline": None, "best": None, "result": None, "events": [], "created": time.time(), "owner": {"pid": 2 ** 22 + 12345, "boot": "gone"}, "heartbeat": time.time()}
        task._write(task._file(level.id, doc["id"]), doc)
        self.assertIsNone(task.running(level))
        got = task.get(level, doc["id"])
        self.assertEqual((got["state"], got["exit"], got["interrupted"], got["left"], got["can_resume"]), ("stopped", "stopped", True, 480, True))
        self.assertIn("The program that ran this task stopped after 120 of 600 simulations", got["exit_say"])
        self.assertNotIn("owner", got)
        os.remove(task._file(level.id, doc["id"]))


@unittest.skipUnless(PHYSICS, "needs numpy and mujoco")
class TaskTests(unittest.TestCase):
    """Tasks that simulate. Seed 0 from the reference meets the goal of pinch-2-1 at its eleventh candidate."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.whole = task.start(cls.level, GOAL, rollouts=400, seed=0, key="unbroken-run-0001", wait=True)

    def test_a_search_scores_a_candidate_the_way_the_level_search_does(self):
        doc = play_run._template(self.level)
        ticks = []
        mine = task.fitness(self.level, doc, 1000, lambda: ticks.append(1))
        theirs = play_run._fitness(self.level, doc, 1000)
        self.assertEqual((mine[0], len(ticks), mine[1]), theirs)
        cut = task.fitness(self.level, doc, 5, lambda: None)
        self.assertEqual(cut[1], False)

    def test_success_the_goal_is_met_inside_the_grant_and_every_simulation_is_counted(self):
        t = self.whole
        self.assertEqual((t["state"], t["exit"], t["deduped"], t["interrupted"]), ("completed", "goal_reached", False, False))
        spent = t["spent"]
        self.assertEqual(spent["rollouts"], spent["baseline"] + spent["search"] + spent["goal_checks"] + spent["recheck"])
        self.assertEqual((spent["baseline"], spent["recheck"]), (63, 63))   # the first measurement and the final check cost what a score costs
        self.assertLessEqual(spent["rollouts"], 400)
        self.assertEqual(t["left"], 400 - spent["rollouts"])
        base, best, r = t["baseline"], t["best"], t["result"]
        self.assertEqual((base["run"], base["points"], base["verdict"]["ok"]), (play_run.play(self.level, None, save=False)["run"], 6, False))
        self.assertTrue(best["verdict"]["ok"] and best["cell"]["final_xy_mm"] <= 40.0)
        self.assertEqual((r["improved"], r["goal_met"], r["keep"], r["run"], r["points_before"], r["points_after"]), (True, True, "new", best["run"], 6, best["points"]))
        self.assertIn([2, 1], r["gained"])
        self.assertIn("The goal is met", t["exit_say"])
        self.assertEqual(t["progress"]["candidates"], 11)
        # The version is not kept by the task: a person decides.
        self.assertTrue(attempts.kept(self.level, GOAL)["original"])
        # Both scores are in the index, with the task they belong to, and each can be watched again.
        rows = attempts.attempts(self.level, challenge=GOAL, task=t["id"])
        self.assertEqual([(a["role"], a["policy"]["run"]) for a in rows], [("recheck", best["run"]), ("baseline", base["run"])])
        self.assertEqual(rows[0]["parent"], rows[1]["id"])
        self.assertEqual(rows[0]["source"]["via"], "task")
        self.assertEqual(rows[0]["replay"]["data"], f"/api/play/replay?run={best['run']}&rung=2&start=1")
        self.assertEqual(rows[0]["report"]["cell"]["final_xy_mm"], best["cell"]["final_xy_mm"])
        self.assertIsNotNone(play_run.policy_of(self.level, best["run"]))   # the run can be played again

    def test_asking_again_with_the_same_key_starts_nothing(self):
        again = task.start(self.level, GOAL, rollouts=400, seed=0, key="unbroken-run-0001")
        self.assertEqual((again["id"], again["deduped"], again["state"]), (self.whole["id"], True, "completed"))
        with self.assertRaises(PlayError):
            task.resume(self.level, self.whole["id"])   # a task that ended needs a new grant

    def test_stopped_by_hand_keeps_what_was_finished_and_goes_on_to_the_same_result(self):
        level = self.level
        first = task.start(level, GOAL, rollouts=400, seed=0)
        self.assertEqual((first["state"], first["deduped"]), ("running", False))
        # A second click, and a request for the same challenge from another place, get the same task.
        twice = task.start(level, GOAL, rollouts=300, seed=5)
        self.assertEqual((twice["id"], twice["deduped"]), (first["id"], True))
        self.assertEqual(twice["grant"]["rollouts"], 400)
        with self.assertRaises(task.Busy) as ctx:   # another challenge has to wait: it is never run in its place
            task.start(level, "pinch-3-1", rollouts=300)
        self.assertEqual(ctx.exception.task, first["id"])
        self.assertEqual(task.running(level)["id"], first["id"])
        wait_for(level, first["id"], lambda d: d["progress"]["candidates"] >= 4)
        asked = task.stop(level, first["id"])
        self.assertTrue(asked["asked"])
        task.join(first["id"], 30)
        stopped = task.get(level, first["id"])
        self.assertEqual((stopped["state"], stopped["exit"], stopped["interrupted"], stopped["can_resume"]), ("stopped", "stopped", False, True))
        self.assertGreaterEqual(stopped["progress"]["candidates"], 4)
        self.assertLess(stopped["progress"]["candidates"], 11)
        self.assertEqual(stopped["result"]["improved"], False)   # nothing better yet, and the old version stands
        self.assertEqual(stopped["result"]["run"], stopped["baseline"]["run"])
        self.assertIn("Stopped by hand", stopped["exit_say"])
        self.assertFalse(task.stop(level, first["id"])["asked"])   # stopping twice does nothing
        self.assertIsNone(task.running(level))
        done = task.resume(level, first["id"], wait=True)
        self.assertEqual((done["state"], done["exit"], done["resumes"], done["grant"]["rollouts"]), ("completed", "goal_reached", 1, 400))
        # Stopping and going on found the version an unbroken run found.
        self.assertEqual(done["best"]["run"], self.whole["best"]["run"])
        self.assertEqual(done["progress"]["candidates"], self.whole["progress"]["candidates"])
        self.assertGreaterEqual(done["spent"]["rollouts"], self.whole["spent"]["rollouts"])   # the candidate it was in when stopped is paid twice
        self.assertLessEqual(done["spent"]["rollouts"], 400)
        self.assertEqual([e["what"] for e in done["events"] if e["what"] in ("allowed", "stopped", "resumed", "goal_reached")], ["allowed", "stopped", "resumed", "goal_reached"])

    def test_no_better_version_found_leaves_the_old_one(self):
        t = task.start(self.level, GOAL, rollouts=300, candidates=3, seed=0, wait=True)
        self.assertEqual((t["state"], t["exit"], t["progress"]["candidates"]), ("no_improvement", "candidates_tried", 3))
        self.assertEqual((t["result"]["improved"], t["result"]["keep"], t["result"]["run"], t["best"]), (False, "original", t["baseline"]["run"], None))
        self.assertEqual(t["spent"]["recheck"], 0)   # nothing to check again
        self.assertIn("Every candidate that was allowed was tried: 3 candidates", t["exit_say"])
        self.assertIn("The goal is not met", t["exit_say"])
        self.assertEqual(t["can_resume"], False)

    def test_budget_reached_stops_inside_the_grant(self):
        t = task.start(self.level, GOAL, rollouts=200, seed=0, wait=True)
        self.assertEqual((t["exit"], t["result"]["goal_met"]), ("budget_reached", False))
        self.assertLessEqual(t["spent"]["rollouts"], 200)
        self.assertIn("The budget is used up", t["exit_say"])
        self.assertIn(t["state"], ("no_improvement", "completed"))

    def test_a_goal_that_is_already_met_searches_nothing(self):
        t = task.start(self.level, GOAL, rollouts=300, start_run="random-search", wait=True)
        self.assertEqual((t["state"], t["exit"], t["spent"]["rollouts"], t["progress"]["candidates"]), ("completed", "already_met", 63, 0))
        self.assertEqual((t["result"]["improved"], t["result"]["goal_met"], t["result"]["keep"]), (False, True, "original"))


@unittest.skipUnless(PHYSICS, "needs numpy and mujoco")
class CellTests(unittest.TestCase):
    """A search in the cell of the goal, under a circle of your own. From the shipped random-search grip the piece
    ends 12.044 mm from the centre; the twelfth candidate of the first round ends inside a 10 mm circle."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.plan = task.plan(cls.level, GOAL, rollouts=300, circle_mm=10, start_run="random-search")
        cls.found = task.start(cls.level, GOAL, rollouts=300, circle_mm=10, start_run="random-search", seed=0, key="cell-goal-run-0001",
                               context_id=cls.plan["context_id"], wait=True)

    def test_the_goal_is_met_in_its_cell_measured_twice_and_the_grid_is_said(self):
        t = self.found
        self.assertEqual((t["state"], t["exit"], t["detail_code"], t["mode"], t["objective"], t["controller"], t["deduped"], t["context_id"]),
                         ("completed", "goal_reached", "target_reached", "cell", "cell_v1", "search", False, self.plan["context_id"]))
        self.assertEqual((t["goal"]["circle_mm"], t["start"]["run"], t["model_requests"], t["evidence_status"]), (10.0, "random-search", 0, "verified_simulation"))
        # The whole grid before, this cell at full precision, one simulation for each candidate, the best one again, the whole grid after.
        self.assertEqual(t["spent"], {"rollouts": 140, "baseline": 63, "search": 12, "goal_checks": 2, "recheck": 63})
        ev, base, best, r = t["evidence"], t["baseline"], t["best"], t["result"]
        self.assertEqual((ev["baseline"]["trial_id"], ev["best"]["trial_id"], ev["confirmed"]["trial_id"]), ("trial_0064", "trial_0076", "trial_0077"))
        self.assertAlmostEqual(ev["baseline"]["final_xy_m"], 0.012044, places=6)
        self.assertLessEqual(ev["best"]["final_xy_m"], 0.010)
        self.assertEqual(ev["best"]["final_xy_m"], ev["confirmed"]["final_xy_m"])
        self.assertEqual((base["verdict"]["ok"], base["cell"]["final_xy_mm"], base["first_violation"]["check"]), (False, 12.044, "placed"))
        self.assertEqual((best["verdict"]["ok"], best["official"]["ok"], best["first_violation"], best["trial"]["trial_id"]), (True, True, None, "trial_0077"))
        # One round was enough. It says what it was decided from and where it started.
        self.assertEqual(ev["rounds"], [{"round": 1, "parent": "baseline", "parent_trial": "trial_0064", "observed": "trial_0064", "direction": "axis", "step_scale": "medium",
                                         "asked": 40, "done": 12, "refused": 0, "best_before": "trial_0064", "best_after": "trial_0076", "progress": True, "ended": "target_reached"}])
        self.assertEqual((r["improved"], r["goal_met"], r["keep"], r["run"], r["points_before"], r["points_after"], r["lost"], r["gained"]), (True, True, "new", best["run"], 17, 17, [], []))
        for part in ("The goal is met", "It took 12 candidates and 140 of 300 simulations", 'failed the check "In the circle": ends 12.044 mm', "On the whole grid it scores 17 of 63 (it was 17)"):
            self.assertIn(part, t["exit_say"])
        self.assertTrue(attempts.kept(self.level, GOAL)["original"])   # keeping it stays the choice of a person
        # The candidate that was kept differs from the grip it came from on the two wrist translations, around the release, and nowhere else.
        solver.within(self.level, solver.parent(self.level, play_run.policy_of(self.level, "random-search")), solver.parent(self.level, play_run.policy_of(self.level, best["run"])))
        shown = evidence.report(t)
        self.assertEqual((shown["spent"]["rollouts"], shown["confirmed"]["trial_id"], shown["evidence_status"], shown["result"]["goal_met"]), (140, "trial_0077", "verified_simulation", True))

    def test_a_number_rounded_for_a_screen_never_decides(self):
        # 12.044 mm reads 12.0 on a screen. Under a 12 mm circle it is outside, and the search has work to do.
        tight = task.start(self.level, GOAL, rollouts=300, circle_mm=12, start_run="random-search", wait=True)
        self.assertEqual((tight["exit"], tight["baseline"]["verdict"]["ok"], tight["baseline"]["official"]["ok"], tight["spent"]["search"]), ("goal_reached", False, True, 1))
        self.assertEqual(round(tight["baseline"]["cell"]["final_xy_mm"], 1), 12.0)
        # Under a 13 mm circle the grip already passes: the grid, one measurement of the cell, and nothing else.
        loose = task.start(self.level, GOAL, rollouts=300, circle_mm=13, start_run="random-search", wait=True)
        self.assertEqual((loose["exit"], loose["state"], loose["evidence"]["rounds"], loose["model_requests"]), ("already_met", "completed", [], 0))
        self.assertEqual(loose["spent"], {"rollouts": 64, "baseline": 63, "search": 0, "goal_checks": 1, "recheck": 0})

    def test_the_end_of_a_grip_is_measured_once_at_full_precision_and_then_remembered(self):
        level = self.level
        recorded = next(r for r in challenge.resolve(GOAL)["runs"] if r["id"] == "random-search")["cell"]["final_xy_mm"]
        task._EXACT.clear()
        first, again = task.exact(level, GOAL, "random-search"), task.exact(level, GOAL, "random-search")
        self.assertEqual((recorded, first["final_xy_mm"], first["simulations"], again["simulations"]), (12.0, 12.044, 1, 0))   # the recording keeps one decimal
        self.assertEqual((first["challenge"], first["run"], first["lifted"], first["carried"], first["settled"]), (GOAL, "random-search", True, True, True))
        self.assertEqual({k: v for k, v in again.items() if k != "simulations"}, {k: v for k, v in first.items() if k != "simulations"})
        self.assertEqual(first["final_xy_mm"], self.found["baseline"]["cell"]["final_xy_mm"])   # the number a task decides on
        self.assertEqual(task.exact(level, GOAL)["run"], "reference")   # no grip named: the version kept
        for bad in ({"challenge": "pinch-9-0"}, {"challenge": GOAL, "run": "0123456789ab"}):
            with self.assertRaises((PlayError, challenge.Unresolved), msg=str(bad)):
                task.exact(level, **bad)

    def test_a_grip_that_fails_before_the_release_is_not_searched(self):
        t = task.start(self.level, GOAL, rollouts=300, circle_mm=10, seed=0, wait=True)   # no grip named: the reference
        self.assertEqual((t["start"]["run"], t["state"], t["exit"], t["detail_code"], t["can_resume"], t["best"]), ("reference", "stopped", "stopped", "scope_limit", False, None))
        self.assertEqual((t["spent"]["rollouts"], t["spent"]["search"], t["evidence"]["rounds"]), (64, 0, []))
        self.assertEqual((t["evidence"]["baseline"]["lifted"], t["result"]["improved"], t["result"]["goal_met"]), (False, False, False))
        for part in ('fails before the release: the check "Lifted"', "nothing was searched", "Start from another grip"):
            self.assertIn(part, t["exit_say"])
        with self.assertRaises(PlayError):
            task.resume(self.level, t["id"])

    def test_one_key_names_one_request(self):
        level, had = self.level, len(task.tasks(self.level))
        again = task.start(level, GOAL, rollouts=300, circle_mm=10, start_run="random-search", key="cell-goal-run-0001")
        self.assertEqual((again["id"], again["deduped"]), (self.found["id"], True))
        for other in ({"circle_mm": 5, "start_run": "random-search"}, {"circle_mm": 10}, {"circle_mm": 10, "start_run": "random-search", "mode": "grid"},
                      {"circle_mm": 10, "start_run": "random-search", "rollouts": 600}):
            with self.assertRaises(task.Conflict, msg=str(other)) as ctx:
                task.start(level, GOAL, **{"rollouts": 300, "key": "cell-goal-run-0001", **other})
            self.assertEqual((ctx.exception.code, ctx.exception.task), ("key_conflict", self.found["id"]))
            self.assertIn("One key names one request", str(ctx.exception))
        self.assertEqual(len(task.tasks(level)), had)

    def test_two_measurements_that_disagree_confirm_nothing(self):
        real, last = solver.measure, []

        def twice(level, doc, at, record=False):
            raw = real(level, doc, at, record=record)
            sha = play_run.policies.sha256(doc)
            if last and last[-1] == sha:   # the same policy again: the second measurement of the best candidate
                raw = {**raw, "final_xy_m": raw["final_xy_m"] + 0.002}
            last.append(sha)
            return raw

        with mock.patch.object(solver, "measure", twice):
            t = task.start(self.level, GOAL, rollouts=300, circle_mm=10, start_run="random-search", seed=0, wait=True)
        self.assertEqual((t["state"], t["exit"], t["detail_code"], t["evidence_status"], t["best"]), ("error", "error", "inconclusive", "inconclusive", None))
        self.assertEqual((t["spent"]["recheck"], t["spent"]["goal_checks"], t["result"]["improved"], t["result"]["keep"]), (0, 2, False, "original"))
        for part in ("measured twice under the same conditions and the two measurements disagree", "nothing can be kept", "The version you had is unchanged"):
            self.assertIn(part, t["exit_say"])
        self.assertNotIn("failure of the program", t["exit_say"])
        self.assertTrue(attempts.kept(self.level, GOAL)["original"])

    def test_each_round_reads_the_one_before_and_a_stop_spends_nothing_more(self):
        level = self.level
        first = task.start(level, GOAL, rollouts=300, circle_mm=5, start_run="random-search", seed=0)
        self.assertEqual((first["state"], first["deduped"]), ("running", False))
        same = task.start(level, GOAL, rollouts=600, circle_mm=5, start_run="random-search", seed=3)   # the same goal, asked again: the same task
        self.assertEqual((same["id"], same["deduped"], same["grant"]["rollouts"]), (first["id"], True, 300))
        # Another circle, another grip to start from and the whole grid are other goals. None of them gets this task.
        for other in ({"circle_mm": 10, "start_run": "random-search"}, {"circle_mm": 5}, {"circle_mm": 5, "start_run": "random-search", "mode": "grid"}, {}):
            with self.assertRaises(task.Busy, msg=str(other)) as ctx:
                task.start(level, GOAL, rollouts=300, **other)
            self.assertEqual(ctx.exception.task, first["id"])
            self.assertIn("with another goal", str(ctx.exception))
        wait_for(level, first["id"], lambda d: d["progress"]["candidates"] >= 10)
        task.stop(level, first["id"])
        task.join(first["id"], 30)
        stopped = task.get(level, first["id"])
        self.assertEqual((stopped["state"], stopped["can_resume"], stopped["evidence_status"], stopped["best"]), ("stopped", True, "unverified", None))
        # A stop is heard before the next simulation: no second measurement and no grid were started after it.
        tried = stopped["progress"]["candidates"]
        self.assertEqual(stopped["spent"], {"rollouts": 64 + tried, "baseline": 63, "search": tried, "goal_checks": 1, "recheck": 0})
        self.assertLess(tried, 160)
        done = task.resume(level, first["id"], wait=True)
        self.assertEqual((done["exit"], done["detail_code"], done["state"], done["evidence_status"]), ("candidates_tried", "round_limit", "completed", "verified_simulation"))
        # Going on does not hand out the grant again: the four rounds, two checks and two grids, and no more.
        self.assertEqual(done["spent"], {"rollouts": 288, "baseline": 63, "search": 160, "goal_checks": 2, "recheck": 63})
        rounds = done["evidence"]["rounds"]
        self.assertEqual([(x["round"], x["parent"], x["direction"], x["step_scale"], x["done"], x["progress"]) for x in rounds],
                         [(1, "baseline", "axis", "medium", 40, True), (2, "best", "local", "small", 40, True), (3, "best", "local", "small", 40, False), (4, "best", "local", "medium", 40, False)])
        # The second round was decided from the last measurement of the first, and started from the best one of the first.
        self.assertEqual((rounds[1]["observed"], rounds[1]["parent_trial"], rounds[2]["parent_trial"]), ("trial_0104", rounds[0]["best_after"], rounds[1]["best_after"]))
        self.assertEqual((done["result"]["goal_met"], done["result"]["improved"], done["best"]["verdict"]["ok"]), (False, True, False))
        self.assertLess(done["evidence"]["best"]["final_xy_m"], 0.0065)
        for part in ("All 4 rounds were run: 160 candidates in 4 rounds, 288 of 300 simulations", 'still fails the check "In the circle"', "The goal is not met."):
            self.assertIn(part, done["exit_say"])
        self.assertNotIn("The goal is met", done["exit_say"])

    def test_a_stop_while_a_grid_or_a_second_measurement_is_under_way_lets_it_end_and_starts_nothing_after(self):
        level, real_scored, real_measure = self.level, attempts.scored, solver.measure
        ask = lambda: task.start(level, GOAL, rollouts=300, circle_mm=10, start_run="random-search", seed=0, wait=True)
        seen, shas = {}, []

        def stop_in_grid(role):
            def scored(lv, policy, **more):
                if more.get("role") == role:
                    seen[role] = task.get(lv, more["task"])["progress"].get("in_flight")   # the grid is said to be under way
                    task.stop(lv, more["task"])
                return real_scored(lv, policy, **more)
            return scored

        def stop_in_second_measurement(lv, doc, at, record=False):
            sha = play_run.policies.sha256(doc)
            if shas and shas[-1] == sha:   # the same policy again: the second measurement of the best candidate
                task.stop(lv, task.running(lv)["id"])
            shas.append(sha)
            return real_measure(lv, doc, at, record=record)

        # During the first grid: the grid ends and is counted, and the cell is not measured after it.
        with mock.patch.object(attempts, "scored", stop_in_grid("baseline")):
            t = ask()
        self.assertEqual((seen["baseline"], t["state"], t["can_resume"], t["best"], t["progress"]["in_flight"]), (63, "stopped", True, None, 0))
        self.assertEqual(t["spent"], {"rollouts": 63, "baseline": 63, "search": 0, "goal_checks": 0, "recheck": 0})
        done = task.resume(level, t["id"], wait=True)
        self.assertEqual((done["exit"], done["spent"], done["resumes"]), ("goal_reached", self.found["spent"], 1))   # the grid was not run a second time

        # During the second measurement of the best candidate: it ends and is counted, and no grid is started after it.
        with mock.patch.object(solver, "measure", stop_in_second_measurement):
            t = ask()
        self.assertEqual((t["state"], t["can_resume"], t["best"], t["evidence"]["confirmed"]["trial_id"]), ("stopped", True, None, "trial_0077"))
        self.assertEqual(t["spent"], {"rollouts": 77, "baseline": 63, "search": 12, "goal_checks": 2, "recheck": 0})
        done = task.resume(level, t["id"], wait=True)
        self.assertEqual((done["exit"], done["spent"], done["evidence_status"], done["best"]["trial"]["trial_id"]), ("goal_reached", self.found["spent"], "verified_simulation", "trial_0077"))

        # During the last grid: nothing is left to start after it, so the task ends with its result.
        with mock.patch.object(attempts, "scored", stop_in_grid("recheck")):
            t = ask()
        self.assertEqual((seen["recheck"], t["state"], t["exit"], t["spent"], t["progress"]["in_flight"]), (63, "completed", "goal_reached", self.found["spent"], 0))
        self.assertFalse(task._file(level.id, t["id"], "stop").exists())

    @unittest.skipIf(fcntl is None, "needs a file lock")
    def test_a_second_program_waits_for_the_first_to_decide(self):
        code = ("from cyberstudio.play import task; from cyberstudio.play.level import load_level; "
                "print(task.start(load_level(), 'pinch-2-1', 300, circle_mm=13, start_run='random-search', key='other-program-0001')['id'])")
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(task.folder(self.level.id) / ".lock", "a+") as handle:
            fcntl.flock(handle, fcntl.LOCK_EX)
            proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=root, env={**os.environ, "PYTHONPATH": root})
            time.sleep(4.0)
            self.assertIsNone(proc.poll())   # it is waiting for the lock this test holds
            self.assertFalse(any(d.get("key") == "other-program-0001" for d in task._all(self.level)))
        out, err = proc.communicate(timeout=60)
        self.assertRegex(out.strip(), r"^t-[0-9a-f]{10}$", err[-400:])

if __name__ == "__main__":
    unittest.main()
