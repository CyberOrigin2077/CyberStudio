"""Library integration, separation from archived runs and model identity."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import _env
from cyberstudio import object_trial
from cyberstudio.attributes import library, spec
from cyberstudio.play import level


class GraspLibrary(unittest.TestCase):
    def test_model_mismatch_is_rejected_before_stepping(self):
        active = level.load_level()
        self.assertEqual(active.doc["model"]["hardware"],"Wuji Hand 2.2 left")
        self.assertEqual(len(active.doc["control"]["joints"]),26)
        self.assertEqual(active.problems(),[])
        xml = active.model_xml()
        self.assertIn("l_thumb_tip_sensor_frame",xml)
        self.assertNotIn("left_finger1_joint5",xml)
        with tempfile.TemporaryDirectory() as tmp:
            active.dir=Path(tmp)
            (active.dir/"model.xml").write_text(xml.replace("left_finger1_pad","flipped_thumb"))
            with self.assertRaises(level.PlayError):
                active.model_xml()

    def test_optional_new_id_does_not_need_a_hardcoded_challenge(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"registry.json").write_text("[]")
            (root/"kitchen/objects").mkdir(parents=True)
            (root/"kitchen/manifest.json").write_text(json.dumps({"objects":[
                {"id":"test_cup","body_ids":["cup"],"name":"Cup","mass_kg":.1},
                {"id":"other","body_ids":["handle","base"]},
                {"id":"../invalid"},
            ]}))
            self.assertEqual(library.entries(root)["kitchen-test-cup"]["issue"],"missing")
            with zipfile.ZipFile(root/"kitchen/objects/test_cup.zip","w") as z:
                z.writestr("sample/model.xml","<mujoco/>")
            items=library.entries(root)
            self.assertEqual(set(items),{"kitchen-test-cup","kitchen-other"})
            self.assertEqual(items["kitchen-other"]["issue"],"multi")
            self.assertEqual(items["kitchen-test-cup"]["mass_g"],100)
            self.assertEqual(library.key("kitchen-test-cup"),"KitchenTestCup")

    def test_no_alias_or_archive_fallback(self):
        self.assertEqual(library.ITEMS["bottle"]["category"],"library")
        self.assertEqual(library.ITEMS["pet-bottle"]["asset_id"],"bottle")
        self.assertNotEqual(library.ITEMS["wok-spatula"]["archive"],library.ITEMS["spatula"]["archive"])
        self.assertFalse(library.public(library.ITEMS["bread"])["available"])
        with self.assertRaises(ValueError):
            object_trial.handle({"object":["missing-example"]})
        self.assertFalse(set(spec.SEARCH_STARTS_MM)&set(spec.SCORE_STARTS_MM))

    def test_auto_records_failure_instead_of_skipping_to_another_object(self):
        objects = {n:dict(issue=issue) for n,issue in [("a","soft"),("b",""),("c",""),("d","")]}
        with tempfile.TemporaryDirectory() as tmp, patch.object(object_trial,"OBJECTS",objects), \
             patch.object(object_trial,"physics_ready",return_value=(True,"")), \
             patch.object(object_trial,"_folder",side_effect=lambda k:Path(tmp)/k), \
             patch.object(object_trial,"_options",side_effect=[([], "grasp"),([{}],"")]) as options, \
             patch.object(object_trial.picking,"search",return_value=({},{"candidates":1})), \
             patch.object(object_trial,"_score",return_value={"score":{"held":0}}) as measured:
            key, result=object_trial._auto("auto")
            self.assertEqual(key,"c")
            self.assertEqual(result["score"]["held"],0)
            self.assertEqual(options.call_count,2)
            measured.assert_called_once()
            self.assertEqual([r["object"] for r in measured.call_args.kwargs["search"]["skipped"]], ["a","b"])
