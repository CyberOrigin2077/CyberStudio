"""In-hand moves of the CyberDex hand, each an open-loop controller of 63 bytes that has no network.

    python tools/physics/inhand.py                    # measure the committed controller of every move
    python tools/physics/inhand.py cube               # measure one move
    python tools/physics/inhand.py cube --search      # find its controller again (about two hours with 5 processes)
    python tools/physics/inhand.py cube --refine      # run the last stage of the search again, from the committed controller
    python tools/physics/inhand.py cube --film cube.mp4    # film it (needs ffmpeg)
    python tools/physics/inhand.py --page             # write what the screen at /inhand shows (needs ffmpeg)

A move is a piece, a hand pose and an axis to turn the piece about (`MOVES`). Every finger joint is sent

    target = offset + a * sin(w t) + b * cos(w t)

with one frequency for the whole hand: three numbers per joint, 63 in all, and no feedback of any kind. The servo
clips a target to the range of its joint. The numbers of a move are found by CMA-ES on the simulator alone, rounded
to one byte each, and kept in `cyberdex/inhand/<move>.json`.

Every move is measured the same way. Three checks decide whether a controller belongs here (`ENTRY`): from the
piece at rest, from ten random starts, and at three frictions, a run must keep the piece and turn it at least
`MIN_TURNS` times in 20 s. The other conditions (more frictions, a piece a little larger or smaller, other servo
gains, a tilted hand) are reported as they come out, including where the piece is lost.

The sphere rotation (`spin`), the form of the controller and the measures (turns in 20 s, time without contact,
random starts) follow revo3-heuristic-learning by Lixin Xu (MIT), which does it on another hand; the ball has the
radius, mass and friction of that scene. No code or model of it is used here.

What this is not: the servo gains and joint ranges of the hand model are placeholders (see hand_model.py), the wrist
is ideal, the mass and friction of every piece are assumed, and nothing here was run on a real hand. The 63 numbers
of a move fit its scene.

Needs mujoco (4.x) and numpy. Nothing in the `cyberstudio` package imports this: the screen at /inhand reads the
files that `--page` writes.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import mujoco as mj
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rig import HAND, PALM_DOWN, SIDE, Rig, quat_axis  # noqa: E402

CONTROLLERS = HAND / "inhand"
PAGE = Path(__file__).resolve().parents[2] / "cyberstudio" / "web" / "assets" / "physics"      # the files of the screen at /inhand
SCHEMA = "cyberstudio.inhand/v1"
PALM_UP = quat_axis([1, 0, 0], -np.pi / 2)        # hand model frame: fingers +x, palm -y
HAND_POS = (0.0, 0.0, 0.2)
MU = 1.1                                          # sliding friction between a piece and the hand, as in the reference scene
SOLREF = "0.005 1"                                # a rigid piece: MuJoCo's default contact lets the fingertips sink in by millimetres
OMEGA = 8.0                                       # rad/s, as in the reference: one cycle takes 0.79 s
SECONDS = 20.0
MIN_TURNS = 2.0                                   # in 20 s: less than this is not a move
OUT_OF_HAND = 0.06                                # a free piece whose centre is this far from where it started counts as lost
SPREAD = 0.003                                    # random starts: the piece moved by up to this much along each axis
AMPLITUDE = 0.5                                   # rad, the largest sine or cosine weight one byte can hold
DEPTH_OK = 1.0                                    # mm: mean depth of the deepest contact the search accepts
LEAN_AIM = 2 / 3                                  # share of the lean a move allows within which the search credits every turn
FINGERS = {1: 5, 2: 4, 3: 4, 4: 4, 5: 4}
ENTRY = {"friction": (0.9, MU, 1.3), "starts": 10, "no_contact": 0.05, "depth_mm": 1.5}
FRICTIONS = (0.4, 0.5, 0.7, 0.9, MU, 1.3, 1.5)
GROWTH_MM = (-3.0, -2.0, -1.0, 1.0, 2.0, 3.0)
GAINS = (0.5, 2.0)
TILTS = {"fingertips": (1, 0), "wrist": (-1, 0), "thumb": (0, -1), "little finger": (0, 1)}   # the way the piece would slide, palm up
TILT_DEG = (5.0, 10.0)
ORANGE, CREAM, DARK = "0.93 0.36 0.14 1", "0.97 0.95 0.9 1", "0.1 0.2 0.16 1"


def _solid(shape, mass, mu):
    return (f'<geom name="piece_geom" {shape} mass="{mass}" friction="{mu} 0.005 0.0005" solref="{SOLREF}" priority="1" '
            f'condim="4" contype="1" conaffinity="2" rgba="{ORANGE}"/>')


def _mark(name, shape, rgba):
    return f'<geom name="piece_{name}" {shape} contype="0" conaffinity="0" density="0" rgba="{rgba}"/>'


def ball(mu, grow):
    """The ball of the reference scene, released a millimetre above the open hand."""
    r = 0.038 + grow
    return ('<body name="piece" pos="0.1 0 0.249"><freejoint name="piece_free"/>' + _solid(f'type="sphere" size="{r}"', 0.0634, mu)
            + _mark("band", f'type="cylinder" size="{r + 0.0003} 0.002"', CREAM)
            + _mark("mark", f'type="cylinder" size="{r + 0.0003} 0.002" euler="1.5708 0 0"', DARK) + '</body>')


def cube(mu, grow):
    """A 50 mm cube lying flat on the open hand."""
    h = 0.025 + grow
    return (f'<body name="piece" pos="0.1 0 {0.2115 + h}"><freejoint name="piece_free"/>' + _solid(f'type="box" size="{h} {h} {h}"', 0.075, mu)
            + _mark("band", f'type="box" size="{h + 0.0003} {h + 0.0003} 0.002"', CREAM)
            + _mark("mark", f'type="box" size="{h * 0.8} 0.002 0.0003" pos="0 0 {h}"', DARK) + '</body>')


def rod(mu, grow):
    """A rod 28 mm thick and 110 mm long lying across the curled fingers."""
    r = 0.014 + grow
    return (f'<body name="piece" pos="0.072 0.01 {0.2175 + r}" euler="1.5708 0 0"><freejoint name="piece_free"/>'
            + _solid(f'type="cylinder" size="{r} 0.055"', 0.04, mu)
            + _mark("band", f'type="box" size="0.003 0.0004 0.055" pos="0 {r} 0"', CREAM)
            + _mark("mark", f'type="cylinder" size="{r + 0.0003} 0.002" pos="0 0 0.05"', DARK) + '</body>')


KNOB_DRAG = 0.03                                  # N m of dry friction in the bearing of the knob


def knob(mu, grow):
    """A knob 60 mm across on a panel under the hand. It turns on a bearing with dry friction and cannot come off."""
    r = 0.03 + grow
    return (f'<geom name="panel" type="box" size="0.12 0.12 0.004" pos="0.105 0 0.122" contype="1" conaffinity="2" rgba="{DARK}"/>'
            f'<body name="piece" pos="0.105 0 0.148"><joint name="piece_hinge" type="hinge" axis="0 0 1" frictionloss="{KNOB_DRAG}" '
            # With MuJoCo's default softness the bearing creeps at 0.6 rad/s under 80 % of its friction; this stiff it holds.
            f'solreffriction="0.004 1" solimpfriction="0.999 0.9999 0.0001" damping="0.001" armature="0.00002"/>' + _solid(f'type="cylinder" size="{r} 0.02"', 0.05, mu)
            + _mark("band", f'type="box" size="0.0004 0.003 0.02" pos="{r} 0 0"', CREAM)
            + _mark("mark", f'type="box" size="{r * 0.5} 0.003 0.0004" pos="{r * 0.5} 0 0.02"', CREAM) + '</body>')

@dataclass(frozen=True)
class Move:
    name: str
    about: str
    piece: Callable[[float, float], str]          # (friction, growth in metres) -> the body "piece" and what stands around it
    axis: tuple = (0.0, 0.0, 1.0)                 # the piece is to turn about this
    frame: str = "world"                          # "body" for an axis that moves with the piece
    hand_quat: tuple = tuple(PALM_UP)
    cradle: float = 0.0                           # curl of the fingers while the piece comes to rest, as a fraction of full flexion
    guess: float = 0.25                           # curl the search starts from
    either: bool = False                          # either sense of rotation counts
    lean: float | None = None                     # degrees the axis fixed in the piece may lean from where it started
    air: float = 20.0                             # what the search charges for a run spent entirely without contact
    frictions: tuple = (0.8, MU, 1.4)             # of the last stage of the search
    camera: tuple = ((0.076, -0.017, 0.231), 0.33, 152, -42)     # lookat, distance, azimuth, elevation
    title: str = ""                               # the name of the move on the screen
    what: str = ""                                # the piece, in words

    @property
    def controller(self):
        return CONTROLLERS / f"{self.name}.json"


MOVES = {m.name: m for m in (
    Move("spin", "a ball resting on the open hand turns about the vertical", ball, frictions=(0.5, 0.8, MU),
         title="Spin a ball", what="a ball 76 mm across, 63 g"),
    Move("cube", "a cube lying on the open hand turns about the vertical and stays on the same face", cube, lean=20.0,
         title="Turn a cube", what="a cube of 50 mm, 75 g"),
    Move("roll", "a rod lying across the curled fingers turns about its own length and keeps pointing the same way", rod,
         frame="body", cradle=0.3, guess=0.3, either=True, lean=20.0, title="Roll a rod", what="a rod 28 mm thick and 110 mm long, 40 g"),
    Move("knob", "a knob on a panel under the hand turns against the friction of its bearing", knob, hand_quat=tuple(PALM_DOWN),
         guess=0.4, air=0.0, camera=((0.1, 0.0, 0.16), 0.38, 150, -20), title="Turn a knob",
         what=f"a knob 60 mm across on a bearing with {KNOB_DRAG} N m of dry friction"),
)}


class Scene:
    """The hand with the piece of a move at rest. `mu` is the sliding friction between the piece and the hand, `grow`
    makes the piece larger (metres, at the same mass), `gain` scales the servo gains, and `tilt` (degrees along the
    fingers, degrees across them) leans gravity as a tilted hand would."""

    def __init__(self, move, mu=MU, grow=0.0, gain=1.0, tilt=(0.0, 0.0)):
        self.move, self.mu = move, mu
        self.rig = r = Rig(world=move.piece(mu, grow), hand_pos=HAND_POS, hand_quat=move.hand_quat, kp_scale=gain)
        self.m, self.d = m, d = r.m, r.d
        tx, ty = np.radians(tilt)
        m.opt.gravity[:] = 9.81 * np.array([np.sin(tx), np.sin(ty), -np.sqrt(max(0.0, 1 - np.sin(tx) ** 2 - np.sin(ty) ** 2))])
        self._fingers_collide()
        self.piece = m.body("piece").id
        self.piece_geoms = {g for g in range(m.ngeom) if m.geom_bodyid[g] == self.piece and m.geom_contype[g]}
        j = int(m.body_jntadr[self.piece])
        self.free = m.jnt_type[j] == mj.mjtJoint.mjJNT_FREE
        self.piece_q = int(m.jnt_qposadr[j])
        self.axis = np.asarray(move.axis, float) / np.linalg.norm(move.axis)
        self.in_piece = self.axis if move.frame == "body" else d.xmat[self.piece].reshape(3, 3).T @ self.axis
        self.names = [m.joint(m.actuator_trnid[a, 0]).name for a in range(m.nu)]
        self.lo, self.hi = m.actuator_ctrlrange[:, 0].copy(), m.actuator_ctrlrange[:, 1].copy()
        self.flexed = np.array([r.flexed[n] for n in self.names])
        self.spread = np.array([Rig.finger(n)[0] > 1 and Rig.finger(n)[1] == 2 for n in self.names])
        self.cradle = np.where(self.spread, 0.0, move.cradle * self.flexed)
        start = d.xpos[self.piece].copy()
        d.ctrl[:] = self.cradle
        r.settle()
        for _ in range(int(1.0 / m.opt.timestep)):
            mj.mj_step(m, d)
        self.rest_q, self.rest_v, self.rest = d.qpos.copy(), d.qvel.copy() * 0.0, d.xpos[self.piece].copy()
        if np.linalg.norm(self.rest - start) > OUT_OF_HAND:
            raise RuntimeError(f"the piece left the hand before the move started: it is at {self.rest.round(3)}")

    def _fingers_collide(self):
        """The rig lets hand links pass through each other, which a search would use. Links of different fingers
        collide here, and the outer links collide with the palm. Links of one finger, and the knuckle links against
        the palm, overlap as modelled and stay exempt."""
        m = self.m
        palm_bit, bit = 4, {f: 8 << f for f in FINGERS}
        for g in range(m.ngeom):
            name = m.geom(g).name
            if not name.endswith("_col"):
                continue
            if "_finger" not in name:
                if name == f"{SIDE}_palm_link_col":
                    m.geom_contype[g] |= palm_bit
                continue
            f, k = int(name.split("finger")[1][0]), int(name.split("link")[1][0])
            m.geom_contype[g] |= bit[f]
            m.geom_conaffinity[g] = sum(b for other, b in bit.items() if other != f)
            if k >= (4 if f == 1 else 3):
                m.geom_conaffinity[g] |= palm_bit

    def reset(self, offset=(0.0, 0.0, 0.0)):
        """The piece at rest, moved by `offset`. A piece that is held by the world stays, and the hand moves the other way."""
        m, d, rig = self.m, self.d, self.rig
        offset = np.asarray(offset, float)
        mj.mj_resetData(m, d)
        d.qpos[:], d.qvel[:] = self.rest_q, self.rest_v
        d.mocap_pos[rig.mocap], d.mocap_quat[rig.mocap] = HAND_POS, self.move.hand_quat
        if self.free:
            d.qpos[self.piece_q:self.piece_q + 3] += offset
        else:
            d.mocap_pos[rig.mocap] -= offset
            d.qpos[rig.wrist_adr:rig.wrist_adr + 3] -= offset
        d.ctrl[:] = self.cradle
        mj.mj_forward(m, d)


def command(weights, t, omega=OMEGA):
    """Joint targets at time t, before the servo clips them to the joint range. `weights` is (3, joints): offset,
    sine weight, cosine weight, in radians."""
    return weights[0] + weights[1] * np.sin(omega * t) + weights[2] * np.cos(omega * t)


def rollout(scene, weights, seconds=SECONDS, offset=(0.0, 0.0, 0.0), omega=OMEGA, on_step=None):
    """Run the controller from the piece at rest. Returns what happened to the piece. `on_step` is called after
    every step with its number, the turns about the axis so far and the lean of the axis in degrees."""
    m, d = scene.m, scene.d
    scene.reset(offset)
    start = d.xpos[scene.piece].copy()
    upright = d.xmat[scene.piece].reshape(3, 3) @ scene.in_piece
    dt, steps = m.opt.timestep, int(round(seconds / m.opt.timestep))
    local = scene.move.frame == "body"
    turn, vel = np.zeros(3), np.zeros(6)
    air = far = deep = depth = touching = 0.0
    straight = 1.0
    saturated = 0
    lost = None
    for k in range(steps):
        d.ctrl[:] = command(weights, d.time, omega)
        mj.mj_step(m, d)
        mj.mj_objectVelocity(m, d, mj.mjtObj.mjOBJ_BODY, scene.piece, vel, local)
        turn += vel[:3] * dt
        on_piece, now = 0, 0.0
        for i in range(d.ncon):
            c = d.contact[i]
            if c.geom[0] in scene.piece_geoms or c.geom[1] in scene.piece_geoms:
                on_piece += 1
                now = max(now, -c.dist)
        deep, depth = max(deep, now), depth + now
        air += on_piece == 0
        touching += on_piece
        saturated += int(np.sum(np.abs(d.actuator_force) >= m.actuator_forcerange[:, 1] - 1e-9))
        far = max(far, float(np.linalg.norm(d.xpos[scene.piece] - start)))
        cosine = float(upright @ (d.xmat[scene.piece].reshape(3, 3) @ scene.in_piece))
        straight = min(straight, cosine)
        if on_step is not None:
            on_step(k, float(turn @ scene.axis) / (2 * np.pi), float(np.degrees(np.arccos(np.clip(cosine, -1.0, 1.0)))))
        if far > OUT_OF_HAND or not np.isfinite(d.qpos).all():
            lost = d.time
            break
    n = k + 1
    about = float(turn @ scene.axis)
    return {"turns": about / (2 * np.pi), "off_axis_turns": float(np.linalg.norm(turn - about * scene.axis) / (2 * np.pi)),
            "seconds": float(n * dt), "lost_at_s": lost, "no_contact": float(air / n), "contacts": float(touching / n),
            "drift_mm": far * 1000, "lean_deg": float(np.degrees(np.arccos(np.clip(straight, -1.0, 1.0)))),
            "depth_mm": depth / n * 1000, "deepest_mm": deep * 1000,
            "servo_at_limit": float(saturated / (n * m.nu))}


def turned(move, result):
    """Turns in the sense that counts, per 20 s."""
    turns = abs(result["turns"]) if move.either else result["turns"]
    return turns * SECONDS / result["seconds"]


def leans(move, result):
    """Degrees by which the axis of the piece leaned further than the move allows."""
    return 0.0 if move.lean is None else max(0.0, result["lean_deg"] - move.lean)


def works(move, result):
    return result["lost_at_s"] is None and turned(move, result) >= MIN_TURNS and not leans(move, result)


def steady(move, result):
    """Share of the turns the search credits: all of them while the axis of the piece leans little, none at the lean
    the move allows. A controller found right at that lean crosses it at the next change of the scene."""
    if move.lean is None:
        return 1.0
    return float(np.clip((move.lean - result["lean_deg"]) / (move.lean * (1 - LEAN_AIM)), 0.0, 1.0))


def score(move, result, seconds):
    """What the search maximises, in turns per 20 s: turns about the axis, less a charge for turning about anything
    else, for letting the axis of the piece lean, for letting go of the piece, for pressing into it deeper than the
    contact model is good for, and for losing it."""
    turns = abs(result["turns"]) if move.either else result["turns"]
    s = ((turns * steady(move, result) - 0.3 * result["off_axis_turns"]) * SECONDS / seconds - move.air * result["no_contact"]
         - 3.0 * max(0.0, result["depth_mm"] - DEPTH_OK) - 0.3 * leans(move, result))
    if result["lost_at_s"] is not None:
        s -= 10.0 * (1.0 - result["seconds"] / seconds) + 2.0
    return s


def starts(count, seed=0):
    """The piece at rest, then `count - 1` random starts within +-SPREAD along each axis."""
    rng = np.random.default_rng(seed)
    return [(0.0, 0.0, 0.0)] + [tuple(rng.uniform(-SPREAD, SPREAD, 3)) for _ in range(count - 1)]


# --------------------------------------------------------------------------------------------- one byte per number
def to_bytes(scene, weights):
    """Offsets as a fraction of the joint range, sine and cosine weights within +-AMPLITUDE: one byte each."""
    span = scene.hi - scene.lo
    off = np.clip(np.round((weights[0] - scene.lo) / span * 255), 0, 255)
    amp = np.clip(np.round(weights[1:] / AMPLITUDE * 127), -127, 127) + 128
    return bytes(np.concatenate([off, amp.ravel()]).astype(np.uint8))


def from_bytes(scene, data):
    b = np.frombuffer(data, np.uint8).astype(float).reshape(3, -1)
    return np.stack([scene.lo + b[0] / 255 * (scene.hi - scene.lo), (b[1] - 128) / 127 * AMPLITUDE, (b[2] - 128) / 127 * AMPLITUDE])


def load(scene, path=None):
    doc = json.loads(Path(path or scene.move.controller).read_text())
    assert doc["schema"] == SCHEMA and doc["move"] == scene.move.name and doc["joints"] == scene.names, \
        "controller does not match this move and hand model"
    return from_bytes(scene, bytes.fromhex(doc["bytes"])), float(doc["omega"])


def save(scene, weights, omega, note, path=None):
    doc = {"schema": SCHEMA, "move": scene.move.name, "hand": f"cyberdex/{SIDE}.xml", "joints": scene.names,
           "omega": omega, "amplitude": AMPLITUDE,
           "encoding": "3 rows of one byte per joint: offset = lo + b/255*(hi-lo); sine and cosine weight = (b-128)/127*amplitude",
           "bytes": to_bytes(scene, weights).hex(), "found_by": note}
    path = Path(path or scene.move.controller)
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps(doc, indent=1) + "\n")


# --------------------------------------------------------------------------------------------- measure
def _brief(move, result):
    return {"turns": result["turns"], "lost_at_s": result["lost_at_s"], "no_contact": result["no_contact"], "lean_deg": result["lean_deg"],
            "works": works(move, result)}


def _try(move, weights, omega, **scene):
    """One run in a changed scene. A piece that leaves the hand while it comes to rest is lost at once."""
    try:
        return _brief(move, rollout(Scene(move, **scene), weights, omega=omega))
    except RuntimeError:
        return {"turns": 0.0, "lost_at_s": 0.0, "no_contact": 1.0, "lean_deg": 0.0, "works": False}


def measure(move, weights, omega=OMEGA, seed=1):
    """The measures of the reference (turns in 20 s, time without contact, random starts), the checks that decide
    whether the controller belongs in the library, and the other conditions as they come out."""
    scene = Scene(move)
    nominal = rollout(scene, weights, omega=omega)
    runs = [rollout(scene, weights, offset=o, omega=omega) for o in starts(ENTRY["starts"] + 1, seed)[1:]]
    report = {"move": move.name, "about": move.about, "seconds": SECONDS, "omega": omega, "weights_bytes": int(weights.size),
              "nominal": nominal,
              "random_starts": {"count": len(runs), "spread_mm": SPREAD * 1000, "work": sum(works(move, r) for r in runs),
                                "kept": sum(r["lost_at_s"] is None for r in runs),
                                "turns_min": min(turned(move, r) for r in runs), "turns_mean": float(np.mean([turned(move, r) for r in runs])),
                                "no_contact_max": max(r["no_contact"] for r in runs)},
              "friction": {str(mu): _brief(move, nominal) if mu == MU else _try(move, weights, omega, mu=mu) for mu in FRICTIONS},
              "growth_mm": {f"{g:+g}": _try(move, weights, omega, grow=g / 1000) for g in GROWTH_MM},
              "servo_gain": {f"x{g:g}": _try(move, weights, omega, gain=g) for g in GAINS}}
    if scene.free:                                # a piece held by the world does not feel which way is down
        report["tilt"] = {f"{deg:g} deg toward the {name}": _try(move, weights, omega, tilt=(deg * x, deg * y))
                          for deg in TILT_DEG for name, (x, y) in TILTS.items()}
    report["entry"] = {
        "from rest": works(move, nominal) and nominal["depth_mm"] < ENTRY["depth_mm"]
                     and (not scene.free or nominal["no_contact"] < ENTRY["no_contact"]),
        "random starts": report["random_starts"]["work"] == len(runs),
        "friction": all(report["friction"][str(mu)]["works"] for mu in ENTRY["friction"])}
    report["belongs"] = all(report["entry"].values())
    return report


def show(report):
    n, s = report["nominal"], report["random_starts"]
    print(f"{report['move']}: {report['about']}")
    print(f"  {report['weights_bytes']} bytes of weights, {report['omega']:g} rad/s, {report['seconds']:g} s")
    print(f"  from rest: {n['turns']:.2f} turns about the axis, {n['off_axis_turns']:.2f} about others, "
          f"without contact {100 * n['no_contact']:.1f} % of the time, "
          f"{'kept' if n['lost_at_s'] is None else 'lost at %.1f s' % n['lost_at_s']}, moved at most {n['drift_mm']:.0f} mm, "
          f"its axis leaned at most {n['lean_deg']:.0f} degrees, "
          f"contact depth {n['depth_mm']:.2f} mm on average and {n['deepest_mm']:.2f} mm at most, "
          f"servos at their force limit {100 * n['servo_at_limit']:.1f} % of the time")
    print(f"  {s['count']} random starts within {s['spread_mm']:g} mm: {s['work']} of {s['count']} work, "
          f"turns {s['turns_min']:.2f} at least and {s['turns_mean']:.2f} on average")
    for title, key in (("friction", "friction"), ("piece larger by, mm", "growth_mm"), ("servo gains", "servo_gain"), ("hand tilted", "tilt")):
        for name, r in report.get(key, {}).items():
            fate = ("kept" if r["lost_at_s"] is None else f"lost at {r['lost_at_s']:.1f} s" if r["lost_at_s"]
                    else "leaves the hand before the move starts")
            print(f"  {title} {name}: {r['turns']:.2f} turns, {fate}" + ("" if r["works"] or r["lost_at_s"] is not None else ", does not count"))
    print("  entry checks: " + ", ".join(f"{k} {'pass' if v else 'FAIL'}" for k, v in report["entry"].items())
          + (" -> belongs in the library" if report["belongs"] else " -> does NOT belong in the library"))


# --------------------------------------------------------------------------------------------- search
_SCENES = {}


def _evaluate(job):
    name, x, seconds, offsets, mus = job
    move = MOVES[name]
    weights = np.asarray(x).reshape(3, -1)
    total = []
    for mu in mus:
        scene = _SCENES.setdefault((name, mu), Scene(move, mu))
        w = from_bytes(scene, to_bytes(scene, weights))        # the search sees what the bytes will do
        total += [score(move, rollout(scene, w, seconds, o), seconds) for o in offsets]
    return float(np.mean(total) - 0.5 * np.std(total))


def first_guess(scene):
    w = np.zeros((3, scene.m.nu))
    w[0] = np.where(scene.spread, 0.0, scene.move.guess * scene.flexed)
    return w


def cma_es(fun, x0, sigma, generations, popsize, seed, log=print):
    """(mu/mu_w, lambda)-CMA-ES after Hansen, maximising `fun` over batches of points."""
    rng = np.random.default_rng(seed)
    n, lam = len(x0), popsize
    mu = lam // 2
    w = np.log(mu + 0.5) - np.log(np.arange(1, mu + 1))
    w /= w.sum()
    mueff = 1 / np.sum(w ** 2)
    cc, cs = (4 + mueff / n) / (n + 4 + 2 * mueff / n), (mueff + 2) / (n + mueff + 5)
    c1 = 2 / ((n + 1.3) ** 2 + mueff)
    cmu = min(1 - c1, 2 * (mueff - 2 + 1 / mueff) / ((n + 2) ** 2 + mueff))
    damps = 1 + 2 * max(0.0, np.sqrt((mueff - 1) / (n + 1)) - 1) + cs
    chi = np.sqrt(n) * (1 - 1 / (4 * n) + 1 / (21 * n * n))
    mean, pc, ps, C = np.array(x0, float), np.zeros(n), np.zeros(n), np.eye(n)
    best_x, best_f = mean.copy(), -np.inf
    for g in range(generations):
        d2, B = np.linalg.eigh(C)
        D = np.sqrt(np.maximum(d2, 1e-20))
        y = (rng.standard_normal((lam, n)) * D) @ B.T
        x = mean + sigma * y
        f = np.asarray(fun(x))
        order = np.argsort(-f)
        if f[order[0]] > best_f:
            best_f, best_x = float(f[order[0]]), x[order[0]].copy()
        yw = w @ y[order[:mu]]
        mean = mean + sigma * yw
        ps = (1 - cs) * ps + np.sqrt(cs * (2 - cs) * mueff) * (B @ ((B.T @ yw) / D))
        hsig = np.linalg.norm(ps) / np.sqrt(1 - (1 - cs) ** (2 * (g + 1))) / chi < 1.4 + 2 / (n + 1)
        pc = (1 - cc) * pc + hsig * np.sqrt(cc * (2 - cc) * mueff) * yw
        C = ((1 - c1 - cmu) * C + c1 * (np.outer(pc, pc) + (1 - hsig) * cc * (2 - cc) * C)
             + cmu * (y[order[:mu]].T * w) @ y[order[:mu]])
        sigma *= np.exp(cs / damps * (np.linalg.norm(ps) / chi - 1))
        if log and (g % 10 == 0 or g == generations - 1):
            log(f"  generation {g:4d}: best {best_f:7.3f}, this one {f[order[0]]:7.3f}, median {np.median(f):7.3f}, step {sigma:.4f}")
    return best_x, best_f


def search(move, generations=300, popsize=48, seed=0, workers=None, start=None, first=0):
    """Short runs from the piece at rest first, then longer runs from several starts, then at three frictions.
    `start` and `first` continue from a controller at a later stage."""
    stages = ((4.0, 1, (MU,)), (10.0, 4, (MU,)), (12.0, 3, move.frictions))     # seconds, starts, frictions
    scene = Scene(move)
    x = (first_guess(scene) if start is None else np.asarray(start)).ravel()
    with multiprocessing.get_context("spawn").Pool(workers) as pool:
        for i, (seconds, count, mus) in enumerate(stages):
            if i < first:
                continue
            offsets = starts(count, seed + 100)
            print(f"stage {i + 1}: {seconds:g} s, {count} start(s), friction {mus}", flush=True)
            x, f = cma_es(lambda xs: pool.map(_evaluate, [(move.name, row, seconds, offsets, mus) for row in xs]), x,
                          0.12 if i == 0 else 0.04, generations if i == 0 else generations // 2, popsize, seed + i,
                          log=lambda line: print(line, flush=True))
            x = from_bytes(scene, to_bytes(scene, x.reshape(3, -1))).ravel()      # each stage starts from what the bytes hold
    return scene, x.reshape(3, -1)


# --------------------------------------------------------------------------------------------- film
def frame_steps(scene, fps):
    """Simulation steps between two frames of a film."""
    return max(1, int(round(1 / (fps * scene.m.opt.timestep))))


def film(move, weights, omega, path, seconds=10.0, fps=30, size=(960, 720), mu=MU, track=None, crf=20):
    """Films a run. `track` is a list that gets the turns and the lean of the piece at every frame."""
    scene = Scene(move, mu)
    scene.m.vis.global_.offwidth, scene.m.vis.global_.offheight = size
    renderer = mj.Renderer(scene.m, size[1], size[0])
    cam = mj.MjvCamera()
    cam.lookat[:], cam.distance, cam.azimuth, cam.elevation = move.camera
    every = frame_steps(scene, fps)
    rate = 1 / (every * scene.m.opt.timestep)          # a frame is a whole number of steps: the film runs at the speed of the run
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}",
                           "-r", f"{rate:.6f}", "-i", "-", "-pix_fmt", "yuv420p", "-crf", str(crf), "-g", "15", "-movflags", "+faststart", str(path)],
                          stdin=subprocess.PIPE)       # a key frame every half second, so that a screen can seek

    def frame(k, turns, lean):
        if k % every == 0:
            renderer.update_scene(scene.d, cam)
            ff.stdin.write(renderer.render().tobytes())
            if track is not None:
                track.append((turns, lean))

    result = rollout(scene, weights, seconds, omega=omega, on_step=frame)
    ff.stdin.close()
    ff.wait()
    renderer.close()
    return result


# --------------------------------------------------------------------------------------------- the screen at /inhand
def page(out=PAGE, fps=30, size=(800, 600)):
    """Writes what the screen at /inhand shows: for every move its bytes, its report, a film of the 20 s that are
    measured, and the turn and the lean of the piece at every frame of that film."""
    moves = []
    for move in MOVES.values():
        scene = Scene(move)
        weights, omega = load(scene)
        report = measure(move, weights, omega)
        name = f"inhand-{move.name}"
        track = []
        run = film(move, weights, omega, out / f"{name}.mp4", SECONDS, fps, size, track=track, crf=26)
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", "6", "-i", str(out / f"{name}.mp4"), "-frames:v", "1", "-q:v", "5",
                        str(out / f"{name}.jpg")], check=True)
        assert abs(run["turns"] - report["nominal"]["turns"]) < 1e-9, "the film is not the run that was measured"
        sense = -1.0 if move.either and run["turns"] < 0 else 1.0       # the screen counts turns in the sense the piece went
        shown = lambda r: {**{k: (round(v, 4) if isinstance(v, float) else v) for k, v in r.items()}, "turned": round(sense * r["turns"], 2)}
        report = {**{k: v for k, v in report.items() if k not in ("move", "about")},
                  "nominal": shown(report["nominal"]),
                  "random_starts": {k: (round(v, 4) if isinstance(v, float) else v) for k, v in report["random_starts"].items()},
                  **{key: {cond: shown(r) for cond, r in report[key].items()} for key in ("friction", "growth_mm", "servo_gain", "tilt") if key in report}}
        moves.append({"id": move.name, "title": move.title, "about": move.about, "piece": move.what, "lean_limit_deg": move.lean,
                      "held_by_the_world": not scene.free, "controller": f"tools/physics/cyberdex/inhand/{move.name}.json",
                      "bytes": to_bytes(scene, weights).hex(), "weights": [[round(float(v), 5) for v in row] for row in weights],
                      "media": {"film": f"{name}.mp4", "poster": f"{name}.jpg", "width": size[0], "height": size[1], "frames": len(track)},
                      "tracks": {"turns": [round(sense * t, 3) for t, _ in track], "lean_deg": [round(a, 1) for _, a in track]},
                      "report": report})
        print(f"{name}.mp4: {len(track)} frames, {moves[-1]['report']['nominal']['turned']} turns, {(out / (name + '.mp4')).stat().st_size / 1e6:.1f} MB")
    scene = Scene(MOVES["spin"])
    doc = {"version": 1, "seconds": SECONDS, "omega": OMEGA, "amplitude": AMPLITUDE, "simulator": f"MuJoCo {mj.__version__}",
           "step_s": round(frame_steps(scene, fps) * scene.m.opt.timestep, 6),      # between two frames of a film, and two values of a track
           "entry": {"min_turns": MIN_TURNS, "starts": ENTRY["starts"], "spread_mm": SPREAD * 1000, "friction": list(ENTRY["friction"])},
           "joints": scene.names, "lo": [round(float(v), 5) for v in scene.lo], "hi": [round(float(v), 5) for v in scene.hi],
           "moves": moves}
    (out / "inhand.json").write_text(json.dumps(doc, separators=(",", ":")) + "\n", encoding="utf-8")
    print(f"inhand.json: {len(moves)} moves, {sum(m['report']['belongs'] for m in moves)} pass the entry checks")
    return doc


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("move", nargs="?", choices=sorted(MOVES), help="one move; without it, every move is measured")
    ap.add_argument("--search", action="store_true", help="find a controller for the move and write it to cyberdex/inhand/")
    ap.add_argument("--refine", action="store_true", help="run the last stage of the search again, from the committed controller")
    ap.add_argument("--generations", type=int, default=300)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--workers", type=int, help="processes of the search (default: every core)")
    ap.add_argument("--film", metavar="MP4", help="film the controller of the move")
    ap.add_argument("--json", action="store_true", help="print the measurements as JSON")
    ap.add_argument("--page", action="store_true", help="write the files of the screen at /inhand: one film per move and inhand.json")
    a = ap.parse_args(argv)
    if a.page:
        return 0 if all(m["report"]["belongs"] for m in page()["moves"]) else 1
    if (a.search or a.refine or a.film) and not a.move:
        ap.error("--search, --refine and --film need a move")
    if a.search or a.refine:
        t = time.time()
        move, start = MOVES[a.move], None
        note = f"CMA-ES on the simulator, seed {a.seed}, {a.generations} generations, mujoco {mj.__version__}"
        if a.refine:
            start = load(Scene(move))[0]
            note = f"{json.loads(move.controller.read_text())['found_by']}; then the last stage again, seed {a.seed}"
        scene, weights = search(move, a.generations, seed=a.seed, workers=a.workers, start=start, first=2 if a.refine else 0)
        save(scene, weights, OMEGA, note)
        print(f"wrote {scene.move.controller} after {time.time() - t:.0f} s")
    reports = []
    for move in ([MOVES[a.move]] if a.move else MOVES.values()):
        weights, omega = load(Scene(move))
        if a.film:
            film(move, weights, omega, a.film)
            print("wrote", a.film)
            return 0
        reports.append(measure(move, weights, omega))
        if not a.json:
            show(reports[-1])
    if a.json:
        print(json.dumps(reports if not a.move else reports[0], indent=1))
    return 0 if all(r["belongs"] for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
