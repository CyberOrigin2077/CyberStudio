"""In-hand rotation of a sphere on the CyberDex hand, by an open-loop controller that has no network.

    python tools/physics/spin.py                    # measure the committed controller
    python tools/physics/spin.py --search           # find a controller again (about 25 minutes on 12 cores)
    python tools/physics/spin.py --film spin.mp4    # film the committed controller (needs ffmpeg)

The hand lies palm up on an ideal wrist with a ball resting on it. Every finger joint is sent

    target = offset + a * sin(w t) + b * cos(w t)

with one frequency for the whole hand: three numbers per joint, 63 in all, and no feedback of any kind. The servo
clips a target to the range of its joint. A few links push the ball round while the others and the palm hold it,
and the ball turns about the vertical.

The task, the form of the controller and the measures (turns in 20 s, time without contact, random starts) follow
revo3-heuristic-learning by Lixin Xu (MIT), which does this on another hand; the ball has the radius,
mass and friction of that scene. No code or model of it is used here. The numbers are found by CMA-ES on the
simulator alone and then rounded to one byte each.

What this is not: the servo gains and joint ranges of the hand model are placeholders (see hand_model.py), the wrist
is ideal, and nothing here was run on a real hand. The 63 numbers fit this scene: the ball is lost at friction 0.45
and below, with a ball 2 mm smaller, with the palm tilted 10 degrees toward the wrist, and with a softer contact or
more spin friction in the contact model. Halving or doubling the servo gains keeps the ball.

Needs mujoco (4.x) and numpy. Nothing in the `cyberstudio` package imports this.
"""
from __future__ import annotations

import argparse
import json
import multiprocessing
import subprocess
import sys
import time
from pathlib import Path

import mujoco as mj
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from rig import HAND, SIDE, Rig, quat_axis  # noqa: E402

CONTROLLER = HAND / "spin.json"
SCHEMA = "cyberstudio.spin_controller/v1"
PALM_UP = quat_axis([1, 0, 0], -np.pi / 2)        # hand model frame: fingers +x, palm -y
HAND_POS = (0.0, 0.0, 0.2)
BALL_RADIUS, BALL_MASS, BALL_MU = 0.038, 0.0634, 1.1     # the ball of the reference scene
BALL_DROP = (0.1, 0.0, 0.249)                     # released a millimetre above the open hand; it comes to rest on the palm
BALL_SOLREF = "0.005 1"                           # a rigid ball: MuJoCo's default contact lets the fingertips sink in by millimetres
OMEGA = 8.0                                       # rad/s, as in the reference: one cycle takes 0.79 s
SECONDS = 20.0
OUT_OF_HAND = 0.06                                # the ball centre this far from where it started counts as lost
SPREAD = 0.003                                    # random starts: the ball moved by up to this much along each axis
AMPLITUDE = 0.5                                   # rad, the largest sine or cosine weight one byte can hold
DEPTH_OK = 1.0                                    # mm: mean depth of the deepest contact the search accepts
FINGERS = {1: 5, 2: 4, 3: 4, 4: 4, 5: 4}


def ball_xml(mu):
    return (f'<body name="ball" pos="{BALL_DROP[0]} {BALL_DROP[1]} {BALL_DROP[2]}"><freejoint name="ball_free"/>'
            f'<geom name="ball_geom" type="sphere" size="{BALL_RADIUS}" mass="{BALL_MASS}" friction="{mu} 0.005 0.0005" '
            f'solref="{BALL_SOLREF}" priority="1" condim="4" contype="1" conaffinity="2" rgba="0.93 0.36 0.14 1"/>'
            f'<geom name="ball_band" type="cylinder" size="{BALL_RADIUS + 0.0003} 0.002" contype="0" conaffinity="0" '
            f'density="0" rgba="0.97 0.95 0.9 1"/>'
            f'<geom name="ball_mark" type="cylinder" size="{BALL_RADIUS + 0.0003} 0.002" euler="1.5708 0 0" contype="0" '
            f'conaffinity="0" density="0" rgba="0.1 0.2 0.16 1"/></body>')


class Scene:
    """The hand palm up with the ball at rest on it. `mu` is the sliding friction between the ball and the hand."""

    def __init__(self, mu=BALL_MU):
        self.rig = r = Rig(world=ball_xml(mu), hand_pos=HAND_POS, hand_quat=PALM_UP)
        self.m, self.d = m, d = r.m, r.d
        self.mu = mu
        self._fingers_collide()
        self.ball = m.body("ball").id
        self.ball_geom = m.geom("ball_geom").id
        j = m.joint("ball_free").id
        self.ball_q, self.ball_v = int(m.jnt_qposadr[j]), int(m.jnt_dofadr[j])
        self.names = [m.joint(m.actuator_trnid[a, 0]).name for a in range(m.nu)]
        self.lo, self.hi = m.actuator_ctrlrange[:, 0].copy(), m.actuator_ctrlrange[:, 1].copy()
        self.flexed = np.array([r.flexed[n] for n in self.names])
        self.spread = np.array([Rig.finger(n)[0] > 1 and Rig.finger(n)[1] == 2 for n in self.names])
        d.ctrl[:] = 0.0
        for _ in range(int(1.0 / m.opt.timestep)):
            mj.mj_step(m, d)
        self.rest_q, self.rest_v, self.rest_ball = d.qpos.copy(), d.qvel.copy() * 0.0, d.xpos[self.ball].copy()
        if np.linalg.norm(self.rest_ball - BALL_DROP) > 0.01:
            raise RuntimeError(f"the ball did not come to rest on the open hand: it is at {self.rest_ball.round(3)}")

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
        m, d = self.m, self.d
        mj.mj_resetData(m, d)
        d.qpos[:], d.qvel[:] = self.rest_q, self.rest_v
        d.qpos[self.ball_q:self.ball_q + 3] += np.asarray(offset, float)
        d.mocap_pos[self.rig.mocap], d.mocap_quat[self.rig.mocap] = HAND_POS, PALM_UP
        d.ctrl[:] = 0.0
        mj.mj_forward(m, d)


def command(weights, t, omega=OMEGA):
    """Joint targets at time t, before the servo clips them to the joint range. `weights` is (3, joints): offset,
    sine weight, cosine weight, in radians."""
    return weights[0] + weights[1] * np.sin(omega * t) + weights[2] * np.cos(omega * t)


def rollout(scene, weights, seconds=SECONDS, offset=(0.0, 0.0, 0.0), omega=OMEGA, on_step=None):
    """Run the controller from the ball at rest. Returns what happened to the ball."""
    m, d = scene.m, scene.d
    scene.reset(offset)
    start = d.xpos[scene.ball].copy()
    dt, steps = m.opt.timestep, int(round(seconds / m.opt.timestep))
    turn = np.zeros(3)
    air = far = deep = depth = touching = 0.0
    saturated = 0
    lost = None
    for k in range(steps):
        d.ctrl[:] = command(weights, d.time, omega)
        mj.mj_step(m, d)
        turn += d.xmat[scene.ball].reshape(3, 3) @ d.qvel[scene.ball_v + 3:scene.ball_v + 6] * dt
        on_ball, now = 0, 0.0
        for i in range(d.ncon):
            c = d.contact[i]
            if c.geom[0] == scene.ball_geom or c.geom[1] == scene.ball_geom:
                on_ball += 1
                now = max(now, -c.dist)
        deep, depth = max(deep, now), depth + now
        air += on_ball == 0
        touching += on_ball
        saturated += int(np.sum(np.abs(d.actuator_force) >= m.actuator_forcerange[:, 1] - 1e-9))
        far = max(far, float(np.linalg.norm(d.xpos[scene.ball] - start)))
        if on_step is not None:
            on_step(k)
        if far > OUT_OF_HAND or not np.isfinite(d.qpos).all():
            lost = d.time
            break
    n = k + 1
    return {"turns": float(turn[2] / (2 * np.pi)), "tilt_turns": float(np.hypot(turn[0], turn[1]) / (2 * np.pi)),
            "seconds": float(n * dt), "lost_at_s": lost, "no_contact": float(air / n), "contacts": float(touching / n),
            "drift_mm": far * 1000, "depth_mm": depth / n * 1000, "deepest_mm": deep * 1000,
            "servo_at_limit": float(saturated / (n * m.nu))}


def score(result, seconds):
    """What the search maximises, in turns per 20 s: turns about the vertical, less a charge for tumbling, for letting
    go of the ball, for pressing into it deeper than the contact model is good for, and for losing it."""
    per = SECONDS / seconds
    s = (result["turns"] - 0.3 * result["tilt_turns"]) * per - 20.0 * result["no_contact"] - 3.0 * max(0.0, result["depth_mm"] - DEPTH_OK)
    if result["lost_at_s"] is not None:
        s -= 10.0 * (1.0 - result["seconds"] / seconds) + 2.0
    return s


def starts(count, seed=0):
    """The ball at rest, then `count - 1` random starts within +-SPREAD along each axis."""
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


def load(scene, path=CONTROLLER):
    doc = json.loads(Path(path).read_text())
    assert doc["schema"] == SCHEMA and doc["joints"] == scene.names, "controller does not match this hand model"
    return from_bytes(scene, bytes.fromhex(doc["bytes"])), float(doc["omega"])


def save(scene, weights, omega, note, path=CONTROLLER):
    doc = {"schema": SCHEMA, "hand": f"cyberdex/{SIDE}.xml", "joints": scene.names,
           "omega": omega, "amplitude": AMPLITUDE,
           "encoding": "3 rows of one byte per joint: offset = lo + b/255*(hi-lo); sine and cosine weight = (b-128)/127*amplitude",
           "bytes": to_bytes(scene, weights).hex(), "found_by": note}
    Path(path).write_text(json.dumps(doc, indent=1) + "\n")


# --------------------------------------------------------------------------------------------- measure
def measure(weights, omega=OMEGA, mus=(0.4, 0.5, 0.7, 0.9, BALL_MU, 1.5), count=10, seed=1):
    """The measures of the reference: turns in 20 s, time without contact, and random starts; then other frictions."""
    scene = Scene()
    nominal = rollout(scene, weights, omega=omega)
    runs = [rollout(scene, weights, offset=o, omega=omega) for o in starts(count + 1, seed)[1:]]
    kept = [r for r in runs if r["lost_at_s"] is None]
    report = {"seconds": SECONDS, "omega": omega, "weights_bytes": int(weights.size), "nominal": nominal,
              "random_starts": {"count": count, "spread_mm": SPREAD * 1000, "kept": len(kept),
                                "turns_min": min(r["turns"] for r in runs), "turns_mean": float(np.mean([r["turns"] for r in runs])),
                                "no_contact_max": max(r["no_contact"] for r in runs)},
              "friction": {}}
    for mu in mus:
        r = nominal if mu == BALL_MU else rollout(Scene(mu), weights, omega=omega)
        report["friction"][str(mu)] = {"turns": r["turns"], "lost_at_s": r["lost_at_s"], "no_contact": r["no_contact"]}
    return report


def show(report):
    n, s = report["nominal"], report["random_starts"]
    print(f"{report['weights_bytes']} bytes of weights, {report['omega']:g} rad/s, {report['seconds']:g} s")
    print(f"  ball at rest: {n['turns']:.2f} turns about the vertical, {n['tilt_turns']:.2f} about other axes, "
          f"without contact {100 * n['no_contact']:.1f} % of the time, "
          f"{'kept' if n['lost_at_s'] is None else 'lost at %.1f s' % n['lost_at_s']}, moved at most {n['drift_mm']:.0f} mm, "
          f"contact depth {n['depth_mm']:.2f} mm on average and {n['deepest_mm']:.2f} mm at most, "
          f"servos at their force limit {100 * n['servo_at_limit']:.1f} % of the time")
    print(f"  {s['count']} random starts within {s['spread_mm']:g} mm: kept {s['kept']} of {s['count']}, "
          f"turns {s['turns_min']:.2f} at least and {s['turns_mean']:.2f} on average")
    for mu, r in report["friction"].items():
        print(f"  friction {mu}: {r['turns']:.2f} turns, " + ("kept" if r["lost_at_s"] is None else f"lost at {r['lost_at_s']:.1f} s"))


# --------------------------------------------------------------------------------------------- search
_SCENES = {}


def _evaluate(job):
    x, seconds, offsets, mus = job
    weights = np.asarray(x).reshape(3, -1)
    total = []
    for mu in mus:
        scene = _SCENES.setdefault(mu, Scene(mu))
        w = from_bytes(scene, to_bytes(scene, weights))        # the search sees what the bytes will do
        total += [score(rollout(scene, w, seconds, o), seconds) for o in offsets]
    return float(np.mean(total) - 0.5 * np.std(total))


def first_guess(scene, curl=0.25):
    w = np.zeros((3, scene.m.nu))
    w[0] = np.where(scene.spread, 0.0, curl * scene.flexed)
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


STAGES = ((4.0, 1, (BALL_MU,)), (10.0, 4, (BALL_MU,)), (12.0, 3, (0.5, 0.8, BALL_MU)))   # seconds, starts, frictions


def search(generations=300, popsize=48, seed=0, workers=None, stages=STAGES, start=None, first=0):
    """Short runs from the ball at rest first, then longer runs from several starts, then at three frictions.
    `start` and `first` continue from a controller at a later stage."""
    scene = Scene()
    x = (first_guess(scene) if start is None else np.asarray(start)).ravel()
    with multiprocessing.get_context("spawn").Pool(workers) as pool:
        for i, (seconds, count, mus) in enumerate(stages):
            if i < first:
                continue
            offsets = starts(count, seed + 100)
            print(f"stage {i + 1}: {seconds:g} s, {count} start(s), friction {mus}", flush=True)
            x, f = cma_es(lambda xs: pool.map(_evaluate, [(row, seconds, offsets, mus) for row in xs]), x, 0.12 if i == 0 else 0.04,
                          generations if i == 0 else generations // 2, popsize, seed + i)
            x = from_bytes(scene, to_bytes(scene, x.reshape(3, -1))).ravel()      # each stage starts from what the bytes hold
    return scene, x.reshape(3, -1)


# --------------------------------------------------------------------------------------------- film
def film(weights, omega, path, seconds=10.0, fps=30, size=(960, 720), mu=BALL_MU):
    scene = Scene(mu)
    scene.m.vis.global_.offwidth, scene.m.vis.global_.offheight = size
    renderer = mj.Renderer(scene.m, size[1], size[0])
    cam = mj.MjvCamera()
    cam.lookat[:] = (0.076, -0.017, 0.231)
    cam.distance, cam.azimuth, cam.elevation = 0.33, 152, -42
    ff = subprocess.Popen(["ffmpeg", "-y", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{size[0]}x{size[1]}",
                           "-r", str(fps), "-i", "-", "-pix_fmt", "yuv420p", "-crf", "20", str(path)], stdin=subprocess.PIPE)
    every = int(round(1 / (fps * scene.m.opt.timestep)))

    def frame(k):
        if k % every == 0:
            renderer.update_scene(scene.d, cam)
            ff.stdin.write(renderer.render().tobytes())

    result = rollout(scene, weights, seconds, omega=omega, on_step=frame)
    ff.stdin.close()
    ff.wait()
    renderer.close()
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--search", action="store_true", help="find a controller and write it to cyberdex/spin.json")
    ap.add_argument("--generations", type=int, default=300)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--film", metavar="MP4", help="film the controller")
    ap.add_argument("--json", action="store_true", help="print the measurements as JSON")
    a = ap.parse_args(argv)
    if a.search:
        t = time.time()
        scene, weights = search(a.generations, seed=a.seed)
        save(scene, weights, OMEGA, f"CMA-ES on the simulator, seed {a.seed}, {a.generations} generations, mujoco {mj.__version__}")
        print(f"wrote {CONTROLLER} after {time.time() - t:.0f} s")
    scene = Scene()
    weights, omega = load(scene)
    if a.film:
        film(weights, omega, a.film)
        print("wrote", a.film)
        return
    report = measure(weights, omega)
    print(json.dumps(report, indent=1)) if a.json else show(report)


if __name__ == "__main__":
    main()
