"""The recorded physics probes served at /physics: the files are complete, every check in them passed when they
were built, the limits are stated, and the hand file reproduces the simulator's fingertip positions."""
import base64
import gzip
import hashlib
import io
import json
import math
import re
import subprocess
import sys
import unittest
import urllib.error
import urllib.request
import zipfile

import _env

PHYSICS = _env.ROOT / "cyberstudio" / "web" / "assets" / "physics"
RECORDINGS = ("bottle", "eggplant", "bread", "box", "key", "onset", "plate", "pour", "scoop", "spatula")
SCENES = {"lab": ["friction", "press-silicone", "press-sponge", "pinch-glass"],
          "xmas": ["friction", "press-plush", "flap", "pinch-giftbox"],
          "soft": ["bend-foam", "pinch-foam"]}        # deformable objects, listed under both scenes on the page


def load(scene):
    return json.loads(gzip.decompress((PHYSICS / f"{scene}.json.gz").read_bytes()).decode("utf-8"))


def q_mul(a, b):
    return (a[0] * b[0] - a[1] * b[1] - a[2] * b[2] - a[3] * b[3], a[0] * b[1] + a[1] * b[0] + a[2] * b[3] - a[3] * b[2],
            a[0] * b[2] - a[1] * b[3] + a[2] * b[0] + a[3] * b[1], a[0] * b[3] + a[1] * b[2] - a[2] * b[1] + a[3] * b[0])


def q_rot(q, v):
    w = q_mul(q_mul(q, (0.0, *v)), (q[0], -q[1], -q[2], -q[3]))
    return w[1:]


class RecordingTests(unittest.TestCase):
    def test_both_scenes_hold_their_probes_at_full_resolution(self):
        for scene, probes in SCENES.items():
            doc = load(scene)
            self.assertEqual(doc["format"], "cyberstudio.physics/1")
            self.assertEqual(doc["scene"], scene)
            self.assertFalse(doc["coarse"], f"{scene} was built with --coarse")
            self.assertEqual([p["id"] for p in doc["probes"]], probes)

    def test_every_check_passed_and_states_what_it_compared(self):
        for scene in SCENES:
            for p in load(scene)["probes"]:
                self.assertGreaterEqual(len(p["checks"]), 3, p["id"])
                for c in p["checks"]:
                    self.assertTrue(c["pass"], f"{scene}/{p['id']}: {c['label']} expected {c['expected']} got {c['measured']}")
                    self.assertLessEqual(c["error"], c["tolerance"])
                    self.assertIn(c["tolerance_kind"], ("rel", "abs", "max"))

    def test_buffers_match_the_frame_count(self):
        for scene in SCENES:
            for p in load(scene)["probes"]:
                n = p["frames"]
                self.assertEqual(len(base64.b64decode(p["hand"])), n * 28 * 4, p["id"])      # wrist pose 7 + 21 joint angles, float32
                self.assertEqual(len(p["contacts"]), n)
                for row in p["contacts"]:
                    for c in row:
                        self.assertEqual(len(c), 12)
                        self.assertGreaterEqual(c[9], 0.0)                                 # a contact can push, not pull
                        self.assertLessEqual(c[10], c[11] * c[9] + 0.02)                   # friction stays inside its cone
                for series in p["channels"].values():
                    self.assertEqual(len(series), n)
                for name, pose in p["objects"].items():
                    self.assertEqual(len(base64.b64decode(pose)), n * 7 * 4, name)
                for fx in p["flex"].values():
                    self.assertEqual(len(base64.b64decode(fx["verts"])), n * fx["nvert"] * 3 * 2)
                    self.assertLess(max(fx["triangles"]), fx["nvert"])
                for plot in p["plots"]:
                    for key, _ in plot["series"]:
                        self.assertIn(key, p["channels"])

    def test_materials_say_where_their_numbers_come_from(self):
        for scene in SCENES:
            doc = load(scene)
            used = {m for p in doc["probes"] for m in p["materials"]}
            self.assertEqual(used, set(doc["materials"]))
            for m in doc["materials"].values():
                self.assertIn(m["source"], doc["sources"])
                self.assertGreater(m["mu"], 0)
            self.assertIn("Not measured", doc["sources"]["typical"])
        soft = [m for m in load("lab")["materials"].values() if m["kind"] == "soft"]
        self.assertEqual(len(soft), 2)

    def test_limits_are_stated_in_the_recording(self):
        for scene in SCENES:
            text = " ".join(load(scene)["limits"])
            for phrase in ("No learned policy takes part", "not CyberGlove readings and not measurements",
                           "None was measured", "not that it matches a real object", "placeholders", "linear-elastic"):
                self.assertIn(phrase, text)

    def test_foam_slice_is_an_assumed_stand_in_checked_against_theory(self):
        doc = load("soft")
        foam = doc["materials"]["foam"]
        self.assertEqual((foam["kind"], foam["source"]), ("soft", "assumed"))
        self.assertIn("Placeholder", doc["sources"]["assumed"])
        labels = " ".join(c["label"] for p in doc["probes"] for c in p["checks"])
        for phrase in ("as a clamped beam does", "springs back", "Forces across the slice balance"):
            self.assertIn(phrase, labels)
        for p in doc["probes"]:
            self.assertEqual(len(p["flex"]), 1, p["id"])               # one soft body per probe, the slice

    def test_friction_strip_reads_back_the_material_table(self):
        for scene in ("lab", "xmas"):
            doc = load(scene)
            strip = doc["probes"][0]
            rows = [c for c in strip["checks"] if c["label"].startswith("Friction coefficient on ")]
            self.assertEqual(len(rows), 3)
            for c, m in zip(rows, strip["materials"]):
                self.assertEqual(c["expected"], doc["materials"][m]["mu"])


class PlateStudyTests(unittest.TestCase):
    """The plate study at /slide: its file is on the clock of the recording and restates the fit from its samples."""

    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads((PHYSICS / "plate-slide.json").read_text(encoding="utf-8"))
        cls.poses = json.loads((PHYSICS / "live" / "data" / "plate.poses.json").read_text(encoding="utf-8"))
        cls.records = {r["id"]: r for r in json.loads((PHYSICS / "plate-parameters.json").read_text(encoding="utf-8"))["records"]}

    def test_the_study_is_on_the_clock_of_the_recording(self):
        doc, poses, frames = self.doc, self.poses, len(self.poses["t"])
        self.assertEqual((doc["clock"]["frames"], doc["clock"]["first_frame"]), (frames, poses["frame"][0]))
        self.assertAlmostEqual(doc["clock"]["step_s"], poses["t"][1] - poses["t"][0], places=6)
        self.assertEqual(doc["tracks"]["speed_m_s"], [round(v, 4) for v in poses["metrics"]["Planar speed (m/s)"]])
        self.assertEqual(doc["tracks"]["gap_mm"], [round(v, 2) for v in poses["metrics"]["Table gap (mm)"]])
        up = doc["upstream"]
        for series in (up["touch"]["left"], up["touch"]["right"], up["glove_near"], up["decel_m_s2"]):
            self.assertEqual(len(series), frames)
        for side in ("left", "right"):
            self.assertTrue(all(0 <= v <= 1 for v in up["touch"][side]))

    def test_every_coasting_sample_is_on_the_table_moving_and_clear_of_the_gloves(self):
        doc, up = self.doc, self.doc["upstream"]
        rows = [p["row"] for p in doc["samples"]]
        self.assertEqual(rows, sorted(up["fit_rows"] + up["held_out_rows"]))
        self.assertFalse(set(up["fit_rows"]) & set(up["held_out_rows"]))
        slowest = up["rule"]["min_speed_mm_per_frame"] / 1000 / doc["clock"]["step_s"]
        for p in doc["samples"]:
            with self.subTest(row=p["row"]):
                self.assertEqual(p["set"], "fit" if p["row"] in up["fit_rows"] else "held_out")
                self.assertEqual(p["speed_m_s"], doc["tracks"]["speed_m_s"][p["row"]])
                self.assertEqual(p["decel_m_s2"], up["decel_m_s2"][p["row"]])
                self.assertLessEqual(doc["tracks"]["gap_mm"][p["row"]], 0.5)
                self.assertGreater(p["speed_m_s"], slowest * 0.9)   # the page shows the smoothed track, the rule read the raw one
                self.assertLess(p["glove_near"], 0.5)

    def test_the_fit_is_restated_from_the_samples_and_agrees_with_the_ledger(self):
        doc, up, fit = self.doc, self.doc["upstream"], self.doc["fit"]
        decel, g = up["decel_m_s2"], fit["gravity_m_s2"]

        def median(values):
            values = sorted(values)
            mid = len(values) // 2
            return values[mid] if len(values) % 2 else (values[mid - 1] + values[mid]) / 2

        # the rule of the fit: the friction whose braking mu * g is nearest the samples, by the median
        by_rule = min(fit["grid"], key=lambda cell: median(abs(decel[row] - cell["mu"] * g) for row in up["fit_rows"]))
        self.assertEqual(by_rule["mu"], up["mu"])
        for cell in fit["grid"]:
            self.assertAlmostEqual(cell["rule_fit_median_gap_m_s2"], median(abs(decel[row] - cell["mu"] * g) for row in up["fit_rows"]), places=3)
        held_out = sum(abs(decel[row] - up["mu"] * g) for row in up["held_out_rows"]) / len(up["held_out_rows"])
        self.assertAlmostEqual(fit["upstream"]["held_out_mean_gap_m_s2"], held_out, places=3)
        record = self.records["run.plate.plate.sliding_friction"]
        self.assertEqual((record["value"], record["kind"], fit["written_in_scene"]), (up["mu"], "fit", up["mu"]))
        self.assertIn(f"{len(up['fit_rows'])} optically tracked coasting samples", record["evidence"])
        self.assertIn(f"{held_out:.3f} m/s^2 on {len(up['held_out_rows'])} alternating samples", record["evidence"])
        self.assertEqual(doc["evidence"], record["evidence"])
        for filed in doc["filed"]:
            self.assertEqual((filed["value"], filed["kind"]), (self.records[filed["id"]]["value"], self.records[filed["id"]]["kind"]))
        self.assertEqual([f["kind"] for f in doc["filed"]], ["fit", "prior", "prior"])

    def test_the_replay_in_simulation_is_reported_as_it_came_out(self):
        fit = self.doc["fit"]
        sim, grid = fit["simulation"], fit["grid"]
        self.assertEqual(sim["best_on_fit"], min(grid, key=lambda cell: cell["fit_median_gap_m_s2"])["mu"])
        self.assertEqual(sim["best_on_held_out"], min(grid, key=lambda cell: cell["held_out_median_gap_m_s2"])["mu"])
        at = next(cell for cell in grid if cell["mu"] == fit["upstream"]["mu"])
        self.assertEqual(sim["decel_at_fit_m_s2"], at["simulated_decel_m_s2"])
        self.assertLess(abs(sim["decel_at_fit_m_s2"] / (fit["upstream"]["mu"] * fit["gravity_m_s2"]) - 1), 0.05)
        self.assertEqual([c["simulated_decel_m_s2"] for c in grid], sorted(c["simulated_decel_m_s2"] for c in grid))   # more friction, more braking
        self.assertTrue(0 <= sim["off_table_share"] <= 1)
        # the page says the plate skips; the file must say so too, and the page must read it from the file
        self.assertGreater(sim["off_table_share"], 0.5)
        page = (PHYSICS.parents[1] / "slide.html").read_text(encoding="utf-8")
        for name in ("off_table_share", "peak_hop_mm", "best_on_fit", "best_on_held_out", "held_out_mean_gap_m_s2"):
            self.assertIn(name, page)

    def test_the_film_holds_both_pictures_frame_for_frame(self):
        media = self.doc["media"]
        film, poster = PHYSICS / media["film"], PHYSICS / media["poster"]
        self.assertGreater(film.stat().st_size, 1_000_000)
        self.assertEqual(poster.read_bytes()[:3], b"\xff\xd8\xff")
        head = film.read_bytes()[:64]
        self.assertEqual(head[4:8], b"ftyp")
        (x0, y0, w0, h0), (x1, y1, w1, h1) = media["views"]["recorded"], media["views"]["rebuilt"]
        self.assertEqual((x0, y0, x1, y1, h0, h1), (0, 0, w0, 0, media["height"], media["height"]))
        data = film.read_bytes()
        at = data.find(b"stsz")   # the sample table: one entry per frame of the recording
        self.assertGreater(at, 0)
        self.assertEqual(int.from_bytes(data[at + 12:at + 16], "big"), self.doc["clock"]["frames"])
        at = data.find(b"tkhd")
        self.assertGreater(at, 0)
        version = data[at + 4]
        end = at + (92 if version == 1 else 80)
        self.assertEqual((int.from_bytes(data[end:end + 2], "big"), int.from_bytes(data[end + 4:end + 6], "big")), (w0 + w1, media["height"]))


class HandFileTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.head = json.loads((PHYSICS / "hand_right.json").read_text(encoding="utf-8"))
        cls.blob = (PHYSICS / cls.head["bin"]).read_bytes()

    def test_mesh_file_matches_its_header(self):
        self.assertEqual(hashlib.sha256(self.blob).hexdigest(), self.head["bin_sha256"])
        end = max(m["offset"] + m["count"] * 9 for m in self.head["meshes"])
        self.assertLessEqual(end, len(self.blob))
        self.assertEqual(sum(1 for b in self.head["bodies"] if b["joint"]), 21)

    def test_forward_kinematics_reproduces_the_simulator_fingertips(self):
        frame, bodies = self.head["fk_check"]["frame"], self.head["bodies"]
        pose = []
        for b in bodies:                                   # parents come before children
            if b["parent"] < 0:
                pos, quat = tuple(frame[0:3]), tuple(frame[3:7])
            else:
                ppos, pquat = pose[b["parent"]]
                pos = tuple(p + r for p, r in zip(ppos, q_rot(pquat, b["pos"])))
                quat = q_mul(pquat, tuple(b["quat"]))
            if b["joint"]:
                half = frame[7 + b["joint"]["q"]] / 2
                axis = b["joint"]["axis"]
                quat = q_mul(quat, (math.cos(half), *(math.sin(half) * a for a in axis)))
            pose.append((pos, quat))
        self.assertEqual(len(self.head["fk_check"]["tips"]), 5)
        for tip in self.head["fk_check"]["tips"]:
            pos, quat = pose[tip["body"]]
            got = [p + r for p, r in zip(pos, q_rot(quat, tip["pos"]))]
            self.assertLess(math.dist(got, tip["world"]), 1e-5)


class PhysicsPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = f"http://127.0.0.1:{_env.free_port()}"
        cls.proc = subprocess.Popen([sys.executable, "-m", "cyberstudio", "run", "--port", cls.base.rsplit(":", 1)[1]],
                                    cwd=_env.ROOT, env=_env.child_env(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        _env.wait_http(cls.base + "/api/meta")

    @classmethod
    def tearDownClass(cls):
        cls.proc.terminate()
        cls.proc.wait(timeout=10)

    def physics_pane(self, route, name):
        """A public Physics URL opens the desk. Its embedded pane contains the controls."""
        with urllib.request.urlopen(self.base + route, timeout=20) as res:
            self.assertEqual((res.status, res.headers.get_content_type()), (200, "text/html"))
            self.assertIn(b'src="/assets/physics-desk.js"', res.read())
        with urllib.request.urlopen(self.base + "/_physics" + route, timeout=20) as res:
            self.assertEqual((res.status, res.headers.get_content_type()), (200, "text/html"))
            page = res.read()
        self.assertEqual(page, (PHYSICS.parents[1] / name).read_bytes())
        self.assertIn(b'src="/assets/physics-pane.js"', page)
        return page.decode("utf-8")

    def test_page_is_served_with_its_labels(self):
        page = self.physics_pane("/physics", "physics.html")
        for phrase in ("SCRIPTED SIMULATION", "Loading the recording...", "Material test", "Model limits",
                       "Only the probe is simulated. The surrounding scene is rendered for context.",
                       "/assets/physics/soft.json.gz"):
            self.assertIn(phrase, page)

    def test_recordings_page_is_served(self):
        page = self.physics_pane("/physics/recordings", "recordings.html")
        self.assertIn("<html", page.lower())

    def test_replay_and_recording_ranges_match_disk(self):
        for name in ("motion/kitchen/164907.bin", "kitchen/video/164907.mp4"):
            with self.subTest(name=name):
                path = PHYSICS / "live" / name
                size = path.stat().st_size
                self.assertGreater(size, 650000)
                req = urllib.request.Request(self.base + "/assets/physics/live/" + name,
                                             headers={"Range": "bytes=17-600001"})
                with urllib.request.urlopen(req, timeout=20) as res, path.open("rb") as f:
                    self.assertEqual(res.status, 206)
                    self.assertIsNone(res.headers.get("Content-Encoding"))
                    self.assertEqual(res.headers["Content-Range"], f"bytes 17-600001/{size}")
                    self.assertEqual(res.headers["Content-Length"], "599985")
                    f.seek(17)
                    self.assertEqual(res.read(), f.read(599985))

    def test_pinch_counts_the_masses_of_every_object_scene(self):
        pinch = self.physics_pane("/pinch", "measure.html")
        self.assertRegex(pinch, r"href:\s*'/physics/recordings\?object=plate'")
        self.assertNotIn("object=plate&view=parameters", pinch)
        self.assertIn("id:'mass-note'", pinch)
        self.assertIn("sim.assumed.object_mass_kg", pinch)
        # The ten scene links now live in Diagnostics. Each scene's mass count
        # is computed by the Objects inspector, rather than on the Pinch page.
        diag = self.physics_pane("/physics", "physics.html")
        listed = re.findall(r'href="/physics/recordings\?scene=(\w+)&amp;view=simulation"', diag)
        self.assertEqual(sorted(listed), sorted(RECORDINGS))
        lab = (PHYSICS / "live" / "lab.js").read_text(encoding="utf-8")
        self.assertIn("lab.params.records.filter(r=>r.name==='mass')", lab)
        self.assertIn("mass.filter(massOpen)", lab)
        self.assertIn("open.length+' of '+mass.length", lab)
        self.assertIn("No assumed mass values in this scene.", lab)

    def test_recording_videos_are_seekable_and_posters_are_jpeg(self):
        for scene in RECORDINGS:
            with self.subTest(scene=scene):
                url = self.base + f"/assets/physics/{scene}"
                path = PHYSICS / f"{scene}.mp4"
                size = path.stat().st_size
                self.assertGreater(size, 128)
                with path.open("rb") as video:
                    for spec, start in (("bytes=0-63", 0), ("bytes=-64", size - 64)):
                        req = urllib.request.Request(url + ".mp4", headers={"Range": spec})
                        with urllib.request.urlopen(req, timeout=20) as res:
                            self.assertEqual((res.status, res.headers.get_content_type()), (206, "video/mp4"))
                            self.assertEqual(res.headers["Accept-Ranges"], "bytes")
                            self.assertEqual(res.headers["Content-Range"], f"bytes {start}-{start + 63}/{size}")
                            self.assertEqual(res.headers["Content-Length"], "64")
                            video.seek(start)
                            chunk = res.read()
                            self.assertEqual(chunk, video.read(64))
                            if start == 0:
                                self.assertEqual(chunk[4:8], b"ftyp")
                with urllib.request.urlopen(url + ".jpg", timeout=20) as res:
                    self.assertEqual((res.status, res.headers.get_content_type()), (200, "image/jpeg"))
                    self.assertEqual(res.read(3), b"\xff\xd8\xff")

    def test_parameter_downloads_match_the_run_files_in_the_bundle(self):
        url = self.base + "/api/physics/parameters"
        with urllib.request.urlopen(url, timeout=20) as res:
            self.assertEqual((res.status, res.headers.get_content_type()), (200, "application/zip"))
            self.assertEqual(res.headers["Content-Disposition"], 'attachment; filename="physics-parameters.zip"')
            bundle = res.read()
        self.assertEqual(bundle, (PHYSICS / "physics-parameters.zip").read_bytes())
        with zipfile.ZipFile(io.BytesIO(bundle)) as archive:
            self.assertIsNone(archive.testzip())
            for scene in RECORDINGS:
                with self.subTest(scene=scene):
                    name = f"{scene}-parameters.json"
                    with urllib.request.urlopen(url + "?scene=" + scene, timeout=20) as res:
                        self.assertEqual((res.status, res.headers.get_content_type()), (200, "application/json"))
                        self.assertEqual(res.headers["Content-Disposition"], f'attachment; filename="{name}"')
                        data = res.read()
                    self.assertEqual(data, (PHYSICS / name).read_bytes())
                    doc = json.loads(data)
                    self.assertEqual(doc, json.loads(archive.read(f"physics_parameters/run/{scene}.json")))
                    self.assertEqual((doc["scope"], doc["scene"]), ("run", scene))
                    self.assertTrue(doc["records"])
                    for record in doc["records"]:
                        self.assertIs(record["used_in_run"], True)
                        self.assertEqual(record["scene"], scene)
                        self.assertTrue(math.isfinite(record["value"]))

    def test_parameter_download_rejects_invalid_or_ambiguous_queries(self):
        url = self.base + "/api/physics/parameters?"
        for query in ("scene", "scene=", "scene=unknown", "scene=Bread", "scene=..%2Fbread", "scene=%20",
                      "scene=bread&scene=bread", "scene=bottle&scene=eggplant", "scene=&scene=bread",
                      "scene=bread&scene=", "scene=bread&extra=1", "scene=pour&body=dispenser", "other=bread"):
            with self.subTest(query=query):
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(url + query, timeout=20)
                with caught.exception as res:
                    self.assertEqual(res.code, 400)
                    self.assertIsNone(res.headers["Content-Disposition"])
                    self.assertIn("scene", json.loads(res.read())["error"])

    def test_object_downloads_match_the_scene_and_component_archives(self):
        live = PHYSICS / "live"
        catalogue = json.loads((live / "data" / "downloads.json").read_text(encoding="utf-8"))
        self.assertEqual({name for name in catalogue if "-" not in name}, set(RECORDINGS))
        self.assertEqual(sum("-" in name for name in catalogue), 21)
        self.assertEqual(set(catalogue), {p.stem for p in (live / "downloads").glob("*.zip")})
        for name, entry in catalogue.items():
            scene, _, body = name.partition("-")
            with self.subTest(scene=scene, body=body):
                self.assertIn(scene, RECORDINGS)
                path = f"/api/physics/objects?scene={scene}" + (f"&body={body}" if body else "")
                filename = name + ".zip"
                with urllib.request.urlopen(self.base + path, timeout=20) as res:
                    self.assertEqual((res.status, res.headers.get_content_type()), (200, "application/zip"))
                    self.assertEqual(res.headers["Content-Disposition"], f'attachment; filename="{filename}"')
                    self.assertEqual(int(res.headers["Content-Length"]), entry["bytes"])
                    data = res.read()
                self.assertEqual(data, (live / "downloads" / filename).read_bytes())
                self.assertEqual(hashlib.sha256(data).hexdigest(), entry["sha256"])
                with zipfile.ZipFile(io.BytesIO(data)) as archive:
                    self.assertIsNone(archive.testzip())
                    asset = json.loads(archive.read(f"{name}/asset.json"))
                    self.assertEqual(asset["id"], name)
                    for field in ("entrypoint", "guide", "parameter_catalogue"):
                        self.assertIn(f"{name}/{asset[field]}", archive.namelist())
                    if body:
                        self.assertEqual(asset["model"], body + ".xml")
                        self.assertIn(f"{name}/{body}.xml", archive.namelist())
                        if scene in ("bottle", "onset", "pour", "scoop"):
                            linked = f"{name}/interaction/"
                            self.assertEqual(asset["companion"]["asset"], "interaction/asset.json")
                            self.assertIn(linked + "fluid/appearance.json", archive.namelist())
                            self.assertIn(linked + "demo.py", archive.namelist())
                            self.assertEqual(json.loads(archive.read(linked + "asset.json"))["id"], scene)

    def test_object_download_resumes_with_reordered_query_fields(self):
        url = self.base + "/api/physics/objects?body=dispenser&scene=pour"
        req = urllib.request.Request(url, headers={"Range": "bytes=20-83"})
        path = PHYSICS / "live" / "downloads" / "pour-dispenser.zip"
        with urllib.request.urlopen(req, timeout=20) as res:
            self.assertEqual(res.status, 206)
            self.assertEqual(res.headers["Content-Disposition"], 'attachment; filename="pour-dispenser.zip"')
            self.assertEqual(res.headers["Content-Range"], f"bytes 20-83/{path.stat().st_size}")
            self.assertEqual(res.read(), path.read_bytes()[20:84])

    def test_object_download_rejects_unknown_empty_repeated_or_mismatched_fields(self):
        url = self.base + "/api/physics/objects"
        for query in ("", "scene", "scene=", "body=tray", "scene=unknown", "scene=Pour", "scene=pour&",
                      "scene=..%2Fpour", "scene=pour&body=..%2Ftray", "scene=key&body=blade_A",
                      "scene=pour&body=", "scene=pour&body", "scene=pour&body=unknown", "scene=pour&extra=1",
                      "scene=pour&scene=pour", "scene=pour&scene=scoop", "scene=pour&%73cene=pour",
                      "scene=pour&body=tray&body=tray", "scene=pour&body=tray&body=dispenser",
                      "scene=pour&body=tray&extra=1", "scene=pour&body=ladle", "scene=bread&body=bread",
                      "scene=eggplant&body=blade", "scene=pour-dispenser", "scene=box&body=cap"):
            with self.subTest(query=query):
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    urllib.request.urlopen(url + ("?" + query if query else ""), timeout=20)
                with caught.exception as res:
                    self.assertEqual(res.code, 400)
                    self.assertEqual(res.headers.get_content_type(), "application/json")
                    self.assertIsNone(res.headers["Content-Disposition"])
                    self.assertIn("scene", json.loads(res.read())["error"])

    def test_recordings_are_sent_gzipped_as_json(self):
        for scene in SCENES:
            with urllib.request.urlopen(self.base + f"/assets/physics/{scene}.json.gz", timeout=20) as res:
                self.assertEqual(res.headers["Content-Encoding"], "gzip")
                self.assertEqual(res.headers["Content-Type"], "application/json")
                self.assertEqual(json.loads(gzip.decompress(res.read()))["scene"], scene)
        with urllib.request.urlopen(self.base + "/assets/physics/hand_right.bin", timeout=20) as res:
            self.assertIsNone(res.headers["Content-Encoding"])

    def test_the_shell_links_to_the_page_from_every_screen(self):
        with urllib.request.urlopen(self.base + "/assets/flow.js", timeout=20) as res:
            self.assertIn(b"href: '/physics'", res.read())   # the Diag view of CyberPhysics
        with urllib.request.urlopen(self.base + "/workspace", timeout=20) as res:
            self.assertIn(b'src="/assets/flow.js"', res.read())


if __name__ == "__main__":
    unittest.main()
