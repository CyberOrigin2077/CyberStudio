import json
import shutil
import tempfile
import unittest
from pathlib import Path

import _env  # noqa: F401  (sets the home folder before the package loads)
from cyberstudio.backends.mimic import mimic_root, training_plan
from cyberstudio.engine import CYBERHUB_SKILLS, POLICY_ORDER, TASK_ID, estimate_practice, run_cem_practice
from cyberstudio.skillpack import HUB_ROOT, SkillPackage, SkillPackageError, hub_fingerprint, load_hub, sha256_file

WITH_REFERENCE = ("assembling-christmas", "cut-tape", "open-box")
STANDALONE = ("spray-bottle",)   # skills outside the chain: a reference and a training task, no stage and no practice model


class HubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.hub = load_hub()

    def test_every_package_is_valid(self):
        for sid, pkg in self.hub.items():
            self.assertEqual(pkg.validate(deep=True), [], sid)

    def test_hub_contents(self):
        self.assertEqual(len(self.hub), 9)
        task = self.hub[TASK_ID].manifest
        self.assertEqual(task["kind"], "task")
        self.assertEqual(task["policies"], list(POLICY_ORDER))
        self.assertEqual(len(task["policies"]), 7)
        self.assertEqual(len(task["stage_defs"]), 12)
        self.assertEqual(set(task["policies"]) | {TASK_ID} | set(STANDALONE), set(self.hub))
        self.assertEqual([s for s, v in CYBERHUB_SKILLS.items() if v["standalone"]], list(STANDALONE))

    def test_embodiment_is_23_dof_per_hand(self):
        for sid, pkg in self.hub.items():
            emb = pkg.manifest["embodiment"]
            self.assertEqual(emb["dof_per_hand"], 23, sid)
            self.assertEqual(emb["robot"], "cyberdex-v1", sid)

    def test_engine_reads_skills_from_the_hub(self):
        self.assertEqual(list(CYBERHUB_SKILLS), list(self.hub))
        for sid in WITH_REFERENCE:
            self.assertIn("teacher_replay", CYBERHUB_SKILLS[sid]["evidence"])
        self.assertNotIn("teacher_replay", CYBERHUB_SKILLS["glue-base"]["evidence"])

    def test_references_open_and_match_their_hash(self):
        self.assertEqual(sorted(s for s, p in self.hub.items() if p.reference_path), sorted(WITH_REFERENCE + STANDALONE))
        for sid in WITH_REFERENCE:
            pkg = self.hub[sid]
            ref = pkg.reference()
            self.assertEqual(pkg.manifest["reference"]["sha256"], sha256_file(pkg.reference_path))
            self.assertEqual(pkg.manifest["reference"]["evidence"], "teacher_replay")
            self.assertGreater(ref.steps, 100)
            self.assertAlmostEqual(ref.dt, 0.02, places=4)
            self.assertEqual(sorted(ref.hands), ["left", "right"])
            self.assertEqual(ref.width("obj_internal"), 44)
            self.assertEqual(len(ref.row("obj_pose", 0)), 7)
            frames = ref.frames(stride=8, keys=["obj_pose", "obj_state"])
            self.assertEqual(len(frames["obj_pose"]), len(frames["obj_state"]))

    def test_spray_reference_is_motion_only_and_says_so(self):
        pkg = self.hub["spray-bottle"]
        info, ref = pkg.manifest["reference"], pkg.reference()
        self.assertEqual(info["evidence"], "kinematic_reference")
        self.assertEqual(CYBERHUB_SKILLS["spray-bottle"]["evidence"], ["kinematic_reference"])
        self.assertEqual(info["sha256"], sha256_file(pkg.reference_path))
        self.assertEqual((ref.hands, ref.steps, ref.duration_s), (["right"], 1100, 22.0))
        self.assertEqual(pkg.manifest["embodiment"]["hands"], ["right"])
        # Commanded and reached joints are the same numbers: no simulator produced this file.
        self.assertTrue(all(ref.row("q_right", k) == ref.row("qs_right", k) for k in range(0, ref.steps, 50)))
        self.assertIs(info["scene"]["bottle"]["estimated"], True)
        self.assertIn("estimate", info["note"])
        self.assertNotIn("tool_pts", ref.frames(stride=50))   # an empty array is not sent to the page

    def test_standalone_skill_is_planned_not_practiced(self):
        for call in (estimate_practice, run_cem_practice):
            with self.assertRaisesRegex(ValueError, "not part of the Assembling Christmas chain"):
                call("spray-bottle")
        plan = training_plan("spray-bottle")
        cmds = [s["cmd"] for s in plan["steps"]]
        self.assertEqual(plan["task_id"], "Dex-Ego-Spray")
        self.assertIn("uv run python scripts/ego/train.py Dex-Ego-Spray --env.scene.num-envs 2048", cmds)
        self.assertTrue(any(c.startswith("TASK=Dex-Ego-Spray CKPT=<checkpoint.pt> HAND=right") and "scripts/ego/eval_track_hand.py" in c for c in cmds))
        self.assertIn("expect it to fall short", plan["steps"][1]["what"])

    def test_chain_reference_covers_only_the_recorded_stages(self):
        ref = self.hub[TASK_ID].manifest["reference"]
        self.assertEqual(ref["covers_stages"], ["cut-tape", "stow-knife", "open-box"])

    def test_references_equal_the_cybermimic_source(self):
        if mimic_root() is None:
            self.skipTest("CyberMimic checkout not found next to this package")
        for sid in WITH_REFERENCE + STANDALONE:
            self.assertIs(training_plan(sid)["reference_in_sync"], True, sid)

    def test_fingerprint_is_stable(self):
        self.assertEqual(hub_fingerprint(), hub_fingerprint())
        self.assertRegex(hub_fingerprint(), r"^[0-9a-f]{64}$")


class BrokenPackageTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cyberstudio-hub-"))
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        shutil.copytree(HUB_ROOT / "cut-tape", self.tmp / "cut-tape")
        self.manifest = self.tmp / "cut-tape" / "skill.json"

    def edit(self, **changes):
        doc = json.loads(self.manifest.read_text(encoding="utf-8"))
        doc.update(changes)
        self.manifest.write_text(json.dumps(doc), encoding="utf-8")
        return SkillPackage(self.tmp / "cut-tape")

    def test_copy_is_valid_before_it_is_broken(self):
        self.assertEqual(SkillPackage(self.tmp / "cut-tape").validate(), [])

    def test_unreadable_manifest_is_rejected(self):
        self.manifest.write_text("{not json", encoding="utf-8")
        with self.assertRaises(SkillPackageError):
            SkillPackage(self.tmp / "cut-tape")

    def test_missing_manifest_is_rejected(self):
        self.manifest.unlink()
        with self.assertRaises(SkillPackageError):
            SkillPackage(self.tmp / "cut-tape")

    def test_wrong_schema_and_id_are_reported(self):
        problems = self.edit(schema="something/v9", id="other-name").validate()
        self.assertTrue(any("schema" in p for p in problems), problems)
        self.assertTrue(any("does not match folder name" in p for p in problems), problems)

    def test_changed_reference_file_is_reported(self):
        ref = self.tmp / "cut-tape" / "reference.npz"
        data = bytearray(ref.read_bytes())
        data[len(data) // 2] ^= 0xFF
        ref.write_bytes(bytes(data))
        problems = SkillPackage(self.tmp / "cut-tape").validate()
        self.assertTrue(any("sha256" in p for p in problems), problems)

    def test_reference_outside_the_package_is_reported(self):
        (self.tmp / "elsewhere.npz").write_bytes(b"x")
        doc = json.loads(self.manifest.read_text(encoding="utf-8"))
        problems = self.edit(reference=dict(doc["reference"], path="../elsewhere.npz")).validate()
        self.assertTrue(any("inside the package" in p for p in problems), problems)

    def test_skill_without_any_backing_is_reported(self):
        problems = self.edit(reference=None, training=None, surrogate=None).validate()
        self.assertTrue(any("at least one of" in p for p in problems), problems)


if __name__ == "__main__":
    unittest.main()
