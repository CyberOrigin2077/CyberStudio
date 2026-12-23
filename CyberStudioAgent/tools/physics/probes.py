"""Scripted physics probes. Each one builds a small MuJoCo scene around the hand, runs a fixed script
(not a policy), records it at 50 Hz and checks the result against a number known in advance."""
from __future__ import annotations

import base64
from collections import defaultdict

import mujoco as mj
import numpy as np
from scipy.optimize import minimize

from materials import MATERIALS
from rig import PALM_DOWN, Rig, quat_axis, quat_mul

G = 9.81
FPS = 50
FINGER_STIFFNESS = 400.0     # N/m at the index fingertip with the placeholder servo gains, estimated from how a force loop lags on a stiff block
BENCH = '<geom name="table" type="box" size="0.6 0.5 0.02" pos="0.1 0 -0.02" friction="0.6 0.005 0.0001" contype="1" conaffinity="3"/>'


def b64(a, dtype):
    return base64.b64encode(np.ascontiguousarray(a, dtype=dtype).tobytes()).decode("ascii")


def smooth(x):
    x = float(np.clip(x, 0, 1))
    return x * x * (3 - 2 * x)


def check(label, expected, measured, unit, tol, kind="rel", note=""):
    if kind == "max":                                # measured must not exceed expected by more than tol
        err = max(0.0, measured - expected)
    else:
        err = abs(measured - expected) / abs(expected) if kind == "rel" else abs(measured - expected)
    return {"label": label, "expected": round(float(expected), 5), "measured": round(float(measured), 5), "unit": unit,
            "tolerance": tol, "tolerance_kind": kind, "error": round(float(err), 5), "pass": bool(err <= tol), "note": note}


class Recorder:
    """Samples the hand, the listed free bodies and flex bodies, the hand contacts and named channels."""

    def __init__(self, rig, objects=(), flexes=(), joints=()):
        self.rig, self.stride = rig, max(1, round(1 / (FPS * rig.dt)))
        m = rig.m
        self.objects = {n: m.body(n).id for n in objects}
        self.flexes = {n: mj.mj_name2id(m, mj.mjtObj.mjOBJ_FLEX, n) for n in flexes}
        self.joints = {n: int(m.jnt_qposadr[m.joint(n).id]) for n in joints}
        self.t, self.hand, self.contacts, self.events = [], [], [], []
        self.obj = defaultdict(list)
        self.flex = defaultdict(list)
        self.jq = defaultdict(list)
        self.ch = defaultdict(list)

    def due(self, step):
        return step % self.stride == 0

    def event(self, t, label):
        self.events.append({"t": round(float(t), 3), "label": label})

    def frame(self, t, contacts=None, **channels):
        rig, d, m = self.rig, self.rig.d, self.rig.m
        w = rig.wrist_adr
        self.t.append(t)
        self.hand.append(np.concatenate([d.qpos[w:w + 7], [d.qpos[rig.qadr[m.joint(j).name]] for j in rig.hinges]]))
        for n, b in self.objects.items():
            self.obj[n].append(np.concatenate([d.xpos[b], d.xquat[b]]))
        for n, f in self.flexes.items():
            a = m.flex_vertadr[f]
            self.flex[n].append(d.flexvert_xpos[a:a + m.flex_vertnum[f]].copy())
        for n, a in self.joints.items():
            self.jq[n].append(float(d.qpos[a]))
        cs = rig.hand_contacts() if contacts is None else contacts
        self.contacts.append([[*np.round(c["pos"], 4), *np.round(c["force"], 3), *np.round(c["normal"], 3),
                               round(c["fn"], 3), round(c["ft"], 3), round(c["mu"], 3)] for c in cs if c["fn"] > 0.005])
        for k, v in channels.items():
            self.ch[k].append(None if v is None else round(float(v), 5))

    def pack(self):
        m = self.rig.m
        out = {"fps": FPS, "frames": len(self.t), "duration": round(len(self.t) / FPS, 3),
               "hand": b64(np.array(self.hand), "<f4"), "contacts": self.contacts, "events": self.events,
               "channels": dict(self.ch), "objects": {}, "flex": {}, "joints": {k: [round(v, 4) for v in vs] for k, vs in self.jq.items()}}
        for n in self.objects:
            out["objects"][n] = b64(np.array(self.obj[n]), "<f4")
        for n, f in self.flexes.items():
            v = np.array(self.flex[n])
            lo, hi = v.min(axis=(0, 1)), v.max(axis=(0, 1))
            scale = float((hi - lo).max()) / 65535
            a, k = m.flex_shelldataadr[f], m.flex_shellnum[f]
            out["flex"][n] = {"verts": b64(np.round((v - lo) / scale), "<u2"), "origin": [round(float(x), 6) for x in lo], "scale": scale,
                              "nvert": int(v.shape[1]), "triangles": [int(x) for x in m.flex_shell[a:a + 3 * k]]}
        return out


def box_xml(name, half, pos, mu, extra=""):
    return (f'<geom name="{name}" type="box" size="{half[0]} {half[1]} {half[2]}" pos="{pos[0]} {pos[1]} {pos[2]}" '
            f'friction="{mu} 0.005 0.0001" priority="1" condim="3" contype="1" conaffinity="3" {extra}/>')


def static_box(name, half, pos, material=None, color=None):
    return {"name": name, "shape": "box", "half": list(half), "pos": list(pos), "quat": [1, 0, 0, 0], "material": material, "color": color}


# --------------------------------------------------------------------------------------------- friction strip
def friction_strip(tiles, force=2.0, speed=0.025):
    """Index fingertip pressed onto a row of tiles with a constant normal force and dragged across them."""
    L, W, T, X0 = 0.06, 0.05, 0.003, 0.20           # tile length, half width, half thickness; centre of the first tile
    mus = [MATERIALS[t]["mu"] for t in tiles]
    world = BENCH + "".join(box_xml(f"tile{i}", (L / 2, W, T), (X0 + i * L, 0, T), mu) for i, mu in enumerate(mus))
    rig = Rig(world, hand_pos=(0.03, 0.02, 0.16), hand_quat=quat_mul(quat_axis([0, 1, 0], np.radians(35)), PALM_DOWN), kp_scale=3)
    d, dt = rig.d, rig.dt
    rig.curl({3: 0.85, 4: 0.85, 5: 0.85}, thumb=[0, 0, 0, 0, 0], only={3: (1, 3, 4), 4: (1, 3, 4), 5: (1, 3, 4)})
    rig.settle()
    start = np.array([X0 - 0.018, 0.0, 2 * T + 0.010])
    rig.shift(start - rig.tip_pos(2))
    p = rig.wrist().copy()
    travel = (len(tiles) - 1) * L + 0.036
    t_drag, t_end = 2.2, 2.2 + travel / speed
    rec = Recorder(rig)
    rec.event(0.5, "approach")
    touched, samples = None, [[] for _ in tiles]
    for step in range(int((t_end + 0.8) / dt)):
        t = step * dt
        cs = rig.hand_contacts()
        fz = sum(c["force"][2] for c in cs)
        fn, ft = sum(c["fn"] for c in cs), sum(c["ft"] for c in cs)
        v = 0.0
        if t > 0.5 and touched is None:
            p[2] -= 0.02 * dt
            if fz > 0.05:
                touched = t
                rec.event(t, "touch")
        elif touched is not None and t < t_end:
            target = force * smooth((t - touched) / 0.8)
            p[2] += float(np.clip((fz - target) * 0.01, -0.03, 0.03)) * dt
            if t >= t_drag:
                v = speed
                p[0] += speed * dt
        elif t >= t_end:
            p[2] += 0.03 * dt
        rig.wrist()[:] = p
        rig.step()
        if step == int(t_drag / dt):
            rec.event(t, "drag")
        if step == int(t_end / dt):
            rec.event(t, "lift")
        x = rig.tip_pos(2)[0]
        i = int(np.clip(np.floor((x - (X0 - L / 2)) / L), 0, len(tiles) - 1))
        ratio = ft / fn if fn > 0.3 else None
        if ratio is not None and v > 0 and abs(x - (X0 + i * L)) < 0.3 * L:
            samples[i].append(ratio)
        if rec.due(step):
            rec.frame(t, cs, fn=fn, ft=ft, mu=ratio, mu_set=mus[i] if fn > 0.3 else None, power=ft * v * 1000)
    checks = [check(f"Friction coefficient on {MATERIALS[t]['name']}", mus[i], float(np.median(samples[i])), "", 0.03,
                    note="median of tangential over normal contact force while sliding over the middle of the tile") for i, t in enumerate(tiles)]
    fn_all = [f for f, pw in zip(rec.ch["fn"], rec.ch["power"]) if pw and pw > 0]
    checks.append(check("Normal force held while sliding", force, float(np.mean(fn_all)), "N", 0.05))
    out = rec.pack()
    out.update({
        "statics": [static_box(f"tile{i}", (L / 2, W, T), (X0 + i * L, 0, T), t) for i, t in enumerate(tiles)],
        "bodies": [], "checks": checks, "materials": list(tiles), "engine": {"timestep": dt, "integrator": "implicitfast"},
        "plots": [{"title": "Contact force", "unit": "N", "series": [["fn", "normal"], ["ft", "tangential"]]},
                  {"title": "Friction coefficient", "unit": "", "series": [["mu", "simulated"], ["mu_set", "material table"]]},
                  {"title": "Friction power", "unit": "mW", "series": [["power", "dissipated"]]}],
        "focus": [X0 + L, 0, 0.02], "view": {"distance": 0.42},
    })
    return out, rig


# --------------------------------------------------------------------------------------------- pinch, lift, slip
def _pinch_shape(flex, thick):
    """Grasp shape in the hand frame: index and middle slightly flexed as one jaw, the pad of the thumb opposite the
    middle of their two pads. Returns the world orientation that points the last phalanx of the fingers down with their
    pads facing +y, the point between the two finger pads and the midpoint of the two fingertips in the hand frame,
    the thumb joints as a function of its closure, and the gap between the pads when open and when closed."""
    k0 = Rig(hand_pos=(0, 0, 0), hand_quat=(1, 0, 0, 0))
    m0, d0 = k0.m, k0.d
    distal = [m0.body(f"right_finger{f}_link4").id for f in (2, 3)]
    pad_local = d0.xmat[distal[0]].reshape(3, 3).T @ np.array([0, -1.0, 0])     # the pad faces the palm side
    d0.qpos[:] = 0
    d0.qpos[3] = 1
    for n, a in k0.qadr.items():
        f, k = k0.finger(n)
        if f in (2, 3) and k != 2:
            d0.qpos[a] = flex * k0.flexed[n]
    mj.mj_kinematics(m0, d0)
    down = sum(d0.site_xpos[k0.tip[f]] - d0.xpos[b] for f, b in zip((2, 3), distal))      # along the last phalanx
    down /= np.linalg.norm(down)
    across = d0.site_xpos[k0.tip[2]] - d0.site_xpos[k0.tip[3]]
    across -= across.dot(down) * down
    palm_side = d0.xmat[distal[0]].reshape(3, 3) @ pad_local
    pad = np.cross(down, across)                      # normal of the plane through both fingertips; the index tip sits a little behind the middle one
    pad *= np.sign(pad.dot(palm_side)) / np.linalg.norm(pad)
    side = np.cross(pad, -down)                       # across the grasp, along the faces of the object
    tips = 0.5 * (d0.site_xpos[k0.tip[2]] + d0.site_xpos[k0.tip[3]])

    def skin(body):                                   # the collision surface of a link, in the hand frame
        b = m0.body(body).id
        g = next(g for g in range(m0.ngeom) if m0.geom_bodyid[g] == b and m0.geom_type[g] == mj.mjtGeom.mjGEOM_MESH and m0.geom_contype[g])
        i = m0.geom_dataid[g]
        vert = m0.mesh_vert[m0.mesh_vertadr[i]:m0.mesh_vertadr[i] + m0.mesh_vertnum[i]]
        return lambda: d0.geom_xpos[g] + vert @ d0.geom_xmat[g].reshape(3, 3).T

    # A flat face meets each finger where its surface reaches furthest towards the thumb, a little above the fingertip.
    pads = [v[np.argmax(v @ pad)] for v in (skin(f"right_finger{f}_link4")() for f in (2, 3))]
    grip = 0.5 * (pads[0] + pads[1])
    thumb = [f"right_finger1_joint{k}" for k in range(1, 6)]
    lim = np.array([m0.jnt_range[m0.joint(n).id] for n in thumb])
    last, inner = skin("right_finger1_link5"), [skin(f"right_finger1_link{k}") for k in (3, 4)]

    def thumb_pad(q):                                 # where the last link of the thumb reaches furthest towards the fingers
        for n, v in zip(thumb, q):
            d0.qpos[k0.qadr[n]] = v
        mj.mj_kinematics(m0, d0)
        v = last() - grip
        y = v @ pad
        w = np.exp(-(y - y.min()) / 0.0005)           # blended over the nearest half millimetre, so it moves smoothly with the joints
        return (w / w.sum()) @ v, min(((s() - grip) @ pad).min() for s in inner)

    def cost(q, gap):
        at, behind = thumb_pad(q)
        lead = min(0.0, behind - (at.dot(pad) + 0.0015))                # the links behind the pad stay behind it
        return (at.dot(pad) - gap) ** 2 + at.dot(side) ** 2 + at.dot(down) ** 2 + 4 * lead ** 2 + 1e-7 * np.sum(q ** 2)

    def reach(gap, seeds):
        q = min((minimize(cost, s, args=(gap,), bounds=lim, method="L-BFGS-B") for s in seeds), key=lambda r: r.fun).x
        at, _ = thumb_pad(q)
        return q, np.linalg.norm(at - gap * pad)

    # The thumb closes along the grasp axis, straight at the finger pads, as far in each direction from the thickness
    # of the object as it can follow that axis. Its closed end lies inside the object, so the thumb is stopped by it
    # and its servo turns the remaining error into force.
    STEP = 0.002
    q0, miss = reach(thick, [np.zeros(5)] + [np.random.default_rng(i).uniform(lim[:, 0], lim[:, 1]) for i in range(16)])
    if miss > 0.001:
        raise RuntimeError(f"the thumb does not reach the fingers across {thick * 1000:.0f} mm at this flexion")
    line = {0: q0}
    for way, most in ((1, int(0.030 / STEP)), (-1, int((thick - 0.002) / STEP))):
        for i in range(1, most + 1):
            q, miss = reach(thick + way * i * STEP, [line[way * (i - 1)]])
            if miss > 0.001:
                break
            line[way * i] = q
    order = sorted(line, reverse=True)                # from open to closed
    knots = np.array([line[i] for i in order])
    wide, tight = thick + order[0] * STEP, thick + order[-1] * STEP

    def closure(s):                                   # 0 open, 1 closed
        return np.array([np.interp(s, np.linspace(0.0, 1.0, len(knots)), knots[:, j]) for j in range(5)])

    R = np.stack([side, pad, -down])
    quat = np.zeros(4)
    mj.mju_mat2Quat(quat, R.flatten())
    return quat, R, grip, tips, closure, (wide, tight)


def pinch_lift(material, flex=0.40, margin=3.2, kp_scale=4, below=0.012):
    """Thumb against index and middle finger on a plate held by a fixture. The thumb closes under force control,
    the fixture lets go, the hand lifts, then the thumb force is ramped down until the plate slides out."""
    mat = MATERIALS[material]
    hx, hy, hz = 0.02, 0.007, 0.03                   # half sizes of the plate; 
    mass, mu = mat["density"] * 8 * hx * hy * hz, mat["mu"]
    PZ = 0.10
    n_slip = mass * G / (2 * mu)                      # thumb force below which friction on the two faces cannot carry the weight
    n_hold = margin * n_slip

    quat, R, grip, tips, thumb, (wide, _) = _pinch_shape(flex, 2 * hy)
    GAP, UP = 0.006, 0.06
    if wide < 2 * hy + GAP + 0.004:
        raise RuntimeError("the open thumb does not clear the plate")
    hand_pos = np.array([0, -hy - GAP, PZ + hz - below]) - R @ grip      # the finger pads start GAP in front of the plate, `below` its top edge

    dt = 0.001
    stand = (0.022, 0.022, (PZ - hz) / 2)
    world = BENCH + box_xml("stand", stand, (0, 0, stand[2]), 0.6) + (
        f'<body name="plate" pos="0 0 {PZ}"><freejoint name="plate_free"/>'
        f'<geom name="plate" type="box" size="{hx} {hy} {hz}" mass="{mass}" friction="{mu} 0.002 0.0001" priority="1" condim="4" contype="1" conaffinity="3"/></body>')
    top = f'<equality><weld name="fixture" body1="world" body2="plate" relpose="0 0 {PZ} 1 0 0 0" solref="0.002 1"/></equality>'
    rig = Rig(world, top, hand_pos=tuple(hand_pos + [0, 0, UP]), hand_quat=tuple(quat), kp_scale=kp_scale, timestep=dt)
    d, m = rig.d, rig.m
    plate = m.body("plate").id
    plate_vz = int(m.jnt_dofadr[m.joint("plate_free").id]) + 2
    fixture = m.equality("fixture").id

    def pose(s):                                      # thumb closure: 0 open, 1 closed
        rig.curl({2: flex, 3: flex, 4: 0.08, 5: 0.08}, thumb=thumb(s))

    pose(0.0)
    rig.settle()
    p = rig.wrist().copy()
    rec = Recorder(rig, objects=["plate"])
    rec.event(0.0, "descend")
    phase, t0, s, target, lift, touch = "descend", 0.0, 0.0, 0.0, 0.0, None
    hold, hold_use, cone, slip, onset, moving, zrel0 = [], [], [], None, None, None, None
    HOLD_T, RELAX_T = 0.8, 7.0
    for step in range(int(22.0 / dt)):
        t = step * dt
        cs = [c for c in rig.hand_contacts() if c["other"] == "plate"]
        n_thumb = sum(c["fn"] for c in cs if "finger1" in c["link"])
        n_fingers = sum(c["fn"] for c in cs if "finger2" in c["link"] or "finger3" in c["link"])
        if phase == "descend":
            p[2] = (hand_pos[2] + UP) - UP * smooth(t / 1.0)
            if t >= 1.0:
                if abs(0.5 * (rig.tip_pos(2)[2] + rig.tip_pos(3)[2]) - (hand_pos + R @ tips)[2]) > 0.003:
                    raise RuntimeError("the hand did not reach the grasp pose: something is in its way")
                phase, t0 = "approach", t
                rec.event(t, "fingers to the plate")
        elif phase == "approach":
            p[1] += 0.006 * dt
            if n_fingers > 0.15 or t - t0 > 4:
                phase, t0 = "close", t
                rec.event(t, "thumb closes")
        elif phase == "close":
            if touch is None and (n_thumb >= 0.05 or t - t0 > 4):
                touch = t
            if touch is not None:
                target = n_hold * smooth((t - touch - 0.3) / 1.0)
                if t - touch > 1.9:
                    phase, t0 = "release", t
                    rec.event(t, "fixture releases")
        elif phase == "release":
            if t - t0 > 0.4:
                phase, t0 = "lift", t
                rec.event(t, "lift")
        elif phase == "lift":
            lift = 0.05 * smooth((t - t0) / 1.5)
            if t - t0 > 1.5 + HOLD_T:
                phase, t0 = "relax", t
                zrel0 = d.xpos[plate][2] - rig.wrist()[2]
                rec.event(t, "thumb force ramps down")
        elif phase == "relax":
            target = n_hold * max(0.0, 1 - (t - t0) / RELAX_T)
        if phase == "close" and touch is None:
            s = min(1.0, s + 0.5 * dt)                                   # bring the thumb up to the plate
        elif phase != "descend" and phase != "approach":
            s = float(np.clip(s + np.clip(0.12 * (target - n_thumb), -0.4, 0.4) * dt, 0.0, 1.0))
        d.eq_active[fixture] = 1 if phase in ("descend", "approach", "close") else 0
        pose(s)
        rig.wrist()[:] = p + [0, 0, lift]
        rig.step()
        if phase == "lift" and 1.5 + 0.1 < t - t0:
            hold.append(-sum((c["force"] for c in cs), np.zeros(3)))
            hold_use.append(sum(c["ft"] for c in cs) / (mu * sum(c["fn"] for c in cs)) if cs else float("nan"))
        cone.append(max([0.0] + [c["ft"] / (c["mu"] * c["fn"]) for c in cs if c["fn"] > 0.05]))
        slide = None if zrel0 is None else (d.xpos[plate][2] - rig.wrist()[2] - zrel0) * 1000
        if phase == "relax" and onset is None:
            # The solver's friction is slightly soft: the object creeps at a few mm/s before it lets go.
            # "Starts to slide" is taken at 10 mm/s, held for longer than a stick-slip twitch.
            if d.qvel[plate_vz] < -0.010:
                if moving is None:
                    fn_all = sum(c["fn"] for c in cs)
                    moving = (t, n_thumb, sum(c["ft"] for c in cs) / (mu * fn_all) if fn_all > 0.02 else float("nan"))
                elif t - moving[0] > 0.03:
                    onset = moving
                    rec.event(onset[0], "starts to slide")
            else:
                moving = None
        if phase == "relax" and slip is None and slide < -15.0:
            slip = t
            rec.event(t, "slides out")
        if rec.due(step):
            fn, ft = sum(c["fn"] for c in cs), sum(c["ft"] for c in cs)
            on_plate = -sum((c["force"] for c in cs), np.zeros(3))
            free = phase in ("release", "lift", "relax")
            rec.frame(t, cs, thumb=n_thumb, fingers=n_fingers, target=target if phase in ("close", "release", "lift", "relax") else None,
                      limit=n_slip, ft=ft, use=ft / (mu * fn) if fn > 0.05 else None, weight=mass * G,
                      lift_force=on_plate[2] if free else None, slide=slide)
        if slip is not None and t > slip + 1.2:
            break
    hold = np.mean(hold, axis=0)
    checks = [
        check("Contact forces carry the weight while holding still", mass * G, hold[2], "N", 0.03, note="vertical sum of all finger contact forces on the object"),
        check("No net sideways force while holding still", 0.0, float(np.hypot(hold[0], hold[1])), "N", 0.03 * mass * G, kind="abs"),
        check("Thumb force at which the object starts to slide", n_slip, onset[1] if onset else float("nan"), "N", 0.10,
              note="expected weight / (2 mu): below it, friction on the two faces cannot carry the weight. "
                   "The solver's friction is slightly soft, so the object creeps before it lets go; sliding is counted from 10 mm/s"),
        check("Friction is used up when it starts to slide", 1.0, onset[2] if onset else float("nan"), "", 0.05, kind="abs",
              note="sum of friction forces over mu x sum of normal forces at that moment; while holding still it is well below 1"),
        check("No contact leaves its friction cone", 1.0, float(np.max(cone)), "", 0.02, kind="max", note="largest tangential / (mu x normal) of any contact over the whole run; 1 is the edge of the cone"),
    ]
    out = rec.pack()
    out.update({
        "statics": [static_box("stand", stand, (0, 0, stand[2]), None, "#59626c")],
        "bodies": [{"name": "plate", "shape": "box", "half": [hx, hy, hz], "material": material, "mass": round(mass, 4)}],
        "checks": checks, "materials": [material], "engine": {"timestep": dt, "integrator": "implicitfast"},
        "plots": [{"title": "Grip force", "unit": "N", "series": [["thumb", "thumb, normal"], ["limit", "weight / 2 mu"]]},
                  {"title": "Vertical force on the object", "unit": "N", "series": [["lift_force", "from the fingers"], ["weight", "weight m g"]]},
                  {"title": "Friction used", "unit": "", "series": [["use", "tangential / (mu x normal)"]]},
                  {"title": "Slide in the hand", "unit": "mm", "series": [["slide", "object relative to hand"]]}],
        "facts": {"mass_g": round(mass * 1000, 1), "weight_N": round(mass * G, 3), "hold_grip_N": round(n_hold, 2),
                  "hold_use": round(float(np.mean(hold_use)), 2), "slide_thumb_N": round(onset[1], 3) if onset else None, "slip_grip_N": round(n_slip, 3),
                  "slides_at_s": round(onset[0], 2) if onset else None},
        "focus": [0, 0, PZ + 0.03], "view": {"distance": 0.36, "azimuth": 20, "elevation": 18},
    })
    return out, rig

# --------------------------------------------------------------------------------------------- soft block
def _flex_xml(name, mat, size, count, pos, tc, cells=None, pin=None):
    """A soft block as a grid of vertices. Without `cells` every vertex moves on its own and the elements are linear
    tetrahedra. With `cells` the vertices follow a coarser grid of quadratic (27-node) cells, which bend correctly
    where linear tetrahedra are too stiff. `pin` holds a range of grid points (of nodes, with `cells`) fixed."""
    sp = [size[i] / (count[i] - 1) for i in range(3)]
    mass = mat["density"] * size[0] * size[1] * size[2]
    dof = "" if cells is None else f' dof="quadratic" cellcount="{cells[0]} {cells[1]} {cells[2]}"'
    hold = "" if pin is None else f'<pin gridrange="{" ".join(str(int(x)) for x in pin)}"/>'
    return (f'<flexcomp name="{name}" type="grid" count="{count[0]} {count[1]} {count[2]}" spacing="{sp[0]} {sp[1]} {sp[2]}" dim="3" '
            f'radius="0.0015" pos="{pos[0]} {pos[1]} {pos[2]}" mass="{mass}"{dof}>{hold}'
            f'<elasticity young="{mat["young"]}" poisson="{mat["poisson"]}" damping="0.02"/>'
            f'<contact selfcollide="none" friction="{mat["mu"]}" solref="{tc} 1" priority="1" contype="1" conaffinity="3" condim="3"/></flexcomp>'), mass


def _flex_bench_force(rig, flex_id):
    """Normal force between a flex body and the table."""
    m, d, total, f6 = rig.m, rig.d, 0.0, np.zeros(6)
    table = m.geom("table").id
    for i in range(d.ncon):
        c = d.contact[i]
        if table in (int(c.geom[0]), int(c.geom[1])) and flex_id in (int(c.flex[0]), int(c.flex[1])):
            mj.mj_contactForce(m, d, i, f6)
            total += f6[0]
    return total


def platen_stiffness(material, size, count, dt, strain=0.04, cells=None):
    """Compression of the block between the table and a flat rigid platen: stiffness between half and full strain."""
    mat = MATERIALS[material]
    tc, h = 2 * dt, size[2]
    block, mass = _flex_xml("block", mat, size, count, (0, 0, h / 2 + 0.002), tc, cells=cells)
    world = (BENCH.replace("/>", f' solref="{tc} 1"/>') + block +
             f'<body name="platen" mocap="true" pos="0 0 {h + 0.012}"><geom name="platen" type="box" size="{size[0]} {size[1]} 0.004" '
             f'friction="{mat["mu"]}" solref="{tc} 1" contype="1" conaffinity="3"/></body>')
    xml = f'<mujoco><option timestep="{dt}" integrator="discrete"/><worldbody>{world}</worldbody></mujoco>'
    m = mj.MjModel.from_xml_string(xml.replace(BENCH, BENCH))
    d = mj.MjData(m)
    pid, gid, f6 = m.body("platen").mocapid[0], m.geom("platen").id, np.zeros(6)

    def force():
        total = 0.0
        for i in range(d.ncon):
            c = d.contact[i]
            if gid in (int(c.geom[0]), int(c.geom[1])):
                mj.mj_contactForce(m, d, i, f6)
                total += f6[0]
        return total

    for _ in range(int(0.4 / dt)):
        mj.mj_step(m, d)
    top = d.flexvert_xpos[:, 2].max() + 0.0015        # vertex centres carry a 1.5 mm collision radius
    h0 = top - 0.0                                    # settled height above the table
    z, marks, out = top + 0.004 + 0.0005, [0.5 * strain * h0, strain * h0], []
    speed = strain * h0 / 0.8
    d.mocap_pos[pid][2] = z
    while len(out) < 2:
        z -= speed * dt
        d.mocap_pos[pid][2] = z
        mj.mj_step(m, d)
        if top - (z - 0.004) >= marks[len(out)]:
            hold = []
            for _ in range(int(0.15 / dt)):           # let it come to rest before reading the force
                mj.mj_step(m, d)
                hold.append(force())
            out.append((top - (z - 0.004), float(np.mean(hold[len(hold) // 2:]))))
    (z1, f1), (z2, f2) = out
    return (f2 - f1) / (z2 - z1), mat["young"] * size[0] * size[1] / h0


def press_soft(material, force, size=(0.04, 0.04, 0.02), count=(9, 9, 5), dt=1e-4, calibrate=True):
    """Index fingertip pressed onto a soft block with a force ramp, held, and taken off again."""
    mat = MATERIALS[material]
    tc, X0 = 2 * dt, 0.205
    block, mass = _flex_xml("block", mat, size, count, (X0, 0, size[2] / 2 + 0.002), tc)
    world = BENCH.replace("/>", f' solref="{tc} 1"/>') + block
    rig = Rig(world, hand_pos=(0.03, 0.02, 0.19), hand_quat=quat_mul(quat_axis([0, 1, 0], np.radians(35)), PALM_DOWN), kp_scale=3,
              timestep=dt, integrator="discrete")
    d, m = rig.d, rig.m
    rig.curl({3: 0.85, 4: 0.85, 5: 0.85}, thumb=[0, 0, 0, 0, 0], only={3: (1, 3, 4), 4: (1, 3, 4), 5: (1, 3, 4)})
    rig.settle()
    rig.shift(np.array([X0, 0.0, size[2] + 0.014]) - rig.tip_pos(2))
    p = rig.wrist().copy()
    fid = mj.mj_name2id(m, mj.mjtObj.mjOBJ_FLEX, "block")
    # The wrist pushes through the finger servo, which is softer than a stiff block. The force loop sees the two in
    # series; contact stiffness of the block is roughly E x 2 cm. Aim for a 50 ms loop.
    k_block = mat["young"] * 0.02
    gain = 1.0 / (k_block * FINGER_STIFFNESS / (k_block + FINGER_STIFFNESS) * 0.05)
    cell = (size[0] / (count[0] - 1)) * (size[1] / (count[1] - 1))
    RAMP, HOLD, OFF = 1.5, 1.0, 0.8
    rec = Recorder(rig, flexes=["block"])
    rec.event(0.6, "approach")
    touched, rest, weight, peak, peak_dent, curve, lifted, sink = None, None, [], 0.0, 0.0, [], None, 0.0
    step = 0
    while True:
        t = step * dt
        cs = rig.hand_contacts()
        fn = sum(c["fn"] for c in cs)
        sink = max([sink] + [-c["dist"] for c in cs if c["fn"] > 0.01])
        if rest is None and t >= 0.5:
            rest = d.flexvert_xpos.copy()
            rec.rest_frame = len(rec.t)
        if 0.3 < t < 0.5 and step % 50 == 0:
            weight.append(_flex_bench_force(rig, fid))
        if t > 0.6 and touched is None:
            p[2] -= 0.02 * dt
            if fn > 0.02:
                touched = t
                rec.event(t, "touch")
                for dt_, label in ((RAMP, "hold"), (RAMP + HOLD, "release")):
                    rec.event(t + dt_, label)
        elif touched is not None:
            tt = t - touched
            if tt < RAMP + HOLD + OFF:
                target = force * (smooth(tt / RAMP) if tt < RAMP + HOLD else 1 - smooth((tt - RAMP - HOLD) / OFF))
                p[2] += float(np.clip((fn - target) * gain, -0.03, 0.03)) * dt
            else:
                p[2] += 0.02 * dt
                if lifted is None:
                    lifted = t
                    rec.event(t, "lift")
        rig.wrist()[:] = p
        rig.step()
        if rec.due(step):
            disp = np.zeros(1) if rest is None else np.linalg.norm(d.flexvert_xpos - rest, axis=1)
            down = np.zeros(1) if rest is None else rest[:, 2] - d.flexvert_xpos[:, 2]
            top = np.ones(1, bool) if rest is None else rest[:, 2] > rest[:, 2].max() - 1e-4
            indent = max(0.0, float(down[top].max())) * 1000         # deepest point of the top surface
            peak, peak_dent = max(peak, float(disp.max())), max(peak_dent, indent / 1000)
            area = float(np.sum(down[top] > 0.25 * max(down.max(), 1e-5))) * cell if (rest is not None and fn > 0.1) else 0.0
            if touched is not None and t - touched < RAMP and fn > 0.1:
                curve.append((indent, fn))
            rec.frame(t, cs, force=fn, indent=indent, disp=disp.max() * 1000, area=area * 1e6 if area else None,
                      pressure=fn / area / 1000 if area else None)
        step += 1
        if lifted is not None and t > lifted + 0.7:
            break
    left = d.flexvert_xpos - rest
    residual = float(np.linalg.norm(left - left.mean(axis=0), axis=1).max())      # change of shape, without any shift of the whole block
    top = rest[:, 2] > rest[:, 2].max() - 1e-4
    dent_left = float(np.abs(left[top, 2]).max())
    curve = np.array(curve)
    upper = curve[curve[:, 1] > 0.5 * force]
    k_tip = float(np.polyfit(upper[:, 0], upper[:, 1], 1)[0]) if len(upper) > 3 else float("nan")
    held = np.array([f for t_, f in zip(rec.t, rec.ch["force"]) if touched + RAMP <= t_ < touched + RAMP + HOLD])
    checks = [
        check("Table carries the weight of the block at rest", mass * G, float(np.mean(weight)), "N", 0.03),
        check("Fingertip force held at the commanded value", force, float(held.mean()), "N", 0.05,
              note="mean over the hold. Single samples scatter around it as contact points come and go: see the ripple in the list above"),
        check("The dent springs back after release", 0.0, dent_left / peak_dent, "", 0.10, kind="abs",
              note="what is left of the dent in the top surface 0.7 s after the fingertip has gone, as a share of its deepest value. "
                   "The base keeps a little sideways strain, held by friction on the table: see the residual in the list above"),
        check("Fingertip does not sink into the surface", 0.0, sink * 1000, "mm", 0.5, kind="abs", note="deepest overlap of any load-bearing contact; the soft contact model always leaves a little"),
    ]
    if calibrate:
        k, k_ref = platen_stiffness(material, size, count, dt)
        checks.insert(1, check("Compression stiffness between flat plates", k_ref / 1000, k / 1000, "N/mm", 0.15,
                               note="separate run of the same block under a rigid platen, against E x area / height"))
    out = rec.pack()
    out["flex"]["block"].update({"material": material, "rest_frame": rec.rest_frame, "mass": round(mass, 4)})
    out.update({
        "statics": [], "bodies": [], "checks": checks, "materials": [material], "engine": {"timestep": dt, "integrator": "semi-implicit Euler"},
        "plots": [{"title": "Fingertip force", "unit": "N", "series": [["force", "normal"]]},
                  {"title": "Indentation", "unit": "mm", "series": [["indent", "deepest point of the top surface"], ["disp", "largest vertex displacement"]]},
                  {"title": "Mean pressure over the footprint", "unit": "kPa", "series": [["pressure", "force / footprint"]]}],
        "facts": {"mass_g": round(mass * 1000, 1), "residual_mm": round(residual * 1000, 3), "dent_left_mm": round(dent_left * 1000, 3), "peak_indent_mm": round(max(rec.ch["indent"]), 2), "peak_disp_mm": round(peak * 1000, 2),
                  "hold_ripple_pct": round(float(np.abs(held - held.mean()).max() / force * 100), 1),
                  "tip_stiffness_N_per_mm": round(k_tip, 3), "vertices": int(m.flex_vertnum[fid]), "elements": int(m.flex_elemnum[fid]),
                  "footprint_cell_mm2": round(cell * 1e6, 1)},
        "focus": [X0, 0, 0.02], "view": {"distance": 0.3},
    })
    return out, rig


# --------------------------------------------------------------------------------------------- foam slice
def _beam(mat, width, thick):
    """Bending stiffness E I and shear stiffness (5/6) G A of a rectangular strip."""
    return mat["young"] * width * thick ** 3 / 12, 5 / 6 * mat["young"] / (2 * (1 + mat["poisson"])) * width * thick


def beam_stiffness(material, size, count, cells, dt, inset=0.012, push=0.002):
    """The slice held level in its clamp, without gravity, pushed down near its free end by a rigid frictionless edge:
    force over deflection, between half and full push, and the value beam theory gives for it."""
    mat = dict(MATERIALS[material], mu=0.001)
    tc, (LEN, W, TH) = 2 * dt, size
    L = LEN - LEN / (2 * cells[0])
    Z, r = 0.1, 0.003
    block, _ = _flex_xml("slice", mat, size, count, (LEN / 2, 0, Z), tc, cells=cells,
                         pin=(2 * cells[0] - 1, 0, 0, 2 * cells[0], 2 * cells[1], 2 * cells[2]))
    z = Z + TH / 2 + 0.0015 + r + 0.0005
    xml = (f'<mujoco><option timestep="{dt}" integrator="discrete" gravity="0 0 0"/><worldbody>{block}'
           f'<body name="edge" mocap="true" pos="{inset} 0 {z}"><geom name="edge" type="capsule" size="{r}" fromto="0 {-W / 2 - 0.004} 0 0 {W / 2 + 0.004} 0" '
           f'solref="{tc} 1" contype="1" conaffinity="3"/></body></worldbody></mujoco>')
    m = mj.MjModel.from_xml_string(xml)
    d = mj.MjData(m)
    mj.mj_forward(m, d)
    eid, gid, f6 = m.body("edge").mocapid[0], m.geom("edge").id, np.zeros(6)
    rest = d.flexvert_xpos.copy()
    under = rest[:, 2] < rest[:, 2].min() + 1e-5
    xs = np.unique(np.round(rest[under, 0], 6))
    col = under & (np.abs(rest[:, 0] - xs[np.argmin(np.abs(xs - inset))]) < 1e-5)

    def force():
        total = 0.0
        for i in range(d.ncon):
            if gid in (int(d.contact[i].geom[0]), int(d.contact[i].geom[1])):
                mj.mj_contactForce(m, d, i, f6)
                total += f6[0]
        return total

    marks, out, speed = [0.5 * push, push], [], push / 0.8
    while len(out) < 2:
        z -= speed * dt
        d.mocap_pos[eid][2] = z
        mj.mj_step(m, d)
        if float((rest[col, 2] - d.flexvert_xpos[col, 2]).mean()) >= marks[len(out)]:
            hold = []
            for _ in range(int(0.25 / dt)):           # let it come to rest before reading the force
                mj.mj_step(m, d)
                hold.append(force())
            out.append((float((rest[col, 2] - d.flexvert_xpos[col, 2]).mean()), float(np.mean(hold[len(hold) // 2:]))))
    (z1, f1), (z2, f2) = out
    EI, GA = _beam(mat, W, TH)
    a = L - inset
    return (f2 - f1) / (z2 - z1), 1 / (a ** 3 / (3 * EI) + a / GA)


def bend_foam(material="foam", size=(0.075, 0.04, 0.014), count=(17, 9, 4), cells=(8, 2, 1), push=0.010, dt=1e-4, calibrate=True):
    """A slice held in a clamp at one end. Its support is lowered away and it sags under its own weight; then the
    index fingertip pushes the free end down by a set distance, holds, and lets go."""
    mat = MATERIALS[material]
    tc, (LEN, W, TH) = 2 * dt, size
    Z, XF, R = 0.10, 0.185, 0.0015                    # mid-plane height, x of the free end, collision radius of a vertex
    grip = LEN / (2 * cells[0])                       # the last half cell sits in the clamp
    L = LEN - grip                                    # free length
    xc = XF + L                                       # where the clamp lets go of the slice
    block, mass = _flex_xml("slice", mat, size, count, (XF + LEN / 2, 0, Z), tc, cells=cells,
                            pin=(2 * cells[0] - 1, 0, 0, 2 * cells[0], 2 * cells[1], 2 * cells[2]))
    sup = (0.010, W / 2 + 0.004, 0.003)
    sup_z = Z - TH / 2 - R - sup[2]
    world = (BENCH.replace("/>", f' solref="{tc} 1"/>') + block +
             f'<body name="support" mocap="true" pos="{XF + 0.014} 0 {sup_z}"><geom name="support" type="box" size="{sup[0]} {sup[1]} {sup[2]}" '
             f'friction="0.3" solref="{tc} 1" contype="1" conaffinity="3"/></body>')
    rig = Rig(world, hand_pos=(0.03, 0.02, 0.26), hand_quat=quat_mul(quat_axis([0, 1, 0], np.radians(35)), PALM_DOWN), kp_scale=3,
              timestep=dt, integrator="discrete")
    d, m = rig.d, rig.m
    rig.curl({3: 0.85, 4: 0.85, 5: 0.85}, thumb=[0, 0, 0, 0, 0], only={3: (1, 3, 4), 4: (1, 3, 4), 5: (1, 3, 4)})
    rig.settle()
    rig.shift(np.array([XF + 0.016, 0.0, Z + TH / 2 + 0.022]) - rig.tip_pos(2))
    p = rig.wrist().copy()
    fid = mj.mj_name2id(m, mj.mjtObj.mjOBJ_FLEX, "slice")
    sid = m.body("support").mocapid[0]
    rest = d.flexvert_xpos.copy()
    under = rest[:, 2] < rest[:, 2].min() + 1e-5      # the underside, which the fingertip does not dent
    end = under & (rest[:, 0] < XF + 1e-5)
    xs = np.unique(np.round(rest[under, 0], 6))
    EI, GA = _beam(mat, W, TH)
    q = mass * G / LEN                                # weight per length
    sag_ref = q * L ** 4 / (8 * EI) + q * L ** 2 / (2 * GA)
    LOWER, T_DOWN, HOLD, T_UP = 1.0, 2.0, 1.0, 1.2
    T_FINGER = 0.3 + LOWER + 0.9
    rec = Recorder(rig, flexes=["slice"], objects=["support"])
    rec.event(0.3, "support lowered")
    rec.event(0.3 + LOWER, "hangs free")
    rec.event(T_FINGER, "approach")
    touched, z_touch, col, sag, hang, a, k_level, lifted, sink, peak, curve = None, None, None, None, None, None, None, None, 0.0, 0.0, []
    step = 0
    while True:
        t = step * dt
        d.mocap_pos[sid][2] = sup_z - 0.034 * smooth((t - 0.3) / LOWER)
        cs = rig.hand_contacts()
        fz = sum(c["force"][2] for c in cs)
        sink = max([sink] + [-c["dist"] for c in cs if c["fn"] > 0.004])
        if t >= T_FINGER and touched is None:
            if sag is None:
                hang = d.flexvert_xpos.copy()
                sag = float((rest[end, 2] - hang[end, 2]).mean())
            p[2] -= 0.02 * dt
            if fz > 0.004:
                touched, z_touch = t, p[2]
                x_load = float(np.mean([c["pos"][0] for c in cs]))
                col = under & (np.abs(rest[:, 0] - xs[np.argmin(np.abs(xs - x_load))]) < 1e-5)
                z0 = float(d.flexvert_xpos[col, 2].mean())
                a = xc - x_load
                k_level = 1 / (a ** 3 / (3 * EI) + a / GA)
                for dt_, label in ((0.0, "touch, push"), (T_DOWN, "hold"), (T_DOWN + HOLD, "release")):
                    rec.event(t + dt_, label)
        elif touched is not None:
            tt = t - touched
            if tt < T_DOWN + HOLD + T_UP:
                p[2] = z_touch - push * (smooth(tt / T_DOWN) if tt < T_DOWN + HOLD else 1 - smooth((tt - T_DOWN - HOLD) / T_UP))
            else:
                p[2] += 0.02 * dt
                if lifted is None:
                    lifted = t
                    rec.event(t, "lift")
        rig.wrist()[:] = p
        rig.step()
        if rec.due(step):
            now = d.flexvert_xpos
            peak = max(peak, float(np.linalg.norm(now - rest, axis=1).max()))
            droop = float((rest[end, 2] - now[end, 2]).mean()) * 1000
            defl = None if col is None else (z0 - float(now[col, 2].mean())) * 1000
            if touched is not None and t - touched < T_DOWN and fz > 0.004:
                curve.append((defl, fz))
            rec.frame(t, cs, force=fz * 1000, level=None if defl is None or lifted is not None else max(0.0, k_level * defl),
                      droop=droop, sag_ref=sag_ref * 1000 if t > 0.3 + LOWER else None, defl=defl)
        step += 1
        if lifted is not None and t > lifted + 0.8:
            break
    left = float(np.abs(d.flexvert_xpos[end, 2] - hang[end, 2]).mean())
    curve = np.array(curve)
    low = curve[(curve[:, 0] > 0.1 * push * 1000) & (curve[:, 0] < 0.6 * push * 1000)]       # the nearly linear part
    k_tip = float(np.polyfit(low[:, 0], low[:, 1], 1)[0]) * 1000
    hold = [(f, v) for t_, f, v in zip(rec.t, rec.ch["force"], rec.ch["defl"]) if touched + T_DOWN + 0.2 <= t_ < touched + T_DOWN + HOLD]
    held, defl_hold = float(np.mean([f for f, _ in hold])), float(np.mean([v for _, v in hold])) / 1000
    checks = [
        check("Free end sags under the slice's own weight as a clamped beam does", sag_ref * 1000, sag * 1000, "mm", 0.05,
              note="expected q L^4 / 8 E I plus the shear term, for the weight per length q and the free length L. "
                   f"Beam theory is for small deflections; this sag is {sag / L:.0%} of the free length"),
        check("The slice springs back after release", 0.0, left / defl_hold, "", 0.05, kind="abs",
              note="how far the free end is from where it hung before the touch, 0.8 s after the fingertip has gone, as a share of the push"),
        check("Fingertip does not sink into the surface", 0.0, sink * 1000, "mm", 0.5, kind="abs", note="deepest overlap of any load-bearing contact; the soft contact model always leaves a little"),
    ]
    if calibrate:
        k, k_ref = beam_stiffness(material, size, count, cells, dt)
        checks.insert(1, check("Bending stiffness of the slice, level and pushed near its free end", k_ref, k, "N/m", 0.10,
                               note="separate run of the same slice without gravity, pushed 2 mm by a rigid frictionless edge, against 3 E I / a^3 with the shear term. "
                                    "The fingertip feels more than this: see the stiffness in the list above"))
    out = rec.pack()
    out["flex"]["slice"].update({"material": material, "rest_frame": 0, "mass": round(mass, 4)})
    jaw = (grip / 2 + 0.004, W / 2 + 0.006, 0.005)
    xj, zj = xc + grip / 2 + 0.004, Z - TH / 2 - R - 2 * 0.005
    out.update({
        "statics": [static_box("clamp_top", jaw, (xj, 0, Z + TH / 2 + R + jaw[2]), None, "#59626c"),
                    static_box("clamp_bottom", jaw, (xj, 0, Z - TH / 2 - R - jaw[2]), None, "#59626c"),
                    static_box("clamp_post", (jaw[0], 0.012, zj / 2), (xj, 0, zj / 2), None, "#3e454d")],
        "bodies": [{"name": "support", "shape": "box", "half": list(sup), "material": None, "color": "#59626c", "mass": None}],
        "checks": checks, "materials": [material], "engine": {"timestep": dt, "integrator": "semi-implicit Euler"},
        "plots": [{"title": "Sag of the free end", "unit": "mm", "series": [["droop", "simulated"], ["sag_ref", "beam theory, own weight"]]},
                  {"title": "Fingertip force", "unit": "mN", "series": [["force", "simulated, vertical"], ["level", "level beam, no friction"]]},
                  {"title": "Deflection under the fingertip", "unit": "mm", "series": [["defl", "from where it hung"]]}],
        "facts": {"mass_g": round(mass * 1000, 1), "free_length_mm": round(L * 1000, 1), "sag_mm": round(sag * 1000, 2), "push_mm": round(defl_hold * 1000, 2),
                  "hold_force_mN": round(held, 1), "load_arm_mm": round(a * 1000, 1), "finger_stiffness_N_per_m": round(k_tip, 2),
                  "level_stiffness_N_per_m": round(k_level, 2), "peak_disp_mm": round(peak * 1000, 2),
                  "vertices": int(m.flex_vertnum[fid]), "cells": f"{cells[0]} x {cells[1]} x {cells[2]}, quadratic", "nodes": int(m.flex_nodenum[fid])},
        "focus": [XF + LEN / 2, 0, Z - 0.01], "view": {"distance": 0.34, "azimuth": 62, "elevation": 14},
    })
    return out, rig


def pinch_foam(material="foam", size=(0.04, 0.014, 0.075), count=(9, 4, 17), cells=(3, 1, 8), force=0.5, sweep=0.008, flex=0.40, kp_scale=4,
               below=0.012, dt=1e-4, calibrate=True):
    """A slice standing in a clamp. Thumb against index and middle finger pinch it near its top under force control;
    the hand carries the pinch to one side and to the other, which bends the slice; then it lets go."""
    mat = MATERIALS[material]
    tc, (W, TH, H) = 2 * dt, size
    ZB, R = 0.10, 0.0015                              # height of the lower edge; collision radius of a vertex
    grip = H / (2 * cells[2])                         # the lowest half cell sits in the clamp
    half = TH / 2 + R
    block, mass = _flex_xml("slice", mat, size, count, (0, 0, ZB + H / 2), tc, cells=cells, pin=(0, 0, 0, 2 * cells[0], 2 * cells[1], 1))
    quat, Rm, pads, tips, thumb, (wide, _) = _pinch_shape(flex, 2 * half)
    GAP, UP = 0.006, 0.06
    if wide < 2 * half + GAP + 0.004:
        raise RuntimeError("the open thumb does not clear the slice")
    hand_pos = np.array([0, -half - GAP, ZB + H - below]) - Rm @ pads    # the finger pads start GAP in front of the slice, `below` its top edge
    rig = Rig(BENCH + block, hand_pos=tuple(hand_pos + [0, 0, UP]), hand_quat=tuple(quat),
              kp_scale=kp_scale, timestep=dt, integrator="discrete")
    d, m = rig.d, rig.m
    fid = mj.mj_name2id(m, mj.mjtObj.mjOBJ_FLEX, "slice")

    def pose(s):                                      # thumb closure: 0 open, 1 closed
        rig.curl({2: flex, 3: flex, 4: 0.9, 5: 0.9}, thumb=thumb(s))

    pose(0.0)
    rig.settle()
    p = rig.wrist().copy()
    rest = d.flexvert_xpos.copy()
    order = lambda mask: np.flatnonzero(mask)[np.lexsort((rest[mask, 2], rest[mask, 0]))]
    front, back = order(rest[:, 1] > rest[:, 1].max() - 1e-5), order(rest[:, 1] < rest[:, 1].min() + 1e-5)   # the two faces, vertex by vertex
    top = rest[:, 2] > rest[:, 2].max() - 1e-5
    thick = lambda x: np.linalg.norm(x[front] - x[back], axis=1)
    thick0 = thick(rest)
    # What the clamp carries: the elastic forces on the free nodes add up to what the held nodes pull on them with.
    held_by = []
    for b in m.flex_nodebodyid[m.flex_nodeadr[fid]:m.flex_nodeadr[fid] + m.flex_nodenum[fid]]:
        for j in range(m.body_jntadr[b], m.body_jntadr[b] + m.body_jntnum[b]):
            if abs(m.jnt_axis[j][1]) > 0.99:
                held_by.append(int(m.jnt_dofadr[j]))
    rec = Recorder(rig, flexes=["slice"])
    rec.event(0.0, "descend")
    RAMP, HOLD, LEG, OFF = 1.0, 1.0, 1.2, 0.8
    phase, t0, s, target, lean_cmd, back_off, done = "descend", 0.0, 0.0, 0.0, 0.0, 0.0, None
    sink, peak, windows = 0.0, 0.0, {}
    step = 0
    while True:
        t = step * dt
        cs = [c for c in rig.hand_contacts() if c["other"] == "slice"]
        # Forces across the slice: what each side of the pinch pushes with, along y. The slice pushes back on the hand.
        n_thumb = sum(c["force"][1] for c in cs if "finger1" in c["link"])
        n_fingers = -sum(c["force"][1] for c in cs if "finger2" in c["link"] or "finger3" in c["link"])
        sink = max([sink] + [-c["dist"] for c in cs if c["fn"] > 0.02])
        tt = t - t0

        def to(name, label):
            nonlocal phase, t0
            windows[phase] = (t0, t)
            phase, t0 = name, t
            rec.event(t, label)

        if phase == "descend":
            p[2] = (hand_pos[2] + UP) - UP * smooth(t / 1.0)
            if t >= 1.0:
                if abs(0.5 * (rig.tip_pos(2)[2] + rig.tip_pos(3)[2]) - (hand_pos + Rm @ tips)[2]) > 0.003:
                    raise RuntimeError("the hand did not reach the grasp pose: something is in its way")
                to("approach", "fingers to the slice")
        elif phase == "approach":
            p[1] += 0.006 * dt
            if n_fingers > 0.004 or tt > 3:
                to("thumb", "thumb closes")
        elif phase == "thumb":
            s = min(1.0, s + 0.5 * dt)
            if n_thumb > 0.004 or tt > 2.5:
                to("squeeze", "squeeze")
        elif phase == "squeeze":
            target = force * smooth(tt / RAMP)
            if tt > RAMP + HOLD:
                to("bend", "bend towards the thumb")
        elif phase == "bend":
            legs = [(0.0, 1.0), (1.0, -1.0), (-1.0, 0.0)]
            k = min(2, int(tt / LEG))
            lean_cmd = sweep * (legs[k][0] + (legs[k][1] - legs[k][0]) * smooth((tt - k * LEG) / LEG))
            if step == int((t0 + LEG) / dt):
                rec.event(t, "bend towards the fingers")
            if step == int((t0 + 2 * LEG) / dt):
                rec.event(t, "back to the middle")
            if tt > 3 * LEG + 0.4:
                to("ease", "let go")
        elif phase == "ease":
            target = force * (1 - smooth(tt / OFF))
            if tt > OFF:
                to("open", "open")
        elif phase == "open":
            s = max(0.0, s - 0.6 * dt)
            back_off = min(0.012, back_off + 0.012 * dt)
            if s == 0.0 and done is None:
                done = t
        if phase in ("squeeze", "bend", "ease"):
            s = float(np.clip(s + np.clip(1.0 * (target - n_thumb), -0.4, 0.4) * dt, 0.0, 1.0))
        pose(s)
        rig.wrist()[:] = p + [0, lean_cmd - back_off, 0]
        rig.step()
        if rec.due(step):
            now = d.flexvert_xpos
            peak = max(peak, float(np.linalg.norm(now - rest, axis=1).max()))
            pressed = phase in ("squeeze", "bend", "ease")
            rec.frame(t, cs, thumb=n_thumb, fingers=n_fingers, target=target if pressed else None, clamp=float(d.qfrc_passive[held_by].sum()),
                      squeeze=float((thick0 - thick(now)).max()) * 1000, lean=float((now[top, 1] - rest[top, 1]).mean()) * 1000,
                      hand=lean_cmd * 1000 if phase == "bend" else None)
        step += 1
        if done is not None and t > done + 0.8:
            break
    now = d.flexvert_xpos
    ch = rec.ch
    win = lambda a, b: [i for i, t_ in enumerate(rec.t) if a <= t_ < b]
    sq0 = windows["squeeze"][0]
    hold = win(sq0 + RAMP + 0.3, sq0 + RAMP + HOLD)
    thumb_hold, fingers_hold = float(np.mean([ch["thumb"][i] for i in hold])), float(np.mean([ch["fingers"][i] for i in hold]))
    squeeze_hold = float(np.mean([ch["squeeze"][i] for i in hold]))
    clamp_hold = float(np.mean([ch["clamp"][i] for i in hold]))
    bend = win(*windows["bend"])
    checks = [
        check("Thumb force held at the commanded value", force, thumb_hold, "N", 0.05, note="mean over the hold, before the hand moves"),
        check("Forces across the slice balance", thumb_hold, fingers_hold + clamp_hold, "N", 0.03,
              note="thumb force against finger force plus what the clamp carries, while holding still. The thumb pushes the slice a little towards the fingers, "
                   "so the clamp takes a share: see the list above. The clamp force is read from the elastic forces in the slice, not from the contacts"),
        check("The squeeze springs back after release", 0.0, float((thick0 - thick(now)).max()) * 1000 / squeeze_hold, "", 0.10, kind="abs",
              note="largest loss of thickness left 0.8 s after the hand has opened, as a share of the squeeze while holding"),
        check("The slice stands straight again after release", 0.0, abs(float((now[top, 1] - rest[top, 1]).mean())) / sweep, "", 0.05, kind="abs",
              note="where the top edge is at the end, as a share of how far the hand carried it"),
        check("Pads do not sink into the surface", 0.0, sink * 1000, "mm", 0.5, kind="abs", note="deepest overlap of any load-bearing contact; the soft contact model always leaves a little"),
    ]
    if calibrate:
        k, _ = platen_stiffness(material, (W, H, TH), (count[0], count[2], count[1]), dt, cells=(cells[0], cells[2], cells[1]))
        checks.insert(2, check("Compression stiffness between flat plates", mat["young"] * W * H / TH / 1000, k / 1000, "N/mm", 0.10,
                               note="separate run of the same slice lying under a rigid platen, against E x area / thickness of the elastic grid"))
    out = rec.pack()
    out["flex"]["slice"].update({"material": material, "rest_frame": 0, "mass": round(mass, 4)})
    jaw = (W / 2 + 0.006, 0.005, (grip + 0.008) / 2)
    zj = ZB + grip - jaw[2]
    out.update({
        "statics": [static_box("clamp_front", jaw, (0, half + jaw[1], zj), None, "#59626c"),
                    static_box("clamp_back", jaw, (0, -half - jaw[1], zj), None, "#59626c"),
                    static_box("clamp_base", (jaw[0], half + 2 * jaw[1] + 0.004, (zj - jaw[2]) / 2), (0, 0, (zj - jaw[2]) / 2), None, "#3e454d")],
        "bodies": [], "checks": checks, "materials": [material], "engine": {"timestep": dt, "integrator": "semi-implicit Euler"},
        "plots": [{"title": "Force across the slice", "unit": "N", "series": [["thumb", "thumb"], ["fingers", "index and middle"]]},
                  {"title": "Squeeze under the pads", "unit": "mm", "series": [["squeeze", "largest loss of thickness"]]},
                  {"title": "Bend of the slice", "unit": "mm", "series": [["lean", "top edge, sideways"], ["hand", "hand, sideways"]]},
                  {"title": "Carried by the clamp", "unit": "N", "series": [["clamp", "towards the thumb"]]}],
        "facts": {"mass_g": round(mass * 1000, 1), "pinch_N": round(thumb_hold, 3), "squeeze_mm": round(squeeze_hold, 2),
                  "squeeze_pct": round(100 * squeeze_hold / (TH * 1000), 1), "bend_mm": round(max(abs(ch["lean"][i]) for i in bend), 2),
                  "bend_force_N": round(max(abs(ch["fingers"][i] - ch["thumb"][i]) for i in bend), 3),
                  "clamp_N": round(clamp_hold, 3), "peak_disp_mm": round(peak * 1000, 2),
                  "vertices": int(m.flex_vertnum[fid]), "cells": f"{cells[0]} x {cells[1]} x {cells[2]}, quadratic", "nodes": int(m.flex_nodenum[fid])},
        "focus": [0, 0, ZB + H - 0.02], "view": {"distance": 0.36, "azimuth": 20, "elevation": 18},
    })
    return out, rig

# --------------------------------------------------------------------------------------------- carton flap
def carton_flap():
    """The fingertip pushes an open carton flap further open along an arc about the crease, then lets go."""
    L, W, H, t = 0.187, 0.110, 0.130, 0.003
    fw, flap_mass, loss, rest = (W - 0.005) / 2, 0.012, 0.005, np.radians(30)
    mu = MATERIALS["carton"]["mu"]
    CX = 0.26                                         # carton centre; the hand reaches in over its -x end
    geom = lambda name, half, pos, extra="": (f'<geom name="{name}" type="box" size="{half[0]} {half[1]} {half[2]}" pos="{pos[0]} {pos[1]} {pos[2]}" '
                                              f'friction="{mu} 0.005 0.0001" condim="4" contype="1" conaffinity="3" {extra}/>')
    walls = [("carton_bottom", (L / 2, W / 2, t / 2), (CX, 0, t / 2))]
    for s in (1, -1):
        walls.append((f"carton_wall_y{s}", (L / 2, t / 2, H / 2), (CX, s * (W / 2 - t / 2), H / 2)))
        walls.append((f"carton_wall_x{s}", (t / 2, W / 2 - t, H / 2), (CX + s * (L / 2 - t / 2), 0, H / 2)))
        walls.append((f"flap_minor{s}", (W / 4, W / 2 - t - 0.001, t / 2), (CX + s * (L / 2 - W / 4), 0, H + t / 2)))
    hinge = (f'damping="0.002" armature="1e-5" frictionloss="{loss}" solreffriction="0.005 1" solimpfriction="0.99 0.999 0.001 0.5 2" range="0 4.6"')
    flaps = ""
    for s, name in ((1, "flap"), (-1, "flap_other")):
        flaps += (f'<body name="{name}" pos="{CX} {s * W / 2} {H + 1.5 * t}"><joint name="{name}_hinge" type="hinge" axis="{-s} 0 0" {hinge}/>'
                  + geom(name, (L / 2, fw / 2, t / 2), (0, -s * fw / 2, 0), f'mass="{flap_mass}"') + "</body>")
    world = BENCH + "".join(geom(*w) for w in walls) + flaps
    dt = 0.001
    rig = Rig(world, hand_pos=(0.03, 0.02, 0.30), hand_quat=quat_mul(quat_axis([0, 1, 0], np.radians(35)), PALM_DOWN), kp_scale=3, timestep=dt)
    d, m = rig.d, rig.m
    adr = {n: int(m.jnt_qposadr[m.joint(n + "_hinge").id]) for n in ("flap", "flap_other")}
    for a in adr.values():
        d.qpos[a] = rest
    rig.curl({3: 0.85, 4: 0.85, 5: 0.85}, thumb=[0, 0, 0, 0, 0], only={3: (1, 3, 4), 4: (1, 3, 4), 5: (1, 3, 4)})
    rig.settle()
    hinge_y, hinge_z, R = W / 2, H + 1.5 * t, 0.034

    def arc(theta, below=0.010):                      # a point under the flap, `below` metres off its lower face
        return np.array([CX - L / 2 + 0.030, hinge_y - R * np.cos(theta) - below * np.sin(theta), hinge_z + R * np.sin(theta) - below * np.cos(theta)])

    A0, A1 = np.radians(24), np.radians(100)
    mj.mj_forward(m, d)
    rig.shift(arc(A0) + [-0.06, 0, 0] - rig.tip_pos(2))
    p0 = rig.wrist().copy()
    tip0 = rig.tip_pos(2)
    T_IN, T_PUSH0, T_PUSH1, T_OUT, T_END = 1.2, 1.5, 6.0, 6.6, 9.0
    rec = Recorder(rig, objects=["flap", "flap_other"], joints=["flap_hinge"])
    for tt, label in ((0.4, "reach in"), (T_PUSH0, "push"), (T_PUSH1, "let go"), (T_OUT, "withdraw")):
        rec.event(tt, label)
    fb, axis, origin = m.body("flap").id, np.array([-1.0, 0, 0]), np.array([CX, hinge_y, hinge_z])
    balance, at_release = [], None
    for step in range(int(T_END / dt)):
        tm = step * dt
        theta = A0 + (A1 - A0) * smooth((tm - T_PUSH0) / (T_PUSH1 - T_PUSH0))
        target = arc(theta) + [-0.06 * (1 - smooth((tm - 0.4) / (T_IN - 0.4))), 0, 0]
        if tm > T_PUSH1:                                # drop away from the flap, then pull back out
            target = arc(A1, below=0.010 + 0.02 * smooth((tm - T_PUSH1) / 0.5)) + [-0.09 * smooth((tm - T_OUT) / 1.0), 0, 0]
        rig.wrist()[:] = p0 + (target - tip0)
        rig.step()
        if not rec.due(step):
            continue
        cs = [c for c in rig.hand_contacts() if c["other"] == "flap"]
        q, w = float(d.qpos[adr["flap"]]), float(d.qvel[m.jnt_dofadr[m.joint("flap_hinge").id]])
        torque = sum(float(np.dot(np.cross(c["pos"] - origin, -c["force"]), axis)) for c in cs)
        gravity = flap_mass * G * (fw / 2) * np.cos(q)
        need = loss + gravity + 0.002 * w
        if T_PUSH0 + 0.8 < tm < T_PUSH1 - 0.5 and w > 0.02:
            balance.append((torque, need))
        if at_release is None and tm >= T_PUSH1 + 0.6:
            at_release = q
        rec.frame(tm, cs, angle=np.degrees(q), torque=torque * 1000, need=need * 1000 if cs else None,
                  fn=sum(c["fn"] for c in cs))
    balance = np.array(balance)
    final = float(d.qpos[adr["flap"]])
    checks = [
        check("Finger torque about the crease equals crease friction plus flap weight", float(balance[:, 1].mean()) * 1000, float(balance[:, 0].mean()) * 1000, "mN·m", 0.10,
              note="mean over the steady part of the push"),
        check("Flap stays where it is left", 0.0, abs(np.degrees(final - at_release)), "deg", 1.0, kind="abs", note="change of the flap angle over the last 1.8 s, finger gone"),
        check("Other flap, untouched, stays at its rest angle", 30.0, float(np.degrees(d.qpos[adr["flap_other"]])), "deg", 2.0, kind="abs",
              note="the friction constraint is slightly soft, so the flap creeps by a degree or two over the run"),
    ]
    out = rec.pack()
    out.update({
        "statics": [static_box(n, h, p, "carton") for n, h, p in walls],
        "bodies": [{"name": n, "shape": "box", "half": [L / 2, fw / 2, t / 2], "offset": [0, -s * fw / 2, 0], "material": "carton", "mass": flap_mass}
                   for s, n in ((1, "flap"), (-1, "flap_other"))],
        "checks": checks, "materials": ["carton"], "engine": {"timestep": dt, "integrator": "implicitfast"},
        "plots": [{"title": "Flap angle", "unit": "deg", "series": [["angle", "from closed"]]},
                  {"title": "Torque about the crease", "unit": "mN·m", "series": [["torque", "from the fingertip"], ["need", "crease friction + weight"]]},
                  {"title": "Fingertip force", "unit": "N", "series": [["fn", "normal"]]}],
        "facts": {"crease_friction_mNm": loss * 1000, "flap_mass_g": flap_mass * 1000, "final_angle_deg": round(np.degrees(final), 1)},
        "focus": [CX - 0.03, 0.02, H], "view": {"distance": 0.55},
    })
    return out, rig
