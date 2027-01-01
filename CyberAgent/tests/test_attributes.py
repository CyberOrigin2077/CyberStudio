"""Archived grasp matrix, compatibility reruns and the Wuji Hand 2.2 library entry."""

import json
import subprocess
import sys
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

import _env
from cyberstudio.attributes import catalog, library, spec
from cyberstudio.play.level import EVIDENCE, INSTALL_HINT, PlayError, physics_ready

ARCHIVED_JUDGE = "c38bc4d27f49968843af9a65e8f07d8b7135f59e2cf5f3241a80e3940a22173e"
PHYSICS = physics_ready()[0]
NEEDS = "running a cell needs numpy and mujoco"
RAN = ("bottle-cap", "tripod.top.narrow.centre")     # a cell the search improved
NOT_TRIED = ("plate", "pinch2.top.narrow.centre")    # a cell that cannot be tried


class MatrixTests(unittest.TestCase):
    """What holds on any Python: the standard library is enough to read the matrix and to count it."""

    @classmethod
    def setUpClass(cls):
        cls.doc = catalog.load()
        cls.totals = catalog.totals(cls.doc)
        cls.cells = [(o["id"], aid, c) for o in cls.doc["objects"] for aid, c in o["cells"].items()]

    def test_the_matrix_is_every_object_by_every_attribute(self):
        doc = self.doc
        self.assertEqual((doc["schema"], doc["layer"], doc["evidence"]), (spec.SCHEMA, "pick", EVIDENCE))
        ids = [a["id"] for a in doc["attributes"]]
        self.assertEqual(ids, [a["id"] for a in spec.ATTRIBUTES])
        self.assertEqual(len(set(ids)), len(spec.SHAPES) * 8)
        for a in doc["attributes"]:
            self.assertEqual(a["id"], f"{a['shape']}.{a['approach']}.{a['axis']}.{a['region']}")
            self.assertEqual(a["hands"], 1)
        self.assertEqual([o["id"] for o in doc["objects"]], list(spec.OBJECT_IDS))
        self.assertEqual(set(catalog.NAMES), set(spec.OBJECT_IDS))
        for o in doc["objects"]:
            self.assertEqual(list(o["cells"]), ids, o["id"])
        t = self.totals
        self.assertEqual((t["objects"], t["attributes"], t["cells"]), (len(spec.OBJECT_IDS), len(ids), len(self.cells)))
        self.assertEqual(t["ran"] + t["na"], t["cells"])
        self.assertNotIn("/Users/", json.dumps(doc))

    def test_a_cell_that_ran_counts_every_trial_once(self):
        doc = self.doc
        per = len(doc["pad_friction"]) * len(doc["score_starts_mm"])
        settings = [tuple(s) for s in doc["settings"]]
        ran = [(o, a, c) for o, a, c in self.cells if c["status"] == "run"]
        self.assertGreater(len(ran), 100)
        for o, a, c in ran:
            for plan in ("baseline", "improved"):
                d = c[plan]
                self.assertEqual((d["trials"], sum(d["by_friction"]), sum(d["stages"].values())), (per, d["held"], per), f"{o} {a} {plan}")
                self.assertEqual(d["stages"].get("held", 0), d["held"], f"{o} {a} {plan}")
                self.assertLessEqual(set(d["stages"]), set(doc["stages"]), f"{o} {a} {plan}")
                self.assertLessEqual(d["clean"], d["held"], f"{o} {a} {plan}")
            s = c["setting"]
            self.assertIn((s["depth_mm"], s["squeeze_mm"]), settings, f"{o} {a}")
            if s["is_default"]:   # the search kept the default, so both plans are the same rollouts
                self.assertEqual(c["improved"], c["baseline"], f"{o} {a}")
        self.assertEqual(doc["stages"], list(spec.STAGES))

    def test_a_cell_that_was_not_tried_says_why(self):
        skipped = [(o, a, c) for o, a, c in self.cells if c["status"] != "run"]
        self.assertEqual(len(skipped), self.totals["na"])
        for o, a, c in skipped:
            self.assertEqual((c["status"], c["kind"] in spec.REASONS, bool(c["reason"])), ("na", True, True), f"{o} {a}")
            self.assertNotIn("improved", c, f"{o} {a}")
        self.assertEqual(self.doc["reasons"], spec.REASONS)
        self.assertEqual(sum(self.totals["reasons"].values()), self.totals["na"])

    def test_every_sum_is_counted_from_the_cells(self):
        t = self.totals
        per = len(self.doc["pad_friction"]) * len(self.doc["score_starts_mm"])
        self.assertEqual(t["trials"], t["ran"] * per)
        for plan in ("baseline", "improved"):
            held = sum(c[plan]["held"] for _, _, c in self.cells if c["status"] == "run")
            self.assertEqual((t["held"][plan], sum(t["by_friction"][plan]), sum(t["stages"][plan].values())), (held, held, t["trials"]), plan)
            self.assertLessEqual(t["always"][plan], t["half"][plan])
        self.assertGreaterEqual(t["held"]["improved"], t["held"]["baseline"])   # the search starts from the default
        self.assertEqual(t["kept_default"] + t["better"] + t["worse"] <= t["ran"], True)
        self.assertEqual(sum(o["held"] for o in t["by_object"].values()), t["held"]["improved"])
        self.assertEqual(sum(a["held"] for a in t["by_attribute"].values()), t["held"]["improved"])
        for dim, groups in t["dims"].items():
            self.assertEqual([sum(g[k] for g in groups) for k in (1, 2, 3, 4)], [t["ran"], t["held"]["baseline"], t["held"]["improved"], t["trials"]], dim)
        self.assertEqual(sorted(t["no_cell"]), sorted(o["id"] for o in self.doc["objects"] if all(c["status"] != "run" for c in o["cells"].values())))

    def test_the_matrix_identifies_the_archived_judge(self):
        self.assertRegex(self.doc["code_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(self.doc["code_sha256"], ARCHIVED_JUDGE)
        self.assertRegex(catalog.fingerprint(), r"^[0-9a-f]{64}$")
        self.assertNotEqual(catalog.fingerprint(), ARCHIVED_JUDGE)
        self.assertFalse(catalog.overview()["same_code"])
        self.assertEqual((self.totals["ran"], self.totals["cells"], self.totals["trials"]), (128, 384, 2560))
        self.assertEqual((self.totals["held"]["baseline"], self.totals["held"]["improved"]), (604, 834))

    def test_the_archive_keeps_numeric_records_without_old_hand_media(self):
        doc = self.doc
        ran = {(o, a) for o, a, c in self.cells if c["status"] == "run"}
        # Standalone object thumbnails can remain; no obsolete hand still or video may ship.
        names = {"pick.json"} | {f"obj-{o['id']}.jpg" for o in doc["objects"]}
        current = json.loads((catalog.ASSETS / "library-grasps.json").read_text())
        matrix_files = {"library-grasps.json", "matrix-view-hand.json"} | {
            f"matrix-{o['slug']}.bin" for o in current["objects"]}
        self.assertEqual({p.name for p in catalog.ASSETS.iterdir() if p.name != ".DS_Store"}, names | matrix_files)
        for name in names - {"pick.json"}:
            self.assertTrue((catalog.ASSETS / name).read_bytes().startswith(b"\xff\xd8"), name)
        for o, attr in ran:
            self.assertFalse((catalog.ASSETS / f"cell-{o}-{attr}.jpg").exists())
        # Clip metadata is retained for auditing the published table, not for playback.
        self.assertEqual(len(doc["clips"]), 8)
        for clip in doc["clips"]:
            self.assertFalse((catalog.ASSETS / clip["file"]).exists())
            self.assertIn((clip["object"], clip["attribute"]), ran, clip["file"])
            cell = catalog.shipped_cell(doc, clip["object"], clip["attribute"])
            self.assertEqual((clip["held"], clip["of"]), (cell["improved"]["held"], cell["improved"]["trials"]), clip["file"])
            self.assertIn(clip["stage"], doc["stages"], clip["file"])
            self.assertIn(clip["pad_friction"], doc["pad_friction"], clip["file"])

    def test_an_id_is_compared_with_the_list_and_a_path_is_not_an_id(self):
        self.assertEqual(catalog.known_object(RAN[0]), RAN[0])
        self.assertEqual(catalog.attribute(RAN[1])["shape"], "tripod")
        for bad in ("", "nope", "../bottle", "bottle/", "./bottle", "BOTTLE", "bottle\x00", "bottle cap"):
            with self.assertRaises(PlayError, msg=bad):
                catalog.known_object(bad)
        for bad in ("", "tripod", "../x", "tripod.top.narrow", "TRIPOD.top.narrow.centre", "tripod.top.narrow.centre/"):
            with self.assertRaises(PlayError, msg=bad):
                catalog.attribute(bad)
        self.assertIsNone(catalog.shipped_cell(self.doc, "nope", RAN[1]))

    def test_without_the_two_packages_the_matrix_is_still_shown(self):
        missing = (False, f"Physics levels need numpy and mujoco, which are not installed. Install with: {INSTALL_HINT}")
        with mock.patch("cyberstudio.attributes.catalog.physics_ready", return_value=missing):
            out = catalog.overview()
        self.assertEqual((out["physics_available"], out["totals"], out["same_code"]), (False, self.totals, False))
        self.assertIn(INSTALL_HINT, out["physics_missing"])
        self.assertIn("numpy mujoco", out["physics_install"])
        self.assertEqual([o["name"] for o in out["objects"]], [catalog.NAMES[i] for i in spec.OBJECT_IDS])
        self.assertIn("In simulation", out["limits"][0][0])

    def test_the_readme_quotes_the_matrix_that_ships(self):
        t = self.totals
        text = (_env.ROOT / "README.md").read_text(encoding="utf-8")
        section = text[text.index("## Hand attributes"):text.index("## Physics training")]
        self.assertIn(f"{t['ran']} of the {t['cells']} cells could be tried", section)
        self.assertIn(f"{t['held']['improved']} of {t['trials']:,} trials held after the search, {t['held']['baseline']} with the default settings", section)
        self.assertIn(f"{t['half']['improved']} cells hold in at least half of their trials, {t['never']['improved']} never hold", section)
        self.assertIn(f"made {t['worse']} cells worse", section)
        for kind, n in t["reasons"].items():
            self.assertIn(f"({n})", section, kind)
        self.assertIn(f"MuJoCo {self.doc['engine']['mujoco']}", section)
        self.assertIn("In simulation", section)


class CommandTests(unittest.TestCase):
    def test_the_command_shows_the_matrix_on_any_python(self):
        t = catalog.totals(catalog.load())
        shown = _env.cli("attributes")
        self.assertEqual(shown.returncode, 0, shown.stderr)
        text = " ".join(shown.stdout.split())   # the lines are wrapped to the width of the terminal
        self.assertIn(f"{t['held']['improved']} of {t['trials']}", text)
        self.assertIn(f"{t['ran']} of {t['cells']} cells could be tried", text)
        self.assertIn("In simulation", text)
        self.assertNotIn("\x1b[", shown.stdout)   # a pipe gets no colour
        as_data = _env.cli("attributes", "--json")
        self.assertEqual(as_data.returncode, 0, as_data.stderr)
        out = json.loads(as_data.stdout)
        self.assertEqual((out["totals"], out["physics_available"]), (t, PHYSICS))

    def test_the_command_turns_away_what_is_not_in_the_matrix(self):
        for args, told in ((("cell", "nope", RAN[1]), "Unknown object 'nope'"), (("cell", RAN[0], "../x"), "Unknown attribute '../x'"), (("cell", RAN[0]), "usage:")):
            got = _env.cli("attributes", *args)
            self.assertNotEqual(got.returncode, 0, args)
            self.assertIn(told, got.stderr, args)

    @unittest.skipIf(PHYSICS, "numpy and mujoco are installed here")
    def test_without_the_two_packages_a_cell_says_what_to_install(self):
        got = _env.cli("attributes", "cell", *RAN)
        self.assertNotEqual(got.returncode, 0)
        self.assertIn(INSTALL_HINT, got.stderr)

    @unittest.skipUnless(PHYSICS, NEEDS)
    def test_the_command_runs_a_cell_again_and_compares_it(self):
        shown = _env.cli("attributes", "cell", *RAN)
        self.assertEqual(shown.returncode, 0, shown.stderr)
        self.assertIn("Differs from the shipped matrix", " ".join(shown.stdout.split()))
        self.assertNotIn("Same counts as the shipped matrix.", shown.stdout)
        got = _env.cli("attributes", "cell", *NOT_TRIED, "--json")
        self.assertEqual(got.returncode, 0, got.stderr)
        out = json.loads(got.stdout)
        self.assertEqual((out["cell"]["status"], out["same"], out["evidence"]), ("na", True, EVIDENCE))


class ScreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.home = Path(tempfile.mkdtemp(prefix="cyberstudio-attributes-"))
        cls.base = f"http://127.0.0.1:{_env.free_port()}"
        cls.proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--port", cls.base.rsplit(":", 1)[1]],
                                    cwd=_env.ROOT, env=_env.child_env(cls.home), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _env.wait_http(cls.base + "/api/meta")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)

    def test_the_grasp_tabs_and_library_open_the_same_current_evaluator(self):
        pages = {}
        for path in ("/attributes", "/objects/challenge"):
            with urllib.request.urlopen(self.base + path, timeout=20) as res:
                self.assertIn(b'src="/assets/physics-desk.js"', res.read())
            with urllib.request.urlopen(self.base + "/_physics" + path, timeout=20) as res:
                pages[path] = page = res.read().decode("utf-8")
            for part in ('src="/assets/physics-pane.js"', 'src="/assets/grasp-test.js"',
                         'id="pickObject"', 'id="autoAny"', 'id="codexMode"', 'id="confirmEntry"',
                         'id="attributes"', 'href="/attributes/history"', 'Grasp matrix', 'Wuji Hand 2.2'):
                self.assertIn(part, page, path)
            self.assertNotIn("/assets/attributes/", page)
        self.assertEqual(pages["/attributes"], pages["/objects/challenge"])
        with urllib.request.urlopen(self.base + "/assets/grasp-test.js", timeout=20) as res:
            runner = res.read().decode("utf-8")
            self.assertIn("Flow.header('physics'", runner)
            self.assertIn("view:'attributes'", runner)
            self.assertNotIn("/assets/attributes/", runner)
        status, inventory = _env.http_json(self.base + "/api/grasp-library")
        self.assertEqual((status, inventory["hand"], inventory["protocol"]), (200, "Wuji Hand 2.2", library.PROTOCOL))
        self.assertTrue(inventory["library"])
        ids = [o["slug"] for o in inventory["objects"]]
        self.assertEqual(ids, list(library.ITEMS))
        self.assertGreaterEqual(inventory["total"], 45)
        self.assertEqual(len(ids), inventory["total"])
        self.assertEqual(sum(o["available"] for o in inventory["objects"]), inventory["available"])
        self.assertTrue(all(o["thumb"].startswith("/assets/physics/live/") for o in inventory["objects"]))
        for slug in ("bottle", "pet-bottle", "bottle-cap", "ladle", "bread", "keys"):
            status, obj = _env.http_json(self.base + "/api/object-trial?object=" + slug)
            self.assertEqual((status, obj["object"], obj["model"], obj["hand"]), (200, slug, slug, inventory["hand"]))
            self.assertEqual(obj["rules"]["trials"], 20)
            self.assertEqual(len(obj["attributes"]) > 0, obj["available"])
            self.assertEqual(obj["board"], [])
            self.assertNotIn("result", obj)
            if slug in ("bottle", "bread", "keys"):
                self.assertFalse(obj["available"])
                self.assertEqual(obj["reason_code"], {"bottle": "scene", "bread": "soft", "keys": "multi"}[slug])
                self.assertTrue(obj["reason"] and obj["reason_en"])
            elif PHYSICS:
                self.assertTrue(obj["available"], obj["reason_en"])
                attr = next(a for a in obj["attributes"] if a["id"] == obj["example"]["attribute"])
                self.assertIn([obj["example"]["depth_mm"], obj["example"]["squeeze_mm"]], attr["pairs"])
            else:
                self.assertFalse(obj["available"])
                self.assertEqual(obj["reason_code"], "physics")
        self.assertFalse((self.home / "object-trials").exists(), "Opening a page must not start a trial.")

    def test_history_shows_the_library_matrix_and_keeps_archive_data_separate(self):
        with urllib.request.urlopen(self.base + "/attributes/history", timeout=20) as res:
            page = res.read().decode("utf-8")
        for part in ('id="matrix"', 'id="cell"', 'src="/assets/grasp-matrix.js"'):
            self.assertIn(part, page)
        with urllib.request.urlopen(self.base + "/assets/grasp-matrix.js", timeout=20) as res:
            script = res.read().decode("utf-8")
        self.assertIn("library-grasps.json", page + script)
        for forbidden in ("Previous grasp tests · read only", "/api/attributes/pick",
                          "/api/attributes/cell", "/assets/attributes/pick.json"):
            self.assertNotIn(forbidden, page + script)
        status, current = _env.http_json(self.base + "/assets/attributes/library-grasps.json")
        self.assertEqual((status, current["protocol"]), (200, library.PROTOCOL))
        self.assertEqual(current["totals"]["cells"], 282)
        self.assertFalse((self.home / "object-trials").exists(), "Reading the matrix must not create a run.")

        # Historical data and its judge are still available through the original API.
        doc = catalog.load()
        status, out = _env.http_json(self.base + "/api/attributes/pick")
        self.assertEqual((status, out["totals"], out["physics_available"], out["same_code"]),
                         (200, catalog.totals(doc), PHYSICS, False))
        self.assertEqual(out["code_sha256"], ARCHIVED_JUDGE)
        self.assertTrue(out["cli"])
        for name in [f"cell-{RAN[0]}-{RAN[1]}.jpg", *[c["file"] for c in doc["clips"]]]:
            with self.assertRaises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(f"{self.base}/assets/attributes/{name}", timeout=20)
            self.assertEqual(err.exception.code, 404)
        self.assertEqual(_env.http_json(self.base + "/api/attributes/no-such-address")[0], 404)
        self.assertFalse((self.home / "attributes").exists())

    def test_a_cell_that_is_not_in_the_matrix_is_turned_away(self):
        for payload in ({}, {"object": "nope", "attribute": RAN[1]}, {"object": "../bottle", "attribute": RAN[1]}, {"object": RAN[0], "attribute": "../x"},
                        {"object": RAN[0]}, {"object": ["bottle"], "attribute": RAN[1]}):
            status, out = _env.http_json(self.base + "/api/attributes/cell", payload)
            self.assertEqual(status, 400, payload)
            self.assertIn("Unknown", out["error"], payload)
        status, out = _env.http_json(self.base + "/api/attributes/nope", {})
        self.assertEqual(status, 404, out)

    @unittest.skipIf(PHYSICS, "numpy and mujoco are installed here")
    def test_without_the_two_packages_a_cell_is_refused_with_what_to_install(self):
        status, out = _env.http_json(self.base + "/api/attributes/cell", {"object": RAN[0], "attribute": RAN[1]})
        self.assertEqual((status, out["physics_missing"]), (503, True))
        self.assertIn(INSTALL_HINT, out["error"])

    @unittest.skipUnless(PHYSICS, NEEDS)
    def test_the_compatibility_api_keeps_archive_and_new_simulation_separate(self):
        shipped = catalog.shipped_cell(catalog.load(), *RAN)
        status, out = _env.http_json(self.base + "/api/attributes/cell", {"object": RAN[0], "attribute": RAN[1]})
        self.assertEqual((status, out["same"], out["searched"], out["evidence"]), (200, False, False, EVIDENCE), out)
        self.assertEqual(out["shipped"], shipped)
        self.assertEqual((shipped["baseline"]["held"], shipped["improved"]["held"]), (4, 18))
        self.assertEqual(out["cell"]["status"], "run")
        # Rerunning the current judge must reproduce every current measurement, including failed trials.
        status, rerun = _env.http_json(self.base + "/api/attributes/cell", {"object": RAN[0], "attribute": RAN[1]})
        self.assertEqual((status, rerun["cell"]), (200, out["cell"]))
        self.assertEqual(rerun["shipped"], shipped)
        for plan in ("baseline", "improved"):
            counts = out["cell"][plan]
            self.assertEqual((counts["trials"], sum(counts["stages"].values())), (20, 20))
            self.assertEqual((sum(counts["by_friction"]), counts["stages"].get("held", 0)),
                             (counts["held"], counts["held"]))
        self.assertEqual(out["cell"]["setting"], {key: shipped["setting"][key] for key in ("depth_mm", "squeeze_mm", "is_default")})   # scored as shipped, not searched again
        self.assertGreater(shipped["improved"]["held"], shipped["baseline"]["held"])
        status, out = _env.http_json(self.base + "/api/attributes/cell", {"object": NOT_TRIED[0], "attribute": NOT_TRIED[1]})
        self.assertEqual((status, out["cell"]["status"], out["same"]), (200, "na", True), out)


if __name__ == "__main__":
    unittest.main()
