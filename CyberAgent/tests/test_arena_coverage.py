"""Cross-object replay contracts. Only isolated fixture scores and a two-object MuJoCo run."""
import copy
import unittest
from unittest.mock import patch

import test_grasp_arena
from cyberstudio import grasp_arena as arena
from cyberstudio.play.level import physics_ready


FRAME_BYTES = 101 * 33 * 4
IDLE = "def plan(obs):\n    return [obs['q0']] * 200\n"


class CoverageReplay(unittest.TestCase):
    def setUp(self):
        # Use the request harness without starting a server or touching real scores.
        client = test_grasp_arena.ArenaTests()
        self.addCleanup(client.doCleanups)
        client.setUp()
        self.request = client.invoke
        for p in (patch.object(arena, "roster", return_value={"ladle": {}, "bottle-cap": {}}),
                  patch.object(arena, "edition", return_value="fixture")):
            p.start()
            self.addCleanup(p.stop)

    def get(self, endpoint, target="bottle-cap", wid="baseline", owner="ladle"):
        return self.request(f"/{endpoint}?object={owner}&id={wid}&target={target}")

    def record(self, source, wid="baseline"):
        row = arena.new_row("ladle", "Test", source, "baseline" if wid == "baseline" else "entry", wid=wid)
        # The trusted helpers below replace the program runner only. The model, simulation,
        # control limits, four test conditions, scoring and motion serialization stay real.
        from cyberstudio import arena_baseline

        def plan(sim, code):
            q = ([sim.start.tolist()] * 200 if code == IDLE
                 else arena_baseline.plan(sim.observe()))
            return sim.validate(q)

        with patch.object(arena, "program", side_effect=plan):
            row["coverage"] = arena.coverage(source)
        arena.store(row, {})
        return row

    def test_reject_ambiguous_queries_and_wrong_origins(self):
        url = "?object=ladle&id=baseline&target=bottle-cap"
        for base in ("/coverage", "/motion"):
            for tail in ("&target=ladle", "&robust=1", "&trial=1", "&path=other.bin"):
                with self.subTest(endpoint=base, tail=tail):
                    self.assertEqual(self.request(base+url+tail)[0]["status"], 400)
            self.assertEqual(self.request(base+url, headers={"Sec-Fetch-Site": "cross-site"})[0]["status"], 403)
            self.assertEqual(self.request(base+url, payload={})[0]["status"], 405)
        for url in ("/coverage?object=ladle&id=baseline", "/coverage?target=ladle&id=baseline",
                    "/coverage?object=ladle&target=ladle", "/coverage?object=ladle&id=../&target=ladle",
                    "/share?object=ladle&id=baseline&target=ladle&trial=5",
                    "/share?object=ladle&id=baseline&target=ladle&robust=1"):
            self.assertTrue(400 <= self.request(url)[0]["status"] < 500, url)

    def test_unscored_and_legacy_entries_are_read_only(self):
        row = arena.new_row("ladle", "Original", IDLE, "baseline", wid="baseline")
        row.update(verified=True, score={"held": 0, "trials": 20})
        clip = bytes(20 * FRAME_BYTES)
        row["clips"]["normal"] = arena.digest(clip)
        original = {"object": "bottle-cap", "held": 0, "trials": 4}
        with patch.object(arena, "program", side_effect=AssertionError("GET cannot run a submission")):
            for summary in (None, original, dict(original, invalid=True)):
                row["coverage"] = None if summary is None else {"rows": [summary]}
                arena.store(row, {"normal": clip})
                before = arena.read_work("ladle", "baseline")
                for endpoint in ("coverage", "motion"):
                    status = self.get(endpoint)[0]["status"]
                    self.assertEqual(status, 422 if summary and summary.get("invalid") else 404)
                self.assertEqual(arena.read_work("ladle", "baseline"), before)
                self.assertEqual(self.request("/motion?object=ladle&id=baseline")[1], clip)

    @unittest.skipUnless(physics_ready()[0], "Needs MuJoCo")
    def test_four_real_clips_include_misses_and_match_each_target_and_source(self):
        from cyberstudio import arena_baseline
        from cyberstudio.arena_sim import ArenaSim

        baseline = self.record((arena.PACKAGE / "arena_baseline.py").read_text())
        stationary = self.record(IDLE, "a"*16)
        # A cached trajectory is insufficient without a score for this exact entry.
        unscored = arena.new_row("ladle", "Not evaluated", IDLE, "draft", wid="c"*16)
        arena.store(unscored, {})
        paths = set()
        with patch.object(arena, "program", side_effect=AssertionError("GET must use saved trials")):
            for row in (baseline, stationary):
                for target in ("ladle", "bottle-cap"):
                    with self.subTest(program=row["id"], target=target):
                        meta, result = self.get("coverage", target, row["id"])
                        header, motion = self.get("motion", target, row["id"])
                        self.assertEqual((meta["status"], header["status"]), (200, 200))
                        self.assertEqual(len(motion), 4 * FRAME_BYTES)
                        paths.add(arena.coverage_motion(row, target))
                        self.assertEqual(result["object"], target)
                        self.assertEqual(result["digest"], row["digest"])
                        self.assertEqual(result["motion_sha256"], arena.digest(motion))
                        self.assertEqual(len(result["trials"]), 4)
                        summary = next(r for r in row["coverage"]["rows"] if r["object"] == target)
                        self.assertEqual(result["held"], summary["held"])
                        self.assertEqual(result["held"], sum(t["held"] for t in result["trials"]))
                        sim = ArenaSim(target)
                        self.assertEqual(result["base"], sim.base)
                        self.assertEqual(result["axis"], sim.axis)
                        if row is stationary:
                            q = sim.validate([sim.start.tolist()] * 200)
                            self.assertTrue(all(not t["held"] for t in result["trials"]))
                        else:
                            q = sim.validate(arena_baseline.plan(sim.observe()))
                        for i, (mu, xy, mass) in enumerate(arena.TRANSFER):
                            expected, poses = sim.trial(q, mu, xy, mass=mass)
                            self.assertEqual(result["trials"][i], dict(expected, mass=mass))
                            self.assertEqual(motion[i*FRAME_BYTES:(i+1)*FRAME_BYTES], poses.tobytes())
            self.assertEqual(len(paths), 4)
            # No fallback to the target's own program, even if it has the same id.
            for endpoint in ("coverage", "motion"):
                self.assertEqual(self.get(endpoint, owner="bottle-cap")[0]["status"], 404)
                self.assertEqual(self.get(endpoint, target="../")[0]["status"], 404)
                self.assertEqual(self.get(endpoint, wid="b"*16)[0]["status"], 404)
                self.assertEqual(self.get(endpoint, wid=unscored["id"])[0]["status"], 404)
            self.assertEqual(arena.read_work("ladle", "baseline"), baseline)

    @unittest.skipUnless(physics_ready()[0], "Needs MuJoCo")
    def test_saved_score_mismatch_or_modified_bytes_cannot_silently_replace_evidence(self):
        row = self.record(IDLE)
        clip = arena.coverage_motion(row, "bottle-cap")
        original = clip.read_bytes()
        wrong = copy.deepcopy(row)
        next(r for r in wrong["coverage"]["rows"] if r["object"] == "bottle-cap")["held"] = 4
        arena.store(wrong, {})
        for endpoint in ("coverage", "motion"):
            self.assertEqual(self.get(endpoint)[0]["status"], 409)
        self.assertEqual(clip.read_bytes(), original)
        self.assertEqual(arena.read_work("ladle", "baseline"), wrong)
        arena.store(row, {})
        clip.write_bytes(bytes([original[0] ^ 1]) + original[1:])
        self.assertEqual(self.get("motion")[0]["status"], 404)
        self.assertEqual(arena.read_work("ladle", "baseline"), row)
        self.assertEqual(self.get("motion", "ladle")[0]["status"], 200)
