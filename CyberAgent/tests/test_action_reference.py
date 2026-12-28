"""The action reference of the pipeline: the commands that make position servos reach a kinematic reference.
Checked on the CyberDex hand alone and on a made-up motion, so the tests need no recording."""
import sys
import unittest

import _env

PIPELINE = _env.ROOT / "tools" / "pipeline"
try:
    import mujoco  # noqa: F401
    import numpy as np
    import scipy.optimize
    if str(PIPELINE) not in sys.path:
        sys.path.insert(0, str(PIPELINE))
    import action_reference as ar
    import simenv
    from retarget import CYBERMIMIC_SRC
    MISSING = None if CYBERMIMIC_SRC.is_dir() else "the CyberDex model of CyberMimic is not next to this checkout"
except ImportError as error:                      # numpy, scipy and mujoco are needed by the pipeline only
    MISSING = f"the pipeline's dependencies are not installed: {error}"

BASE = [0.0, 0.0, 0.3]
STEPS = 90


def motion(hand, steps=STEPS):
    """A reference that starts moving at once: the wrist swings 4 cm and 0.3 rad at 1 Hz, every finger joint sweeps
    half of its range. Faster than the recorded grasp, so the lag of a plain position target is large."""
    t = np.arange(steps) * ar.DT
    finger = np.array([ar.joint_kind(n) == "finger" for n in hand.names])
    centre = np.where(finger, 0.5 * (hand.lo + hand.hi), 0.0)
    amp = np.where(finger, 0.25 * (hand.hi - hand.lo), [0.04 if n.startswith("wrist_t") else 0.3 for n in hand.names])
    phase = np.arange(hand.nv) * 0.7
    return centre + amp * (np.sin(2 * np.pi * t[:, None] + phase) - np.sin(phase))


@unittest.skipIf(MISSING, MISSING)
class ActionReferenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hand = ar.Hand("left", BASE)
        cls.q_ref = motion(cls.hand)
        cls.v_ref = ar.reference_velocity(cls.q_ref)
        cls.U_id = ar.inverse_dynamics(cls.hand, cls.q_ref, cls.v_ref)
        cls.solve = ar.ilqr(cls.hand, cls.q_ref, cls.U_id, cls.v_ref)

    def error(self, U):
        return ar.tracking_error(self.hand, self.hand.rollout(U, self.q_ref[0]), self.q_ref)

    def test_box_qp_agrees_with_bounded_least_squares(self):
        rng = np.random.default_rng(3)
        for _ in range(20):
            A = rng.normal(size=(12, 8)); b = rng.normal(size=12)
            lo = -rng.uniform(0.05, 0.6, 8); hi = rng.uniform(0.05, 0.6, 8)
            x, free, ok = ar.box_qp(A.T @ A, -A.T @ b, lo, hi, np.zeros(8))
            want = scipy.optimize.lsq_linear(A, b, bounds=(lo, hi), tol=1e-12).x
            self.assertTrue(ok)
            np.testing.assert_allclose(x, want, atol=1e-6)
            np.testing.assert_array_equal(free, (want > lo + 1e-9) & (want < hi - 1e-9))

    def test_box_qp_reports_a_matrix_that_is_not_positive_definite(self):
        _, _, ok = ar.box_qp(-np.eye(3), np.ones(3), -np.ones(3), np.ones(3), np.zeros(3))
        self.assertFalse(ok)

    def test_the_linearisation_predicts_a_small_change(self):
        hand, q = self.hand, self.q_ref
        rng = np.random.default_rng(5)
        x0 = np.concatenate([q[20], self.v_ref[20]]); u0 = self.U_id[21]
        def end(x, u):
            hand.reset(x[:hand.nv], x[hand.nv:]); hand.advance(u); return hand.state()
        hand.reset(x0[:hand.nv], x0[hand.nv:])
        A, B = hand.advance(u0, linearize=True)
        base = hand.state()
        np.testing.assert_allclose(base, end(x0, u0), atol=1e-9)
        dx = rng.normal(size=2 * hand.nv) * 1e-4; du = rng.normal(size=hand.nu) * 1e-4
        change = end(x0 + dx, u0 + du) - base
        self.assertLess(np.linalg.norm(change - A @ dx - B @ du), 0.02 * np.linalg.norm(change))

    def test_each_stage_tracks_closer_than_the_one_before(self):
        plain = self.error(np.clip(self.q_ref, self.hand.lo, self.hand.hi))["fingertip_mm"]["mean"]
        inverse = self.error(self.U_id)["fingertip_mm"]["mean"]
        refined = self.error(self.solve.U)["fingertip_mm"]["mean"]
        self.assertGreater(plain, 10.0)             # the lag this step is there to remove
        self.assertLess(inverse, plain / 10)
        self.assertLess(refined, inverse)
        self.assertLess(refined, 1.0)

    def test_ilqr_only_ever_lowers_the_cost(self):
        cost = self.solve.cost
        self.assertGreater(len(cost), 1)
        self.assertTrue(all(b < a for a, b in zip(cost, cost[1:])), cost)
        first = ar.tracking_cost(self.hand, self.hand.rollout(self.U_id, self.q_ref[0]), self.U_id, self.q_ref, self.v_ref)
        self.assertAlmostEqual(cost[0], first, delta=1e-6 * first)

    def test_the_commands_stay_in_range_and_reproduce_their_states(self):
        U = self.solve.U
        self.assertTrue(np.all(U >= self.hand.lo - 1e-12) and np.all(U <= self.hand.hi + 1e-12))
        np.testing.assert_allclose(self.hand.rollout(U, self.q_ref[0]), self.solve.X, atol=1e-9)

    def test_a_bound_on_the_commands_is_respected(self):
        hand = ar.Hand("left", BASE)
        j = hand.names.index("wrist_tx")
        reach = float(np.abs(self.U_id[:, j]).max())
        hand.lo[j], hand.hi[j] = -0.6 * reach, 0.6 * reach        # the inverse-dynamics commands now leave the box
        U0 = ar.inverse_dynamics(hand, self.q_ref, self.v_ref)
        solve = ar.ilqr(hand, self.q_ref, U0, self.v_ref, iterations=15)
        self.assertLessEqual(float(np.abs(solve.U[:, j]).max()), 0.6 * reach + 1e-12)
        self.assertGreater(ar.command_report(hand, solve.U, self.q_ref)["at_bound_share"], 0.0)
        self.assertLess(solve.cost[-1], solve.cost[0])

    def scene(self):
        """The motion next to a small box that the hand never touches."""
        tips, _, _ = self.hand.poses(self.q_ref)
        box = [[x, y, z] for x in (-0.01, 0.01) for y in (-0.01, 0.01) for z in (-0.01, 0.01)]
        ref = {"q_left": self.q_ref, "contact_l": np.zeros((STEPS, 5), bool), "tips_l": tips,
               "obj_pose": np.tile([0.4, 0.4, 0.01, 1.0, 0.0, 0.0, 0.0], (STEPS, 1))}
        return ref, {"hand_base": BASE, "object_vertices": box, "table_top_z": 0.0}

    def test_the_replay_follows_commands_and_is_unchanged_without_them(self):
        ref, meta = self.scene()
        run = lambda **kw: simenv.rollout(simenv.HandObjectEnv(ref, meta, "left", **kw), record=True)
        shipped, same = run(), run(commands=self.q_ref)
        np.testing.assert_array_equal(shipped["q"], same["q"])
        plain = run(wrist_kp=1.0, wrist_kv=1.0)
        action = run(commands=self.solve.U, wrist_kp=1.0, wrist_kv=1.0)
        want = self.hand.poses(self.q_ref)[0]
        off = lambda r: float(np.linalg.norm(self.hand.poses(r["q"][:STEPS])[0] - want, axis=2).mean() * 1000)
        self.assertGreater(off(plain), 10.0)
        self.assertLess(off(action), 1.0)
        # with nothing in its way the hand of the replay ends each step where the hand alone does
        np.testing.assert_allclose(action["q"][:STEPS], self.solve.X[:, :self.hand.nv], atol=1e-6)
        # past the last step the hand holds the last pose of the reference, not the last command
        np.testing.assert_allclose(action["q"][-1], self.q_ref[-1], atol=2e-3)

    def test_commands_of_another_shape_are_refused(self):
        ref, meta = self.scene()
        with self.assertRaises(ValueError):
            simenv.HandObjectEnv(ref, meta, "left", commands=self.q_ref[:-1])


if __name__ == "__main__":
    unittest.main()
