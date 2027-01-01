"""Arena simulation compatibility, per-object starts and isolation of trial perturbations."""
import json
import unittest
from unittest.mock import patch

import _env
from cyberstudio.play.level import physics_ready


@unittest.skipUnless(physics_ready()[0], "Requires MuJoCo and NumPy")
class ArenaSimulation(unittest.TestCase):
    def test_same_program_fits_every_admitted_object(self):
        from cyberstudio.arena_baseline import plan
        from cyberstudio.arena_sim import ArenaSim, objects
        from cyberstudio.attributes import catalog

        members = objects()
        roster = json.loads((catalog.ASSETS / "library-grasps.json").read_bytes())["objects"]
        self.assertEqual([item["slug"] for item in members], [item["slug"] for item in roster])
        self.assertTrue(members)
        for member in members:
            with self.subTest(member["slug"]):
                self.assertNotIn("archive", member)
                sim = ArenaSim(member["slug"])
                obs = sim.observe()
                self.assertEqual(obs, json.loads(json.dumps(obs, allow_nan=False)))
                self.assertEqual(obs["wrist_base_world"], sim.base)
                self.assertEqual(obs["mass_g"], member["mass_g"])
                self.assertEqual(len(obs["q0"]), 26)
                self.assertFalse({"id", "object", "slug", "asset_id", "name", "starts", "score"} & obs.keys())
                self.assertTrue(min(obs["size_mm"]) > 0)
                self.assertTrue(obs["surface"])
                self.assertEqual(len(sim.axis), 3)
                self.assertEqual(sim.penetration(), 0)
                self.assertEqual(sim.validate(plan(obs)).shape, (200, 26))
        with self.assertRaises(ValueError):
            ArenaSim("missing-asset")

    def test_default_ladle_reproduces_legacy_judge_at_each_step(self):
        import numpy as np
        from cyberstudio.free_sim import Simulator
        from cyberstudio.arena_baseline import plan
        from cyberstudio.arena_sim import ArenaSim
        old, new = Simulator(), ArenaSim("ladle")
        q = new.validate(plan(new.observe()))
        for mu, offset in [(.3, (3, 3)), (.5, (0, 0))]:
            result, poses = new.trial(q, mu, offset)
            previous, original = old.trial(q, mu, offset)
            self.assertEqual(result, previous)
            self.assertEqual(poses.shape, (101, 33))
            self.assertEqual(poses.tobytes(), original.tobytes())
            self.assertTrue(np.isfinite(poses).all())

    def test_scaling_mass_preserves_inertia_ratios_and_resets_exactly(self):
        import numpy as np
        from cyberstudio.arena_baseline import plan
        from cyberstudio.arena_sim import ArenaSim
        from cyberstudio.free_sim import Simulator
        sim = ArenaSim("ladle")
        obs = sim.observe()
        q = sim.validate(plan(obs))
        trial = (q, .3, (3, 3))
        before, original = sim.trial(*trial)
        model, body = sim.s.m, sim.s.ob
        with patch.object(Simulator, "trial", return_value=None) as run:
            def inspect(instance, *args):
                self.assertAlmostEqual(instance.s.m.body_mass[body], 1.5 * model.body_mass[body])
                np.testing.assert_allclose(instance.s.m.body_inertia[body], 1.5 * model.body_inertia[body])
                raise InterruptedError
            run.side_effect = inspect
            with self.assertRaises(InterruptedError):
                sim.trial(*trial, mass=1.5)
        self.assertIs(model, sim.s.m)
        _, heavier = sim.trial(*trial, mass=1.5)
        self.assertFalse(np.array_equal(heavier, original))
        _, shifted = sim.trial(q, .3, (-3, 3))
        self.assertAlmostEqual(shifted[0, 26] - original[0, 26], -.006)
        self.assertEqual(sim.observe(), obs)
        after, replay = sim.trial(*trial)
        self.assertEqual(before, after)
        self.assertEqual(replay.tobytes(), original.tobytes())
        for invalid in [0, -1, float("nan"), float("inf")]:
            with self.assertRaises(ValueError):
                sim.trial(*trial, mass=invalid)
