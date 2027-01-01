"""The tree base in the Pinch viewer and the one scored by MuJoCo share a body frame."""
import hashlib
import json
from pathlib import Path
import unittest
from xml.etree import ElementTree as ET

import _env
from cyberstudio.play.level import load_level, physics_ready

ASSETS = Path(_env.ROOT) / "cyberstudio/web/assets"


class TreeBaseTests(unittest.TestCase):
    def test_single_rigid_body_with_separate_visual_and_contact_shapes(self):
        level = load_level()
        model = ET.fromstring(level.model_xml())
        obj = model.find("./worldbody/body[@name='object']")
        self.assertAlmostEqual(float(obj.find("inertial").get("mass")), level.doc["object"]["mass_kg"])
        visuals = obj.findall("geom[@group='2']")
        self.assertEqual([g.get("mesh") for g in visuals], ["base_red", "base_white", "base_gold"])
        self.assertTrue(all(g.get("contype") == g.get("conaffinity") == "0" for g in visuals))
        self.assertEqual({g.get("name") for g in obj.findall("geom[@group='3']")},
                         {"object", "base_col_foot", "base_col_peg"})
        self.assertIsNone(model.find("./asset/mesh[@name='object_mesh']"))

    def test_materials_cover_the_complete_visual_mesh(self):
        head = json.loads((ASSETS / "scribe/scribe-twin.json").read_text())
        binary = (ASSETS / "scribe/scribe-twin.bin").read_bytes()
        self.assertEqual(hashlib.sha256(binary).hexdigest(), head["bin_sha256"])
        self.assertEqual(load_level().doc["model"]["sha256"], head["robot"]["model_sha256"])
        obj = head["object"]
        self.assertEqual([p["name"] for p in obj["parts"]], ["red", "white", "gold"])
        self.assertEqual(obj["faces"]["shape"], [11508, 3])
        offset = 0
        for p in obj["parts"]:
            self.assertEqual(p["start"], offset)
            offset += p["count"]
        self.assertEqual(offset, 3 * obj["faces"]["shape"][0])
        self.assertEqual(obj["trackedVisual"]["shape"], obj["recorded"]["shape"])
        self.assertNotEqual(obj["trackedVisual"]["offset"], obj["recorded"]["offset"])

    @unittest.skipUnless(physics_ready()[0], "Requires NumPy and MuJoCo")
    def test_contact_geometry_and_replays(self):
        from cyberstudio.play import sim, run
        import numpy as np
        level = load_level()
        env = sim.LevelEnv(level)
        for name in ("object", "base_col_foot", "base_col_peg"):
            self.assertIn(env.model.geom(name).id, env.obj_geoms)
        env.reset()
        self.assertFalse(env.contacts()[0].any())
        report = json.loads((ASSETS / "play/wuji-contacts.json").read_text())
        self.assertEqual(report["model_sha256"], level.doc["model"]["sha256"])
        for mu,key in ((0.3, "model"), (0.7, "fit")):
            saved = report["runs"][key]
            self.assertEqual(saved["checks"], level.doc["score"]["checks"])
            rollout = sim.rollout(env, None, sim.Scenario(pad_friction=mu), record=True)
            verdict = run.judge(rollout, saved["checks"])
            self.assertEqual(verdict["ok"], saved["cell"]["ok"])
            self.assertAlmostEqual(rollout["lift_m"] * 1000, saved["cell"]["lift_mm"], delta=0.06)
            self.assertTrue(np.isfinite(rollout["record"]["object"]).all())
            self.assertTrue(rollout["record"]["contact"][:, :3].any(axis=0).all())
