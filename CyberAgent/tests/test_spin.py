"""The sphere rotation of tools/physics/spin.py: the committed controller is 63 bytes, turns the ball in the hand
without losing it, and the pieces of the tool hold on their own."""
import json
import sys
import unittest

import _env

PHYSICS = _env.ROOT / "tools" / "physics"
try:
    import mujoco  # noqa: F401
    import numpy as np
    if str(PHYSICS) not in sys.path:
        sys.path.insert(0, str(PHYSICS))
    import spin
    MISSING = None
except ImportError as error:                      # numpy and mujoco are needed by the physics tools only
    MISSING = f"the physics tools' dependencies are not installed: {error}"


@unittest.skipIf(MISSING, MISSING)
class SpinTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scene = spin.Scene()
        cls.weights, cls.omega = spin.load(cls.scene)
        cls.spun = spin.rollout(cls.scene, cls.weights, 8.0, omega=cls.omega)

    def test_the_ball_starts_at_rest_on_the_open_hand(self):
        s = self.scene
        s.reset()
        self.assertLess(float(np.linalg.norm(s.rest_ball - spin.BALL_DROP)), 0.01)
        self.assertTrue(any(s.ball_geom in (int(c.geom[0]), int(c.geom[1])) for c in s.d.contact[:s.d.ncon]))
        hand_only = [c for c in s.d.contact[:s.d.ncon] if s.ball_geom not in (int(c.geom[0]), int(c.geom[1]))]
        self.assertEqual(hand_only, [], "the open hand must not touch itself")

    def test_fingers_cannot_pass_through_each_other(self):
        """Links of different fingers collide, so a search cannot cross them. Links of one finger do not."""
        m = self.scene.m
        def pair(a, b):
            ga, gb = m.geom(a).id, m.geom(b).id
            return bool(m.geom_contype[ga] & m.geom_conaffinity[gb] or m.geom_contype[gb] & m.geom_conaffinity[ga])
        self.assertTrue(pair("right_finger2_link4_col", "right_finger3_link4_col"))
        self.assertTrue(pair("right_finger1_link5_col", "right_finger2_link3_col"))
        self.assertTrue(pair("right_finger3_link3_col", "right_palm_link_col"))
        self.assertFalse(pair("right_finger2_link3_col", "right_finger2_link4_col"))
        self.assertFalse(pair("right_finger2_link1_col", "right_palm_link_col"))
        self.assertTrue(pair("ball_geom", "right_palm_link_col"))
        self.assertTrue(pair("ball_geom", "right_finger4_link4_col"))

    def test_the_controller_is_three_bytes_per_joint(self):
        doc = json.loads(spin.CONTROLLER.read_text())
        data = bytes.fromhex(doc["bytes"])
        self.assertEqual(doc["schema"], spin.SCHEMA)
        self.assertEqual(len(data), 3 * self.scene.m.nu)
        self.assertEqual(len(data), 63)
        self.assertEqual(spin.to_bytes(self.scene, self.weights), data, "decoding and encoding must give the same bytes")
        self.assertTrue(np.all(self.weights[0] >= self.scene.lo - 1e-9) and np.all(self.weights[0] <= self.scene.hi + 1e-9))
        self.assertLessEqual(float(np.abs(self.weights[1:]).max()), spin.AMPLITUDE + 1e-9)

    def test_bytes_round_trip_within_one_step(self):
        s = self.scene
        rng = np.random.default_rng(0)
        w = np.stack([rng.uniform(s.lo, s.hi), rng.uniform(-0.5, 0.5, s.m.nu), rng.uniform(-0.5, 0.5, s.m.nu)])
        back = spin.from_bytes(s, spin.to_bytes(s, w))
        self.assertLess(float(np.abs(back[0] - w[0]).max()), float((s.hi - s.lo).max()) / 255 / 2 + 1e-9)
        self.assertLess(float(np.abs(back[1:] - w[1:]).max()), spin.AMPLITUDE / 127 / 2 + 1e-9)

    def test_the_command_is_open_loop(self):
        """The targets depend on time alone and repeat with the period of the one frequency."""
        period = 2 * np.pi / self.omega
        a = spin.command(self.weights, 0.3, self.omega)
        self.assertTrue(np.allclose(a, spin.command(self.weights, 0.3 + period, self.omega)))
        self.assertTrue(np.allclose(spin.command(self.weights, 0.0, self.omega), self.weights[0] + self.weights[2]))

    def test_the_ball_turns_and_stays_in_the_hand(self):
        r = self.spun
        self.assertIsNone(r["lost_at_s"], "the ball left the hand")
        self.assertEqual(r["seconds"], 8.0)
        self.assertGreater(r["turns"], 3.0, "less than 3 turns about the vertical in 8 s")
        self.assertLess(r["no_contact"], 0.05)
        self.assertLess(r["depth_mm"], 1.5, "the fingers press into the ball deeper than the contact model is good for")
        self.assertLess(r["drift_mm"], spin.OUT_OF_HAND * 1000)

    def test_holding_still_does_not_turn_the_ball(self):
        """The turning comes from the sine and cosine weights: the offsets alone hold the ball and turn it no further."""
        still = self.weights.copy()
        still[1:] = 0.0
        r = spin.rollout(self.scene, still, 8.0, omega=self.omega)
        self.assertLess(abs(r["turns"]), 0.25)
        self.assertGreater(self.spun["turns"], 6 * abs(r["turns"]))

    def test_a_run_repeats_exactly(self):
        again = spin.rollout(self.scene, self.weights, 8.0, omega=self.omega)
        self.assertEqual(again["turns"], self.spun["turns"])

    def test_a_lost_ball_is_reported_and_charged(self):
        s = self.scene
        throw = np.zeros((3, s.m.nu))
        throw[0] = s.flexed * 0.9                    # the fist closes under the ball and pushes it out
        r = spin.rollout(s, throw, 3.0)
        self.assertIsNotNone(r["lost_at_s"])
        self.assertLess(r["seconds"], 3.0)
        self.assertLess(spin.score(r, 3.0), spin.score(self.spun, 8.0) - 2.0)

    def test_the_search_improves_on_its_first_guess(self):
        """Twelve generations of the first stage, in this process: enough to turn the ball more than holding still."""
        s = self.scene
        x0 = spin.first_guess(s).ravel()
        fun = lambda xs: [spin._evaluate((x, 2.0, [(0.0, 0.0, 0.0)], (spin.BALL_MU,))) for x in xs]
        base = fun([x0])[0]
        x, f = spin.cma_es(fun, x0, 0.12, 12, 16, seed=0, log=None)
        self.assertGreater(f, base + 0.5)

    def test_cma_es_finds_the_top_of_a_hill(self):
        target = np.linspace(-1, 1, 8)
        x, f = spin.cma_es(lambda xs: [-float(np.sum((x - target) ** 2)) for x in xs], np.zeros(8), 0.5, 120, 16, seed=1, log=None)
        self.assertLess(float(np.abs(x - target).max()), 1e-3)


if __name__ == "__main__":
    unittest.main()
