"""The in-hand moves of tools/physics/inhand.py: every committed controller is 63 bytes, turns its piece without
losing it and passes the entry checks, the pieces of the tool hold on their own, and the screen at /inhand
shows those controllers and the runs that were measured."""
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
    import inhand
    MISSING = None
except ImportError as error:                      # numpy and mujoco are needed by the physics tools only
    MISSING = f"the physics tools' dependencies are not installed: {error}"


@unittest.skipIf(MISSING, MISSING)
class MoveTests(unittest.TestCase):
    """What holds for every move of the library."""

    @classmethod
    def setUpClass(cls):
        cls.scenes = {name: inhand.Scene(move) for name, move in inhand.MOVES.items()}
        cls.loaded = {name: inhand.load(scene) for name, scene in cls.scenes.items()}
        cls.runs = {name: inhand.rollout(scene, *cls.loaded[name][:1], 8.0, omega=cls.loaded[name][1]) for name, scene in cls.scenes.items()}

    def each(self):
        for name, move in inhand.MOVES.items():
            with self.subTest(move=name):
                yield move, self.scenes[name], self.loaded[name][0], self.loaded[name][1], self.runs[name]

    def test_the_library_holds_the_four_moves(self):
        self.assertEqual(sorted(inhand.MOVES), ["cube", "knob", "roll", "spin"])
        self.assertEqual(sorted(p.stem for p in inhand.CONTROLLERS.glob("*.json")), sorted(inhand.MOVES))

    def test_a_controller_is_three_bytes_per_joint(self):
        for move, scene, weights, omega, _ in self.each():
            doc = json.loads(move.controller.read_text())
            data = bytes.fromhex(doc["bytes"])
            self.assertEqual((doc["schema"], doc["move"]), (inhand.SCHEMA, move.name))
            self.assertEqual(len(data), 3 * scene.m.nu)
            self.assertEqual(len(data), 63)
            self.assertEqual(inhand.to_bytes(scene, weights), data, "decoding and encoding must give the same bytes")
            self.assertTrue(np.all(weights[0] >= scene.lo - 1e-9) and np.all(weights[0] <= scene.hi + 1e-9))
            self.assertLessEqual(float(np.abs(weights[1:]).max()), inhand.AMPLITUDE + 1e-9)

    def test_a_controller_belongs_to_its_move_only(self):
        with self.assertRaises(AssertionError):
            inhand.load(self.scenes["cube"], inhand.MOVES["spin"].controller)

    def test_the_piece_starts_at_rest_and_the_hand_does_not_touch_itself(self):
        for move, scene, *_ in self.each():
            scene.reset()
            d = scene.d
            on_piece = [c for c in d.contact[:d.ncon] if scene.piece_geoms & {int(c.geom[0]), int(c.geom[1])}]
            self.assertEqual(bool(on_piece), bool(scene.free), "a free piece rests on the hand, a held one is not touched yet")
            hand_only = [c for c in d.contact[:d.ncon] if not scene.piece_geoms & {int(c.geom[0]), int(c.geom[1])}]
            self.assertEqual(hand_only, [], "the hand must not touch itself or the panel at the start")

    def test_the_piece_turns_and_stays_in_the_hand(self):
        for move, scene, _, _, run in self.each():
            self.assertIsNone(run["lost_at_s"], "the piece left the hand")
            self.assertEqual(run["seconds"], 8.0)
            self.assertTrue(inhand.works(move, run), f"{inhand.turned(move, run):.2f} turns per 20 s, leaned {run['lean_deg']:.0f} degrees")
            self.assertLess(run["depth_mm"], inhand.ENTRY["depth_mm"], "the fingers press into the piece deeper than the contact model is good for")
            if scene.free:
                self.assertLess(run["no_contact"], inhand.ENTRY["no_contact"])
                self.assertLess(run["drift_mm"], inhand.OUT_OF_HAND * 1000)

    def test_holding_still_does_not_turn_the_piece(self):
        """The turning comes from the sine and cosine weights: the offsets alone hold the piece and turn it no further."""
        for move, scene, weights, omega, run in self.each():
            still = weights.copy()
            still[1:] = 0.0
            r = inhand.rollout(scene, still, 8.0, omega=omega)
            self.assertLess(abs(r["turns"]), 0.25)
            self.assertGreater(abs(run["turns"]), 3 * abs(r["turns"]))

    def test_a_run_repeats_exactly(self):
        for move, scene, weights, omega, run in self.each():
            self.assertEqual(inhand.rollout(scene, weights, 8.0, omega=omega)["turns"], run["turns"])

    def test_every_committed_controller_passes_the_entry_checks(self):
        for move, scene, weights, omega, _ in self.each():
            report = inhand.measure(move, weights, omega)
            self.assertEqual(report["entry"], {"from rest": True, "random starts": True, "friction": True})
            self.assertTrue(report["belongs"])
            self.assertEqual(report["random_starts"]["work"], inhand.ENTRY["starts"])
            self.assertEqual("tilt" in report, bool(scene.free), "only a free piece feels a tilted hand")


@unittest.skipIf(MISSING, MISSING)
class ToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.move = inhand.MOVES["spin"]
        cls.scene = inhand.Scene(cls.move)
        cls.weights, cls.omega = inhand.load(cls.scene)
        cls.spun = inhand.rollout(cls.scene, cls.weights, 8.0, omega=cls.omega)

    def test_the_sphere_rotation_is_the_one_it_was(self):
        """The bytes of the sphere rotation were found before the library existed and turn the ball as they did."""
        full = inhand.rollout(self.scene, self.weights, omega=self.omega)
        self.assertAlmostEqual(full["turns"], 13.95, places=2)
        self.assertGreater(self.spun["turns"], 3.0)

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
        self.assertTrue(pair("piece_geom", "right_palm_link_col"))
        self.assertTrue(pair("piece_geom", "right_finger4_link4_col"))

    def test_bytes_round_trip_within_one_step(self):
        s = self.scene
        rng = np.random.default_rng(0)
        w = np.stack([rng.uniform(s.lo, s.hi), rng.uniform(-0.5, 0.5, s.m.nu), rng.uniform(-0.5, 0.5, s.m.nu)])
        back = inhand.from_bytes(s, inhand.to_bytes(s, w))
        self.assertLess(float(np.abs(back[0] - w[0]).max()), float((s.hi - s.lo).max()) / 255 / 2 + 1e-9)
        self.assertLess(float(np.abs(back[1:] - w[1:]).max()), inhand.AMPLITUDE / 127 / 2 + 1e-9)

    def test_the_command_is_open_loop(self):
        """The targets depend on time alone and repeat with the period of the one frequency."""
        period = 2 * np.pi / self.omega
        a = inhand.command(self.weights, 0.3, self.omega)
        self.assertTrue(np.allclose(a, inhand.command(self.weights, 0.3 + period, self.omega)))
        self.assertTrue(np.allclose(inhand.command(self.weights, 0.0, self.omega), self.weights[0] + self.weights[2]))

    def test_a_lost_piece_is_reported_and_charged(self):
        s = self.scene
        throw = np.zeros((3, s.m.nu))
        throw[0] = s.flexed * 0.9                    # the fist closes under the ball and pushes it out
        r = inhand.rollout(s, throw, 3.0)
        self.assertIsNotNone(r["lost_at_s"])
        self.assertLess(r["seconds"], 3.0)
        self.assertFalse(inhand.works(self.move, r))
        self.assertLess(inhand.score(self.move, r, 3.0), inhand.score(self.move, self.spun, 8.0) - 2.0)

    def test_what_counts_as_working(self):
        """Kept, at least MIN_TURNS in 20 s in the sense that counts, and the axis of the piece within its lean."""
        cube, roll = inhand.MOVES["cube"], inhand.MOVES["roll"]
        run = {"turns": 1.0, "seconds": 8.0, "lost_at_s": None, "lean_deg": 5.0}
        self.assertEqual(inhand.turned(cube, run), 2.5)
        self.assertTrue(inhand.works(cube, run))
        self.assertFalse(inhand.works(cube, dict(run, turns=0.7)), "1.75 turns per 20 s is too few")
        self.assertFalse(inhand.works(cube, dict(run, lost_at_s=7.0)))
        self.assertFalse(inhand.works(cube, dict(run, lean_deg=cube.lean + 1)), "a cube that tips onto another face does not count")
        self.assertTrue(inhand.works(self.move, dict(run, lean_deg=170.0)), "a ball has no face to stay on")
        self.assertFalse(inhand.works(cube, dict(run, turns=-1.0)), "the cube turns one way")
        self.assertTrue(inhand.works(roll, dict(run, turns=-1.0)), "the rod may turn either way")
        self.assertEqual(inhand.leans(cube, dict(run, lean_deg=cube.lean + 4)), 4.0)
        self.assertEqual([inhand.steady(cube, dict(run, lean_deg=cube.lean * share)) for share in (0.5, inhand.LEAN_AIM, 1.0, 1.2)], [1.0, 1.0, 0.0, 0.0],
                         "the search credits every turn inside its aim and none at the lean the move allows")
        self.assertAlmostEqual(inhand.steady(cube, dict(run, lean_deg=cube.lean * (1 + inhand.LEAN_AIM) / 2)), 0.5)
        self.assertEqual(inhand.steady(self.move, dict(run, lean_deg=170.0)), 1.0)
        self.assertLess(inhand.score(cube, dict(run, off_axis_turns=0.0, no_contact=0.0, depth_mm=0.0, lean_deg=cube.lean + 10), 8.0),
                        inhand.score(cube, dict(run, off_axis_turns=0.0, no_contact=0.0, depth_mm=0.0), 8.0))

    def test_a_changed_scene_changes_the_piece_and_the_servos(self):
        base = self.scene
        big = inhand.Scene(self.move, grow=0.002)
        self.assertAlmostEqual(float(big.m.geom("piece_geom").size[0] - base.m.geom("piece_geom").size[0]), 0.002)
        self.assertAlmostEqual(float(big.m.body_mass[big.piece]), float(base.m.body_mass[base.piece]))
        self.assertAlmostEqual(float(inhand.Scene(self.move, mu=0.5).m.geom("piece_geom").friction[0]), 0.5)
        self.assertTrue(np.allclose(inhand.Scene(self.move, gain=2.0).m.actuator_gainprm[:, 0], 2 * base.m.actuator_gainprm[:, 0]))
        tilted = inhand.Scene(self.move, tilt=(0.0, 5.0))
        self.assertAlmostEqual(float(np.linalg.norm(tilted.m.opt.gravity)), 9.81, places=6)
        self.assertAlmostEqual(float(np.degrees(np.arcsin(tilted.m.opt.gravity[1] / 9.81))), 5.0, places=6)

    def test_a_piece_that_leaves_the_hand_before_the_start_is_lost_at_once(self):
        r = inhand._try(self.move, self.weights, self.omega, tilt=(30.0, 0.0))     # the ball rolls off the open hand
        self.assertEqual((r["lost_at_s"], r["works"]), (0.0, False))

    def test_the_knob_is_held_by_the_world_and_resists(self):
        knob = inhand.MOVES["knob"]
        s = inhand.Scene(knob)
        self.assertFalse(s.free)
        self.assertAlmostEqual(float(s.m.dof_frictionloss[s.m.joint("piece_hinge").dofadr[0]]), inhand.KNOB_DRAG)
        s.reset((0.002, -0.001, 0.0))                # a random start moves the hand, not the knob
        self.assertTrue(np.allclose(s.d.mocap_pos[s.rig.mocap], np.array(inhand.HAND_POS) - (0.002, -0.001, 0.0)))
        self.assertTrue(np.allclose(s.d.xpos[s.piece], s.rest))
        s.reset()
        dof = int(s.m.joint("piece_hinge").dofadr[0])
        for torque, turns in ((0.8 * inhand.KNOB_DRAG, False), (3 * inhand.KNOB_DRAG, True)):
            s.reset()
            for _ in range(250):
                s.d.qfrc_applied[dof] = torque
                mujoco.mj_step(s.m, s.d)
            angle = abs(float(s.d.qpos[s.piece_q]))
            self.assertEqual(angle > 0.05, turns, f"a torque of {torque:.3f} N m turned the knob by {angle:.3f} rad")

    def test_the_search_improves_on_its_first_guess(self):
        """Twelve generations of the first stage, in this process: enough to turn the ball more than holding still."""
        s = self.scene
        x0 = inhand.first_guess(s).ravel()
        fun = lambda xs: [inhand._evaluate(("spin", x, 2.0, [(0.0, 0.0, 0.0)], (inhand.MU,))) for x in xs]
        base = fun([x0])[0]
        x, f = inhand.cma_es(fun, x0, 0.12, 12, 16, seed=0, log=None)
        self.assertGreater(f, base + 0.5)

    def test_cma_es_finds_the_top_of_a_hill(self):
        target = np.linspace(-1, 1, 8)
        x, f = inhand.cma_es(lambda xs: [-float(np.sum((x - target) ** 2)) for x in xs], np.zeros(8), 0.5, 120, 16, seed=1, log=None)
        self.assertLess(float(np.abs(x - target).max()), 1e-3)


SCREEN = _env.ROOT / "cyberstudio" / "web" / "assets" / "physics"


class ScreenTests(unittest.TestCase):
    """The screen at /inhand: its file holds the committed controllers, and its films are the runs it reports."""

    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads((SCREEN / "inhand.json").read_text(encoding="utf-8"))
        cls.moves = {m["id"]: m for m in cls.doc["moves"]}

    def test_the_screen_shows_every_committed_controller_byte_for_byte(self):
        doc = self.doc
        self.assertEqual(sorted(self.moves), sorted(p.stem for p in (PHYSICS / "cyberdex" / "inhand").glob("*.json")))
        for name, m in self.moves.items():
            with self.subTest(move=name):
                kept = json.loads((_env.ROOT / m["controller"]).read_text(encoding="utf-8"))
                self.assertEqual((m["bytes"], doc["joints"], doc["omega"], doc["amplitude"]), (kept["bytes"], kept["joints"], kept["omega"], kept["amplitude"]))
                data, n = bytes.fromhex(m["bytes"]), len(doc["joints"])
                self.assertEqual(len(data), 3 * n)
                # the numbers the screen reads out are the ones the bytes hold, by the encoding the controller file states
                for j in range(n):
                    self.assertAlmostEqual(m["weights"][0][j], doc["lo"][j] + data[j] / 255 * (doc["hi"][j] - doc["lo"][j]), places=4)
                    for row in (1, 2):
                        self.assertAlmostEqual(m["weights"][row][j], (data[row * n + j] - 128) / 127 * doc["amplitude"], places=4)

    def test_every_move_on_the_screen_passed_the_entry_checks_when_the_file_was_written(self):
        entry = self.doc["entry"]
        for name, m in self.moves.items():
            with self.subTest(move=name):
                report = m["report"]
                self.assertTrue(report["belongs"])
                self.assertEqual(report["entry"], {"from rest": True, "random starts": True, "friction": True})
                self.assertEqual((report["random_starts"]["count"], report["random_starts"]["work"]), (entry["starts"], entry["starts"]))
                self.assertGreaterEqual(report["nominal"]["turned"], entry["min_turns"])
                self.assertIsNone(report["nominal"]["lost_at_s"])
                for mu in entry["friction"]:
                    self.assertTrue(report["friction"][str(mu)]["works"], mu)
                if m["lean_limit_deg"] is not None:
                    self.assertLessEqual(report["nominal"]["lean_deg"], m["lean_limit_deg"])
                self.assertEqual("tilt" in report, not m["held_by_the_world"])
                # a condition that does not work is either a lost piece or a kept piece that does not count, and the file says which
                for sweep in ("friction", "growth_mm", "servo_gain", "tilt"):
                    for cond, cell in report.get(sweep, {}).items():
                        self.assertEqual(set(cell) >= {"turned", "works", "lost_at_s", "lean_deg"}, True, cond)
                        if cell["lost_at_s"] is not None:
                            self.assertFalse(cell["works"], cond)

    def test_the_tracks_are_on_the_clock_of_the_film(self):
        doc = self.doc
        for name, m in self.moves.items():
            with self.subTest(move=name):
                frames, tracks = m["media"]["frames"], m["tracks"]
                self.assertEqual((len(tracks["turns"]), len(tracks["lean_deg"])), (frames, frames))
                self.assertLess(abs(frames * doc["step_s"] - doc["seconds"]), 2 * doc["step_s"])
                self.assertEqual(tracks["turns"][0], 0)
                self.assertLess(abs(tracks["turns"][-1] - m["report"]["nominal"]["turned"]), 0.05)   # the last frame is a few steps before the end
                self.assertLessEqual(max(tracks["lean_deg"]), m["report"]["nominal"]["lean_deg"] + 0.06)
                film, poster = SCREEN / m["media"]["film"], SCREEN / m["media"]["poster"]
                self.assertEqual(poster.read_bytes()[:3], b"\xff\xd8\xff")
                data = film.read_bytes()
                self.assertEqual(data[4:8], b"ftyp")
                self.assertLess(data.find(b"moov"), data.find(b"mdat"), "the index comes first, so that a browser can seek before the film has arrived")
                at = data.find(b"stsz")   # the sample table: one entry per frame
                self.assertGreater(at, 0)
                self.assertEqual(int.from_bytes(data[at + 12:at + 16], "big"), frames)

    def test_the_page_reads_what_it_says_from_the_file(self):
        page = (SCREEN.parents[1] / "inhand.html").read_text(encoding="utf-8")
        for name in ("lean_limit_deg", "held_by_the_world", "random_starts", "growth_mm", "servo_gain", "min_turns", "step_s", "spread_mm", "turns_min", "lost_at_s", "simulator"):
            self.assertIn(name, page)
        self.assertIn("Flow.header('physics', { kind: 'warn', text: 'SIMULATION ONLY · NOT RUN ON A HAND' }, { view: 'inhand' })", page)
        self.assertIn("Nothing here was run on a CyberDex hand", page)
        self.assertNotIn("\u2014", page)

    @unittest.skipIf(MISSING, MISSING)
    def test_the_film_is_the_run_that_is_measured(self):
        """Played again here, a controller gives the turns and the lean the file holds for every frame of its film."""
        doc = self.doc
        for name, m in self.moves.items():
            with self.subTest(move=name):
                scene = inhand.Scene(inhand.MOVES[name])
                weights, omega = inhand.load(scene)
                every, track = inhand.frame_steps(scene, 30), []
                self.assertAlmostEqual(every * scene.m.opt.timestep, doc["step_s"], places=6)
                run = inhand.rollout(scene, weights, doc["seconds"], omega=omega, on_step=lambda k, turns, lean: track.append((turns, lean)) if k % every == 0 else None)
                sense = -1.0 if inhand.MOVES[name].either and run["turns"] < 0 else 1.0
                self.assertEqual(len(track), m["media"]["frames"])
                self.assertAlmostEqual(sense * run["turns"], m["report"]["nominal"]["turned"], places=2)
                # a run repeats exactly on one machine; across processors a turn count may differ in the last digits
                self.assertLess(max(abs(sense * t - kept) for (t, _), kept in zip(track, m["tracks"]["turns"])), 0.02)
                self.assertLess(max(abs(a - kept) for (_, a), kept in zip(track, m["tracks"]["lean_deg"])), 0.5)
                # what the page draws as the target of a joint is what the tool sends
                at = 3.21
                sent = np.clip(inhand.command(weights, at, omega), scene.lo, scene.hi)
                w = np.array(m["weights"])
                drawn = np.clip(w[0] + w[1] * np.sin(doc["omega"] * at) + w[2] * np.cos(doc["omega"] * at), doc["lo"], doc["hi"])
                self.assertLess(float(np.abs(sent - drawn).max()), 1e-4)


if __name__ == "__main__":
    unittest.main()
