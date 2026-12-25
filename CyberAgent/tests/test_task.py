"""A task with a budget: one grant, a search inside it, and an exit that says exactly how it ended."""

import json
import os
import time
import unittest

import _env
from cyberstudio.play import attempts, challenge, task
from cyberstudio.play import run as play_run
from cyberstudio.play.level import PlayError, load_level

try:
    import mujoco  # noqa: F401
    import numpy  # noqa: F401
    PHYSICS = True
except ImportError:
    PHYSICS = False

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
        self.assertEqual([(m["id"], m["label"], m["minimum"]) for m in mine["modes"]], [("cell", "Solve my challenge", 150), ("grid", "Improve across the grid", 200)])
        self.assertEqual((mine["searches"], official["searches"]), ("the cell of the goal, one simulation for each candidate", "the whole grid, 9 to 63 simulations for each candidate"))
        self.assertIn("Searches: the cell of the goal, one simulation for each candidate.", mine["say"])
        self.assertEqual((mine["minimum"], official["minimum"]), (150, 200))
        self.assertEqual(task.plan(level, GOAL, rollouts=150, circle_mm=10)["grant"]["rollouts"], 150)
        for bad in ({"rollouts": 150}, {"rollouts": 149, "circle_mm": 10}, {"mode": "fast"}):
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
    """A search in the cell of the goal, under a circle of your own. Seed 0 from the shipped random-search grip
    meets a 10 mm circle at its thirty-third candidate."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.plan = task.plan(cls.level, GOAL, rollouts=300, circle_mm=10, start_run="random-search")
        cls.found = task.start(cls.level, GOAL, rollouts=300, circle_mm=10, start_run="random-search", seed=0, key="cell-goal-run-0001",
                               context_id=cls.plan["context_id"], wait=True)

    def test_the_goal_is_met_in_its_cell_and_what_it_cost_on_the_grid_is_said(self):
        t = self.found
        self.assertEqual((t["state"], t["exit"], t["mode"], t["deduped"], t["context_id"]), ("completed", "goal_reached", "cell", False, self.plan["context_id"]))
        self.assertEqual((t["goal"]["circle_mm"], t["start"]["run"]), (10.0, "random-search"))
        # One simulation for each candidate, and the whole grid before and after.
        self.assertEqual(t["spent"], {"rollouts": 159, "baseline": 63, "search": 33, "goal_checks": 0, "recheck": 63})
        self.assertEqual(t["progress"]["candidates"], 33)
        base, best, r = t["baseline"], t["best"], t["result"]
        self.assertEqual((base["verdict"]["ok"], base["cell"]["final_xy_mm"], base["first_violation"]["check"]), (False, 12.0, "placed"))
        self.assertEqual((best["verdict"]["ok"], best["first_violation"]), (True, None))
        self.assertLessEqual(best["cell"]["final_xy_mm"], 10.0)
        self.assertEqual((r["improved"], r["goal_met"], r["keep"], r["run"], r["points_before"], r["points_after"]), (True, True, "new", best["run"], 17, 20))
        self.assertEqual((len(r["lost"]), len(r["gained"])), (5, 8))   # the cells it gave up are counted, never hidden
        for part in ("The goal is met", "It took 33 candidates and 159 of 300 simulations", 'failed the check "In the circle"', "loses 5 cells it held before"):
            self.assertIn(part, t["exit_say"])
        self.assertTrue(attempts.kept(self.level, GOAL)["original"])   # keeping it stays the choice of a person

    def test_one_key_names_one_request(self):
        level, had = self.level, len(task.tasks(self.level))
        again = task.start(level, GOAL, rollouts=300, circle_mm=10, start_run="random-search", key="cell-goal-run-0001")
        self.assertEqual((again["id"], again["deduped"]), (self.found["id"], True))
        for other in ({"circle_mm": 5, "start_run": "random-search"}, {"circle_mm": 10}, {"circle_mm": 10, "start_run": "random-search", "mode": "grid"},
                      {"circle_mm": 10, "start_run": "random-search", "rollouts": 600}):
            with self.assertRaises(PlayError, msg=str(other)) as ctx:
                task.start(level, GOAL, **{"rollouts": 300, "key": "cell-goal-run-0001", **other})
            self.assertIn("One key names one request", str(ctx.exception))
        self.assertEqual(len(task.tasks(level)), had)

    def test_a_budget_that_runs_out_says_how_near_it_got_and_claims_nothing(self):
        t = task.start(self.level, GOAL, rollouts=300, circle_mm=5, seed=0, wait=True)
        self.assertEqual((t["exit"], t["mode"], t["result"]["goal_met"], t["spent"]["rollouts"], t["left"], t["can_resume"]), ("budget_reached", "cell", False, 300, 0, False))
        self.assertEqual((t["best"]["verdict"]["ok"], t["best"]["first_violation"]["check"]), (False, "placed"))
        for part in ("The budget is used up: 300 of 300 simulations", 'still fails the check "In the circle"', "The goal is not met."):
            self.assertIn(part, t["exit_say"])
        self.assertNotIn("The goal is met", t["exit_say"])

    def test_another_goal_waits_and_a_stopped_search_goes_on_to_the_same_grip(self):
        level = self.level
        whole = task.start(level, GOAL, rollouts=300, circle_mm=10, seed=0, wait=True)
        self.assertEqual((whole["exit"], whole["progress"]["candidates"], whole["start"]["run"]), ("goal_reached", 90, "reference"))
        first = task.start(level, GOAL, rollouts=300, circle_mm=10, seed=0)
        self.assertEqual((first["state"], first["deduped"]), ("running", False))
        self.assertNotEqual(first["id"], whole["id"])
        same = task.start(level, GOAL, rollouts=600, circle_mm=10, seed=3)   # the same goal, asked again: the same task
        self.assertEqual((same["id"], same["deduped"], same["grant"]["rollouts"]), (first["id"], True, 300))
        # Another circle, another grip to start from and the whole grid are other goals. None of them gets this task.
        for other in ({"circle_mm": 5}, {"circle_mm": 10, "start_run": "random-search"}, {"circle_mm": 10, "mode": "grid"}, {}):
            with self.assertRaises(task.Busy, msg=str(other)) as ctx:
                task.start(level, GOAL, rollouts=300, **other)
            self.assertEqual(ctx.exception.task, first["id"])
            self.assertIn("with another goal", str(ctx.exception))
        wait_for(level, first["id"], lambda d: d["progress"]["candidates"] >= 10)
        task.stop(level, first["id"])
        task.join(first["id"], 30)
        stopped = task.get(level, first["id"])
        self.assertEqual((stopped["state"], stopped["can_resume"]), ("stopped", True))
        self.assertLess(stopped["progress"]["candidates"], 90)
        done = task.resume(level, first["id"], wait=True)
        self.assertEqual((done["exit"], done["progress"]["candidates"], done["best"]["run"]), ("goal_reached", 90, whole["best"]["run"]))
        self.assertLessEqual(done["spent"]["rollouts"], 300)


if __name__ == "__main__":
    unittest.main()
