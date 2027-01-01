"""The search of one cell: what a candidate may change, how a round is decided, and what a verdict is made on."""

import copy
import unittest

import _env  # noqa: F401
from cyberstudio.play import goal_evidence as evidence
from cyberstudio.play import goal_solver as solver
from cyberstudio.play import policy as policies
from cyberstudio.play import run as play_run
from cyberstudio.play.level import PlayError, load_level

RAW = {"lift_m": 0.084, "lift_ref_m": 0.087, "error_max_while_held_m": 0.017, "turn_max_while_held_rad": 0.45, "final_xy_m": 0.01204, "final_speed_m_s": 0.0}


class WindowTests(unittest.TestCase):
    """What a candidate may differ in. Nothing here simulates."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()
        cls.width = len(cls.level.doc["control"]["joints"])
        cls.parents = {"reference": solver.parent(cls.level, None), "random-search": solver.parent(cls.level, play_run.policy_of(cls.level, "random-search"))}

    def test_the_window_is_around_the_release_on_the_two_wrist_translations(self):
        self.assertEqual((solver.axes(self.level), solver.window(self.level), self.level.doc["timeline"]["release_step"]), ((0, 1), (226, 234, 238), 234))
        self.assertEqual(self.width, 26)  # Six wrist coordinates and twenty Wuji finger targets.
        self.assertEqual(self.parents["reference"]["knots"], [{"step": 0, "action": [0.0] * self.width}])   # the reference alone starts from nothing added

    def test_a_candidate_differs_only_inside_the_window_and_only_on_those_two(self):
        for name, base in self.parents.items():
            child = solver.shifted(self.level, base, 0.12, -0.05)
            for step in range(333):
                a, b = solver._at(base["knots"], step), solver._at(child["knots"], step)
                moved = [j for j, (x, y) in enumerate(zip(a, b)) if abs(x - y) > 4e-6]
                self.assertEqual(moved, [0, 1] if 226 < step < 238 else [], f"{name} step {step}")
            at_release = [y - x for x, y in zip(solver._at(base["knots"], 234), solver._at(child["knots"], 234))]
            self.assertEqual([round(v, 6) for v in at_release[:3]], [0.12, -0.05, 0.0])
            # The knots of the version it came from are still there.
            self.assertTrue({k["step"] for k in base["knots"]} <= {k["step"] for k in child["knots"]})
            self.assertEqual(child, solver.shifted(self.level, base, 0.12, -0.05))   # the same request, the same policy

    def test_a_shift_that_is_not_allowed_is_refused_before_anything_runs(self):
        base = self.parents["random-search"]
        for dx, dy in ((0.3, 0.0), (0.15, 0.15), (float("nan"), 0.0), (float("inf"), 0.0), (True, 0.0), ("0.1", 0.0)):
            with self.assertRaises(PlayError, msg=str((dx, dy))):
                solver.shifted(self.level, base, dx, dy)
        crowded = {**base, "knots": [{"step": s, "action": [0.0] * self.width} for s in range(0, 2 * policies.MAX_KNOTS, 2)]}
        with self.assertRaisesRegex(PlayError, "too many knots"):
            solver.shifted(self.level, crowded, 0.1, 0.0)
        # A policy that differs on another joint, or outside the window, is not a candidate of this one.
        child = solver.shifted(self.level, base, 0.1, 0.0)
        finger, early = copy.deepcopy(child), copy.deepcopy(child)
        next(k for k in finger["knots"] if k["step"] == 234)["action"][8] += 0.01
        next(k for k in early["knots"] if k["step"] == 95)["action"][0] += 0.01
        for bad in (finger, early):
            with self.assertRaisesRegex(PlayError, "may differ only on the wrist translations"):
                solver.within(self.level, base, bad)
        with self.assertRaises(PlayError):
            solver.parent(self.level, {"schema": policies.POLICY_SCHEMA, "kind": "linear"})

    def test_the_shifts_of_a_round_are_the_same_for_the_same_request(self):
        axis = solver.offsets("axis", "medium", 40, 0, 1)
        self.assertEqual((len(axis), len(set(axis)), axis[:4], axis[-1]), (40, 40, [(0.02, 0.0), (-0.02, 0.0), (0.0, 0.02), (0.0, -0.02)], (0.0, -0.2)))
        self.assertTrue(all(x == 0.0 or y == 0.0 for x, y in axis))
        self.assertEqual(axis, solver.offsets("axis", "medium", 40, 7, 3))   # each axis in turn needs no chance
        local = solver.offsets("local", "small", 40, 0, 2)
        self.assertEqual((len(local), len(set(local)), local), (40, 40, solver.offsets("local", "small", 40, 0, 2)))
        self.assertTrue(all((x * x + y * y) ** 0.5 <= 0.08 + 1e-9 for x, y in local))
        self.assertNotEqual(local, solver.offsets("local", "small", 40, 1, 2))
        self.assertNotEqual(local, solver.offsets("local", "small", 40, 0, 3))
        self.assertEqual(len(solver.offsets("local", "medium", 7, 0, 2)), 7)
        for bad in (("diagonal", "small", 10), ("axis", "large", 10), ("axis", "small", 0), ("axis", "small", 41)):
            with self.assertRaises(PlayError, msg=str(bad)):
                solver.offsets(*bad, 0, 1)


class VerdictTests(unittest.TestCase):
    """A verdict is made on what was measured, with the circle of the level and the circle of the goal apart."""

    @classmethod
    def setUpClass(cls):
        cls.level = load_level()

    def test_a_landing_just_outside_fails_just_inside_passes_and_a_piece_that_moves_fails(self):
        level, before = self.level, copy.deepcopy(self.level.doc["score"]["checks"])
        outside = solver.trial(level, RAW, 12, "trial_0064")
        inside = solver.trial(level, {**RAW, "final_xy_m": 0.01}, 10, "trial_0065")
        moving = solver.trial(level, {**RAW, "final_xy_m": 0.005, "final_speed_m_s": 0.02001}, 10, "trial_0066")
        self.assertEqual([(t["ok"], t["official_ok"], t["settled"]) for t in (outside, inside, moving)], [(False, True, True), (True, True, True), (False, False, False)])
        self.assertEqual(outside["final_xy_m"], 0.01204)   # kept as it was measured
        self.assertEqual(solver.judged(level, RAW, 12), {"official": {"lifted": True, "carried": True, "placed": True, "ok": True},
                                                        "personal": {"lifted": True, "carried": True, "placed": False, "ok": False}})
        self.assertEqual(level.doc["score"]["checks"], before)   # judging with another circle changes nothing of the level

    def test_what_counts_as_better_and_what_is_refused(self):
        t = lambda mm, ok=False, **more: {"trial_id": "trial_0100", "final_xy_m": mm / 1000.0, "lifted": True, "carried": True, "settled": True, "ok": ok, **more}
        base = t(12.044)
        self.assertTrue(solver.better(t(11.99), base) and not solver.progress(t(11.99), base))   # closer by less than a tenth of a millimetre
        self.assertTrue(solver.progress(t(11.94), base))
        self.assertTrue(solver.progress(t(9.99, ok=True), t(10.02)))   # crossing the line counts, however small the step
        self.assertFalse(solver.progress(t(10.5), t(9.9, ok=True)))
        self.assertTrue(solver.better(t(9.9, ok=True, change=0.05), t(9.9, ok=True, change=0.1)))   # the smaller change of two that end alike
        self.assertTrue(solver.regressed(t(3.0, carried=False), base) and not solver.regressed(t(3.0), base))
        self.assertTrue(solver.agree(t(9.95, ok=True), t(9.96, ok=True)))
        self.assertFalse(solver.agree(t(9.95, ok=True), t(10.2)))
        self.assertFalse(solver.agree(t(9.95, ok=True), t(10.06, ok=True)))


class DecisionTests(unittest.TestCase):
    """A round is one small object. Whoever decides, nothing else is taken."""

    def see(self, room=160, rounds=()):
        show = {"trial_id": "trial_0064", "final_xy_m": 0.012044, "lifted": True, "carried": True, "settled": True}
        doc = {"id": "t-0123456789", "goal": {"circle_mm": 10.0, "official_mm": 40.0}, "spent": {"rollouts": 64}}
        return evidence.observation(doc, {"baseline": show, "best": show, "last_trial": show, "rounds": list(rounds)}, room)

    def test_the_rule_reads_the_round_before(self):
        row = lambda progress, step: {"progress": progress, "step_scale": step}
        first = solver.decide(self.see(), [])
        self.assertEqual(first, {"action": "run_round", "parent": "baseline", "phase": "release", "group": "wrist_xy", "direction": "axis", "step_scale": "medium",
                                 "candidates": 40, "reason": "placement_offset"})
        after_gain = solver.decide(self.see(120, [row(True, "medium")]), [row(True, "medium")])
        after_none = solver.decide(self.see(80, [row(False, "small")]), [row(False, "small")])
        self.assertEqual([(d["parent"], d["direction"], d["step_scale"], d["candidates"]) for d in (after_gain, after_none)], [("best", "local", "small", 40), ("best", "local", "medium", 40)])
        self.assertEqual(solver.decide(self.see(7, [row(True, "small")]), [row(True, "small")])["candidates"], 7)
        done = solver.decide(self.see(0), [])
        self.assertEqual((done["action"], done["reason"], done["candidates"]), ("finish", "budget_limit", 0))
        self.assertEqual(evidence.stall([row(True, "medium"), row(False, "small"), row(False, "medium")]), 2)

    def test_what_a_decision_is_made_from(self):
        seen = self.see(120, [{"progress": True, "step_scale": "medium"}])
        self.assertEqual(sorted(seen), sorted(["task_id", "epoch", "revision", "round", "circle_mm", "official_mm", "baseline", "best", "last_trial", "remaining_search", "rounds_left", "used", "last_step", "allowed"]))
        self.assertEqual((seen["round"], seen["remaining_search"], seen["used"], seen["last_step"], seen["allowed"]), (2, 120, 64, "medium", "release.wrist_xy"))
        self.assertEqual(sorted(seen["best"]), ["carried", "final_xy_m", "lifted", "settled", "trial_id"])

    def test_a_decision_outside_the_allowed_ones_is_refused(self):
        seen, good = self.see(30), solver.decide(self.see(30), [])
        self.assertEqual(solver.check(good, seen), good)
        for change in ({"candidates": 31}, {"candidates": 0}, {"candidates": 41}, {"candidates": True}, {"candidates": "5"}, {"group": "fingers"}, {"phase": "grasp"},
                       {"step_scale": "large"}, {"direction": "up"}, {"parent": "kept"}, {"reason": "target_reached"}, {"action": "run_code"}, {"extra": 1},
                       {"action": "finish", "reason": "plateau"}, {"action": "ask_user", "reason": "placement_offset", "candidates": 0}):
            with self.assertRaises(PlayError, msg=str(change)):
                solver.check({**good, **change}, seen)
        with self.assertRaises(PlayError):
            solver.check({k: v for k, v in good.items() if k != "reason"}, seen)
        for ok in ({"action": "finish", "reason": "plateau", "candidates": 0}, {"action": "ask_user", "reason": "scope_limit", "candidates": 0}):
            self.assertEqual(solver.check({**good, **ok}, seen)["action"], ok["action"])


if __name__ == "__main__":
    unittest.main()
