"""Check the shipped object-library benchmark and replays without running MuJoCo."""

from collections import Counter
import gzip
import hashlib
import itertools
import json
import math
from statistics import median
import struct
import unittest

import _env
from cyberstudio import object_trial
from cyberstudio.attributes import catalog, library, spec
from cyberstudio.play.level import load_level


ASSETS = catalog.ASSETS
POSE = struct.Struct("<33f")  # floating wrist + 20 finger joints + free object (xyz and wxyz)
CONDITIONS = list(itertools.product(spec.PAD_FRICTION, spec.SCORE_STARTS_MM))


class LibraryMatrixTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads((ASSETS / "library-grasps.json").read_text(encoding="utf-8"))
        cls.rows = cls.doc["objects"]

    def test_uses_the_current_library_hand_and_scoring_protocol(self):
        doc = self.doc
        self.assertEqual(doc["schema"], "cyberstudio.library-grasps/v1")
        self.assertEqual((doc["evidence"], doc["setting"]), ("sim", "first_feasible"))
        self.assertEqual((doc["hand"], doc["protocol"]), (object_trial.HAND, library.PROTOCOL))
        self.assertEqual(doc["evaluator"], catalog.fingerprint())
        self.assertEqual(doc["model"], hashlib.sha256(load_level().model_xml().encode()).hexdigest())
        hand = json.loads((ASSETS / "matrix-view-hand.json").read_text(encoding="utf-8"))
        self.assertEqual((hand["model"], hand["model_sha256"]), ("wuji22-left", doc["model"]))
        joints = [joint[0] for body in hand["bodies"] for joint in body["joints"]]
        self.assertEqual(sorted(joints), list(range(26)))
        self.assertEqual(doc["attributes"], spec.ATTRIBUTES)
        self.assertEqual(doc["pad_friction"], list(spec.PAD_FRICTION))
        self.assertEqual(doc["starts_mm"], list(map(list, spec.SCORE_STARTS_MM)))
        self.assertEqual((len(doc["pad_friction"]), len(doc["starts_mm"])), (4, 5))
        self.assertTrue(set(spec.SCORE_STARTS_MM).isdisjoint(spec.SEARCH_STARTS_MM))
        self.assertEqual(doc["hold_s"], dict(spec.PHASES)["hold"] * spec.STEP_S)
        self.assertEqual(doc["lift_mm"], spec.LIFT * 1000)
        self.assertAlmostEqual(doc["min_rise_mm"], spec.LIFT * spec.RISE_SHARE * 1000)
        self.assertEqual(doc["drift_mm"], spec.DRIFT * 1000)
        self.assertEqual(doc["speed_mm_s"], spec.SPEED * 1000)
        self.assertEqual(doc["max_turn_deg"], spec.TURN)

    def test_unique_objects_and_grasps_with_reasons_for_omissions(self):
        slugs = [row["slug"] for row in self.rows]
        self.assertEqual(len(slugs), len(set(slugs)))
        self.assertEqual(len(slugs), 24)
        ids = {a["id"] for a in spec.ATTRIBUTES}
        self.assertEqual(len(ids), 24)
        for row in self.rows:
            slug = row["slug"]
            with self.subTest(object=slug):
                item = library.ITEMS[slug]
                self.assertFalse(item["issue"])
                for key in ("category", "asset_id", "thumb", "name", "name_zh"):
                    self.assertEqual(row[key], item[key])
                # Recompute the version with the recorded engine, even on a machine with no MuJoCo.
                key = (library.PROTOCOL, self.doc["evaluator"], library.digest(slug), self.doc["engine"]["mujoco"])
                self.assertEqual(row["version"], hashlib.sha256(json.dumps(key, separators=(",", ":")).encode()).hexdigest())
                tested = [cell["attribute"] for cell in row["cells"]]
                self.assertTrue(tested)
                self.assertEqual(len(tested), len(set(tested)))
                self.assertLessEqual(set(tested), ids)
                self.assertEqual(set(row["unavailable"]), ids - set(tested))
                self.assertLessEqual(set(row["unavailable"].values()), set(spec.REASONS))
                for cell in row["cells"]:
                    self.assertIn((cell["depth_mm"], cell["squeeze_mm"]), object_trial.SETTINGS)
                    self.assertEqual(len(cell["base"]), 7)
                    self.assertEqual(len(cell["axis"]), 3)
                    self.assertAlmostEqual(math.hypot(*cell["base"][3:]), 1, places=5)
                    self.assertAlmostEqual(math.hypot(*cell["axis"]), 1, places=5)

    def test_trial_order_and_scores_from_individual_outcomes(self):
        by_friction, by_start, by_shape = Counter(), Counter(), Counter()
        cells = held = clean = trials = 0
        for row in self.rows:
            for cell in row["cells"]:
                with self.subTest(object=row["slug"], grasp=cell["attribute"]):
                    samples = cell["trials"]
                    self.assertEqual([(s["pad_friction"], tuple(s["start_mm"])) for s in samples], CONDITIONS)
                    successes = [s for s in samples if s["held"]]
                    stages = Counter(s["stage"] for s in samples)
                    self.assertLessEqual(stages.keys(), set(spec.STAGES))
                    for s in samples:
                        self.assertIs(s["held"], s["stage"] == "held")
                        self.assertIsInstance(s["clean"], bool)
                        if s["held"]:
                            self.assertTrue(s["lifted"])
                            # The source compares full precision, then rounds to tenths for display.
                            self.assertGreaterEqual(s["rise_mm"], self.doc["min_rise_mm"])
                            self.assertLessEqual(s["drift_mm"], self.doc["drift_mm"])
                            self.assertLessEqual(s["speed_mm_s"], self.doc["speed_mm_s"])
                        if s["clean"]:
                            self.assertTrue(s["held"])
                            self.assertLessEqual(s["turn_deg"], self.doc["max_turn_deg"])
                        by_friction[s["pad_friction"]] += s["held"]
                        by_start[tuple(s["start_mm"])] += s["held"]
                        by_shape[cell["attribute"].split(".")[0]] += s["held"]
                    score = cell["score"]
                    self.assertEqual(score["stages"], stages)
                    self.assertEqual(score["trials"], len(samples))
                    self.assertEqual(score["held"], len(successes))
                    self.assertEqual(score["clean"], sum(s["clean"] for s in samples))
                    self.assertEqual(score["by_friction"], [
                        sum(s["held"] for s in samples if s["pad_friction"] == mu) for mu in spec.PAD_FRICTION
                    ])
                    for key in ("grip_n", "turn_deg"):
                        expected = round(median(s[key] for s in successes), 1) if successes else None
                        self.assertEqual(score[key], expected)
                    cells += 1
                    trials += len(samples)
                    held += score["held"]
                    clean += score["clean"]
        self.assertEqual(self.doc["totals"], dict(objects=len(self.rows), cells=cells, trials=trials, held=held, clean=clean))
        self.assertEqual((cells, trials, held, clean), (282, 5640, 610, 574))
        self.assertEqual([by_friction[mu] for mu in spec.PAD_FRICTION], [112, 120, 159, 219])
        self.assertEqual([by_start[xy] for xy in spec.SCORE_STARTS_MM], [127, 114, 126, 116, 127])
        self.assertEqual(by_shape, {"pinch2": 183, "tripod": 202, "pinch5": 225})

    def test_every_replay_matches_the_condition_and_measured_rise(self):
        doc = self.doc
        self.assertEqual((doc["frames"], doc["nq"], doc["dt"]), (101, 33, 0.04))
        self.assertAlmostEqual((doc["frames"] - 1) * doc["dt"], sum(n for _, n in spec.PHASES) * spec.STEP_S)
        size = doc["frames"] * POSE.size
        for row in self.rows:
            with self.subTest(object=row["slug"]):
                self.assertEqual(row["motion"], f"matrix-{row['slug']}.bin")
                path = ASSETS / row["motion"]
                self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(), row["sha256"])
                self.assertEqual(row["uncompressed_bytes"], len(row["cells"]) * len(CONDITIONS) * size)
                with gzip.open(path, "rb") as replay:
                    origin = None
                    for cell in row["cells"]:
                        self.assertEqual(cell["offset"], replay.tell(), cell["attribute"])
                        for index, trial in enumerate(cell["trials"]):
                            data = replay.read(size)
                            self.assertEqual(len(data), size)
                            self.assertTrue(all(all(map(math.isfinite, frame)) for frame in POSE.iter_unpack(data)))
                            start = POSE.unpack_from(data)
                            end = POSE.unpack_from(data, size - POSE.size)
                            far = any(math.dist(start[26:29], frame[26:29]) > 1 for frame in POSE.iter_unpack(data))
                            self.assertEqual(index in cell["over_1m"], far)
                            xy = [1000 * p - d for p, d in zip(start[26:28], trial["start_mm"])]
                            if origin is None:
                                origin = xy
                            self.assertLess(math.dist(xy, origin), 0.001)
                            # The score rounds to 0.1 mm. Each stored height is a float32,
                            # so include half a float32 ULP for each endpoint (in mm).
                            error = sum(math.ldexp(1., math.frexp(abs(z))[1] - 25)
                                        for z in (end[28], start[28]) if z)
                            self.assertAlmostEqual((end[28] - start[28]) * 1000, trial["rise_mm"],
                                                   delta=0.05 + 1000 * error + 1e-9)
                    self.assertEqual(replay.tell(), row["uncompressed_bytes"])
                    self.assertEqual(replay.read(1), b"")
