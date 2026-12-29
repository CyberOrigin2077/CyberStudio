"""Hand attributes: the matrix that ships, what is said about it without running anything and, where numpy and mujoco
are installed, one cell of it run again."""

import json
import subprocess
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import _env
from cyberstudio.attributes import catalog, spec
from cyberstudio.play.level import EVIDENCE, INSTALL_HINT, PlayError, physics_ready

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

    def test_the_matrix_was_made_by_the_code_of_this_copy(self):
        self.assertRegex(self.doc["code_sha256"], r"^[0-9a-f]{64}$")
        self.assertEqual(catalog.fingerprint(), self.doc["code_sha256"])

    def test_every_cell_that_ran_has_its_picture_and_nothing_else_ships(self):
        doc = self.doc
        ran = {(o, a) for o, a, c in self.cells if c["status"] == "run"}
        names = {"pick.json"} | {f"obj-{o['id']}.jpg" for o in doc["objects"]} | {f"cell-{o}-{a}.jpg" for o, a in ran} | {c["file"] for c in doc["clips"]}
        self.assertEqual(sorted(p.name for p in catalog.ASSETS.iterdir() if p.name != ".DS_Store"), sorted(names))
        for name in names - {"pick.json"}:
            head = (catalog.ASSETS / name).read_bytes()[:12]
            self.assertTrue(head.startswith(b"\xff\xd8") if name.endswith(".jpg") else head[4:8] == b"ftyp", name)
        self.assertTrue(doc["clips"])
        for clip in doc["clips"]:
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
        self.assertEqual((out["physics_available"], out["totals"], out["same_code"]), (False, self.totals, True))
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
        self.assertIn("Same counts as the shipped matrix.", shown.stdout)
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

    def test_the_screen_the_matrix_and_its_pictures_are_served(self):
        with urllib.request.urlopen(self.base + "/attributes", timeout=20) as res:
            self.assertIn(b'src="/assets/physics-desk.js"', res.read())
        with urllib.request.urlopen(self.base + "/_physics/attributes", timeout=20) as res:
            page = res.read().decode("utf-8")
        self.assertIn('src="/assets/physics-pane.js"', page)
        self.assertIn("CyberStudio · CyberPhysics · Attributes", page)
        self.assertIn("Flow.header('physics'", page)
        self.assertIn("view: 'attributes'", page)
        doc = catalog.load()
        status, out = _env.http_json(self.base + "/api/attributes/pick")
        self.assertEqual((status, out["totals"], out["physics_available"], out["same_code"]), (200, catalog.totals(doc), PHYSICS, True))
        self.assertTrue(out["cli"])
        for name, kind in ((f"obj-{RAN[0]}.jpg", "image/jpeg"), (f"cell-{RAN[0]}-{RAN[1]}.jpg", "image/jpeg"), (doc["clips"][0]["file"], "video/mp4")):
            with urllib.request.urlopen(f"{self.base}/assets/attributes/{name}", timeout=20) as res:
                self.assertEqual(res.headers["Content-Type"], kind, name)
                self.assertGreater(len(res.read()), 1000, name)
        status, out = _env.http_json(self.base + "/api/attributes/no-such-address")
        self.assertEqual(status, 404, out)
        self.assertEqual(sorted(p.name for p in self.home.iterdir() if p.name == "attributes"), [])   # nothing is written to the home folder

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
    def test_the_screen_runs_a_cell_again_and_gets_the_counts_that_ship(self):
        shipped = catalog.shipped_cell(catalog.load(), *RAN)
        status, out = _env.http_json(self.base + "/api/attributes/cell", {"object": RAN[0], "attribute": RAN[1]})
        self.assertEqual((status, out["same"], out["searched"], out["evidence"]), (200, True, False, EVIDENCE), out)
        self.assertEqual((out["cell"]["baseline"], out["cell"]["improved"]), (shipped["baseline"], shipped["improved"]))
        self.assertEqual(out["cell"]["setting"], {key: shipped["setting"][key] for key in ("depth_mm", "squeeze_mm", "is_default")})   # scored as shipped, not searched again
        self.assertGreater(shipped["improved"]["held"], shipped["baseline"]["held"])
        status, out = _env.http_json(self.base + "/api/attributes/cell", {"object": NOT_TRIED[0], "attribute": NOT_TRIED[1]})
        self.assertEqual((status, out["cell"]["status"], out["same"]), (200, "na", True), out)


if __name__ == "__main__":
    unittest.main()
