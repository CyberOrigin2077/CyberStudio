"""
Layer 1, pick: from an attribute and the shape of an object to a grasp, then a rollout that says whether the
object was lifted and held. Nothing here is tuned per object: the grasp is read from the geometry.
Needs numpy and mujoco.
"""

from typing import Any, Dict, List, Optional, Tuple, Union

import mujoco as mj
import numpy as np

from .scene import Scene, mat_quat, quat_mat
from .shapes import MAX_WIDTH, WIDTHS, Hand, solve
from .spec import BACK, CLEAR, DEPTH, DRIFT, LIFT, PHASES, RISE_SHARE, SHAPES, SPEED, SQUEEZE, STEP_S, SUBSTEPS, TIP_FLOOR, TURN

FRAME = (480, 360)   # of the pictures a rollout can take, width by height


def _ray(scene: Scene, p, v) -> Optional[float]:
    """Distance from p along v to the object, or None."""
    geom = np.zeros(1, np.int32)
    dist = mj.mj_ray(scene.m, scene.d, np.asarray(p, float), np.asarray(v, float), None, 0, scene.base, geom)
    return float(dist) if dist >= 0 and scene.m.geom_bodyid[int(geom[0])] == scene.ob else None


def measure(scene: Scene) -> Dict[str, Any]:
    """What the planner reads from an object at rest: its two horizontal axes, centre of mass and box."""
    scene.park_hand()
    scene.place_object()
    mj.mj_forward(scene.m, scene.d)
    pts = scene.object_points()
    xy = pts[:, :2] - pts[:, :2].mean(0)
    # The direction of the smallest footprint: turn a caliper around the object.
    best = min(np.linspace(0, np.pi, 90, endpoint=False), key=lambda t: np.ptp(xy @ np.array([np.cos(t), np.sin(t)])))
    e2 = np.array([np.cos(best), np.sin(best), 0.0])
    e1 = np.array([-e2[1], e2[0], 0.0])
    return {"points": pts, "narrow": e2, "wide": e1, "com": scene.d.xipos[scene.ob].copy(), "lo": pts.min(0), "hi": pts.max(0)}


def _caliper(scene: Scene, p, a, far: float = 0.5) -> Optional[Tuple[float, float]]:
    """The two faces of the object on the line through p along a: (s0, s1) measured from p, or None."""
    d0, d1 = _ray(scene, p - a * far, a), _ray(scene, p + a * far, -a)
    if d0 is None or d1 is None:
        return None
    return d0 - far, far - d1


def grasp_point(scene: Scene, geo: Dict[str, Any], attr: Dict[str, Any], depth: float = DEPTH) -> Union[List[Dict[str, Any]], Tuple[str, str]]:
    """Where the fingers close and from where the hand comes: the candidates, or (kind, reason) when there is none."""
    a = geo[attr["axis"]]
    other = geo["wide" if attr["axis"] == "narrow" else "narrow"]
    pts, com = geo["points"], geo["com"]
    out = []
    if attr["approach"] == "top":
        u, b = np.array([0.0, 0.0, -1.0]), other
        along = (pts - com) @ b
        if attr["region"] == "centre":
            t = 0.0
        else:                                   # the end that is farther from the centre of mass, a little inside it
            t = along.max() - 0.15 * np.ptp(along) if along.max() > -along.min() else along.min() + 0.15 * np.ptp(along)
        line = com + b * t
        # Highest point of the object on the line across it, and the middle of the part that is that high.
        span = (pts - line) @ a
        ss = np.linspace(span.min() - 0.005, span.max() + 0.005, 161)
        hs = np.array([(1.0 - (_ray(scene, [*(line + a * s)[:2], 1.0], u) or 1.0)) for s in ss])
        if hs.max() < TIP_FLOOR + 0.002:
            return "flat", f"too flat to pinch from above: {hs.max() * 1000:.0f} mm high where the fingers would close"
        top = hs.max()
        z = max(top - depth, TIP_FLOOR)
        high = ss[hs >= z]
        p = line + a * (high.min() + high.max()) / 2
        p[2] = z
        cands = [(u, p)]
    else:
        height = geo["hi"][2]
        z = com[2] if attr["region"] == "centre" else 0.8 * height
        if height < 0.016:
            return "flat", f"too flat to take from the side: {height * 1000:.0f} mm high"
        z = max(z, 0.012)
        cands = []
        for sign in (1.0, -1.0):
            u = sign * other
            start = np.array([com[0], com[1], z]) - u * 0.5
            near = _ray(scene, start, u)
            back = _ray(scene, start + u * 1.0, -u)
            if near is None or back is None:
                continue
            thick = 1.0 - near - back
            p = start + u * (near + min(depth, thick / 2))
            cands.append((u, p))
        if not cands:
            return "other", "nothing of the object at that height"
    for u, p in cands:
        cal = _caliper(scene, p, a)
        if cal is None:
            continue
        p = p + a * (cal[0] + cal[1]) / 2
        out.append({"u": u, "a": a, "p": p, "width": cal[1] - cal[0]})
    if not out:
        return "other", "no two faces to close on at that place"
    return out


def _penetration(scene: Scene, fingers_q, pos, quat) -> Tuple[float, float]:
    """Deepest overlap of the hand with the table and with the object for a hand pose, metres (0 is none)."""
    m, d = scene.m, scene.d
    scene.set_hand(pos, quat)
    d.qpos[scene.qadr[:6]] = 0
    d.qpos[scene.qadr[6:]] = fingers_q
    mj.mj_forward(m, d)
    table = obj = 0.0
    for i in range(d.ncon):
        c = d.contact[i]
        g = (c.geom1, c.geom2)
        if scene.geom_finger[g[0]] < 0 and scene.geom_finger[g[1]] < 0:
            continue
        if scene.table in g:
            table = min(table, c.dist)
        elif m.geom_bodyid[g[0]] == scene.ob or m.geom_bodyid[g[1]] == scene.ob:
            obj = min(obj, c.dist)
    return -table, -obj


def plan(scene: Scene, hand: Hand, fams: Dict[str, list], attr: Dict[str, Any], geo: Optional[Dict[str, Any]] = None,
         depth: float = DEPTH, squeeze: float = SQUEEZE) -> Dict[str, Any]:
    """A grasp for one attribute on the object of a scene: {"status": "ok", ...}, or {"status": "na", "kind", "reason"}."""
    geo = geo or measure(scene)
    scene.park_hand()
    scene.place_object()
    mj.mj_forward(scene.m, scene.d)
    got = grasp_point(scene, geo, attr, depth)
    if isinstance(got, tuple):
        return {"status": "na", "kind": got[0], "reason": got[1]}
    opposing = SHAPES[attr["shape"]]["fingers"]
    fam = fams[attr["shape"]]
    reasons = []
    for g in got:
        w = g["width"]
        if w > MAX_WIDTH - 0.008:
            reasons.append(("wide", f"{w * 1000:.0f} mm across is wider than the hand opens"))
            continue
        seed = fam[int(np.argmin(np.abs(WIDTHS - w)))]["q"]
        q_touch, off = solve(hand, opposing, max(w, 0.003), seed, iters=40)
        o, R = hand.frame(q_touch, opposing)
        clear = min(CLEAR, (MAX_WIDTH - w) / 2)
        q_open, off_open = solve(hand, opposing, w + 2 * clear, q_touch, keep=(o, R[:, 0]), iters=40)
        q_close, _ = solve(hand, opposing, max(w - 2 * squeeze, 0.003), q_touch, keep=(o, R[:, 0]), iters=40)
        if max(off, off_open) > 0.004:
            reasons.append(("other", f"the fingers do not reach {w * 1000:.0f} mm in this shape"))
            continue
        for sign in (1.0, -1.0):
            x, z = sign * g["a"], g["u"]
            Rw = np.stack([x, np.cross(z, x), z], axis=1)
            Rb = Rw @ R.T
            pos = g["p"] - Rb @ o
            quat = mat_quat(Rb)
            scene.place_object()
            t0, o0 = _penetration(scene, q_open, pos, quat)
            # Account for the physical pad below the contact landmark. For a
            # top approach, reduce insertion only within the opening allowance,
            # then recheck both clearances using actual collision geometry.
            if 0 < t0 < CLEAR and abs(g["u"][2]) > .99:
                pos[2] += t0 + .0003
                t0, o0 = _penetration(scene, q_open, pos, quat)
            t1, _ = _penetration(scene, q_open, pos - g["u"] * BACK, quat)
            if max(t0, t1) > 0.002:
                reasons.append(("table", "the hand would be in the table"))
                continue
            if o0 > 0.004:
                reasons.append(("inside", "the open hand would already be in the object"))
                continue
            return {"status": "ok", "pos": pos, "quat": quat, "R": Rb, "u": g["u"], "q_open": q_open, "q_close": q_close,
                    "width": w, "point": g["p"], "axis": x}
    kind, reason = reasons[0] if reasons else ("other", "no grasp found")
    return {"status": "na", "kind": kind, "reason": reason}


def _contacts(scene: Scene) -> Tuple[np.ndarray, bool, float]:
    """Which of thumb, four fingers and palm press on the object right now, whether it is on the table, and
    what the thumb presses with, newtons."""
    m, d = scene.m, scene.d
    on, on_table, buf, grip = np.zeros(6, bool), False, np.zeros(6), 0.0
    for i in range(d.ncon):
        c = d.contact[i]
        g = (c.geom1, c.geom2)
        if m.geom_bodyid[g[0]] != scene.ob and m.geom_bodyid[g[1]] != scene.ob:
            continue
        if scene.table in g:
            on_table = True
        for gg in g:
            if scene.geom_finger[gg] >= 0:
                mj.mj_contactForce(m, d, i, buf)
                if buf[0] > 0.02:
                    on[scene.geom_finger[gg]] = True
                if scene.geom_finger[gg] == 0:
                    grip += max(buf[0], 0.0)
    return on, on_table, grip


def rollout(scene: Scene, pl: Dict[str, Any], pad_friction: float = 0.7, dxy=(0.0, 0.0), frames: Optional[list] = None,
            camera=None, every: int = 5, poses: Optional[list] = None) -> Dict[str, Any]:
    """Reach, close, lift and hold. Returns what happened; `frames` (a list) collects pictures when given."""
    m, d = scene.m, scene.d
    scene.set_hand(pl["pos"] - pl["u"] * BACK, pl["quat"])
    m.geom_friction[scene.hand_geoms, 0] = pad_friction
    scene.place_object(dxy)
    d.qpos[scene.qadr[6:]] = pl["q_open"]
    target = np.zeros(len(scene.joints))
    target[6:] = pl["q_open"]
    d.ctrl[scene.ctrl] = target
    mj.mj_forward(m, d)
    reach = pl["R"].T @ (pl["u"] * BACK)                 # the slides of the wrist run along the axes of the base
    up = pl["R"].T @ np.array([0.0, 0.0, LIFT])
    z0 = float(d.qpos[scene.oq + 2])
    q0 = d.qpos[scene.oq + 3:scene.oq + 7].copy()
    p0, knocked, gripped = d.qpos[scene.oq:scene.oq + 3].copy(), 0.0, False
    rel, k = [], 0
    renderer = mj.Renderer(m, FRAME[1], FRAME[0]) if frames is not None else None
    try:
        for name, n in PHASES:
            for i in range(n):
                s = (i + 1) / n
                s = 3 * s * s - 2 * s * s * s
                if name == "approach":
                    target[:3] = reach * s
                elif name == "close":
                    target[6:] = pl["q_open"] + (pl["q_close"] - pl["q_open"]) * s
                elif name == "lift":
                    target[:3] = reach + up * s
                d.ctrl[scene.ctrl] = np.clip(target, scene.lo, scene.hi)
                for _ in range(SUBSTEPS):
                    mj.mj_step(m, d)
                if name == "hold":
                    rel.append(quat_mat(d.xquat[scene.base]).T @ (d.qpos[scene.oq:scene.oq + 3] - d.xpos[scene.base]))
                if i == n - 1 and name == "pause":
                    knocked = float(np.linalg.norm(d.qpos[scene.oq:scene.oq + 3] - p0))
                if i == n - 1 and name == "squeeze":
                    on = _contacts(scene)[0]
                    gripped = bool(on[0] and on[1:5].any())
                if poses is not None and k % every == 0:
                    poses.append(d.qpos.copy())
                if renderer is not None and (k % every == 0 or (name == "hold" and i == n - 1)):
                    renderer.update_scene(d, camera)
                    frames.append(renderer.render().copy())
                k += 1
    finally:
        if renderer is not None:
            renderer.close()
    touching, on_table, grip = _contacts(scene)
    rel = np.array(rel)
    rise = float(d.qpos[scene.oq + 2] - z0)
    drift = float(np.linalg.norm(rel - rel[0], axis=1).max())
    speed = float(np.linalg.norm(rel[-1] - rel[-6]) / (5 * STEP_S))
    qe = d.qpos[scene.oq + 3:scene.oq + 7]
    turn = float(np.degrees(2 * np.arccos(np.clip(abs(qe @ q0) / (np.linalg.norm(qe) * np.linalg.norm(q0)), 0, 1))))
    lifted = rise >= RISE_SHARE * LIFT and not on_table
    held = lifted and drift < DRIFT and speed < SPEED
    stage = ("held" if held else "knocked on the way in" if knocked > 0.008 else "no grip after closing" if not gripped else
             "lost while lifting" if not lifted else "moves in the hand")
    return {"stage": stage, "knocked_mm": round(knocked * 1000, 1), "lifted": bool(lifted), "held": bool(held), "clean": bool(held and turn <= TURN),
            "grip_n": round(float(grip), 2), "rise_mm": round(rise * 1000, 1), "drift_mm": round(drift * 1000, 1),
            "speed_mm_s": round(speed * 1000, 1), "turn_deg": round(turn, 1), "touching": [int(t) for t in touching]}
