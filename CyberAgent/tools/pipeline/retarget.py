"""
Step 3 of the chain: move the recorded hand motion into the scene and onto the CyberDex hand.

  1. Place the body-centred hand track in the digital twin (one yaw and one shift), then nudge it so the fingers
     the glove says are touching sit on the object.
  2. Object motion, gated by touch: still until the hand lifts it, rigid with the hand while held, still after release.
  3. Retarget: per frame, fit the floating-wrist CyberDex hand to the five fingertips and the palm direction.
     Fingers in tactile contact aim slightly inside the object surface so the position servos squeeze;
     fingers not in contact are kept clear of it.
  4. Write a reference in the format the CyberMimic tracker and the Studio skill packages read.

The method follows `CyberMimic/scripts/ego/spray_ref.py` and `make_spray_ref.py`.
"""

from __future__ import annotations

import json
import sys
import warnings
from dataclasses import dataclass, field
from pathlib import Path
from typing import List

import mujoco as mj
import numpy as np
from scipy.ndimage import gaussian_filter1d
from scipy.optimize import least_squares
from scipy.spatial import ConvexHull
from scipy.spatial.transform import Rotation as Rot, Slerp

import f501

CYBERMIMIC_SRC = Path(__file__).resolve().parents[3] / "CyberMimic" / "src"
WRIST = ["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"]
BODY_TO_UP = np.array([[1.0, 0, 0], [0, 0, -1.0], [0, 1.0, 0]])   # body frame (Y up) to a Z-up frame
TIP_WEIGHT = np.array([3.0, 3.0, 1.5, 1.0, 1.0])                  # thumb and index matter most for a pinch
PRESS_M = 0.004          # a finger in tactile contact aims this far inside the surface
CLEAR_M = 0.005          # a finger not in contact stays this far outside
PINCH_WEIGHT = 0.05      # a pinch 40 degrees off the opposing line costs as much as 12 mm of contact-plan error
HOLD_DEPTH = 0.75        # the middle of the pinch sits at least this share of the piece's half thickness inside it
PINCH_IK_WEIGHT = 20.0   # the same pinch terms inside the per-frame fit
BALANCE_WEIGHT = 50.0    # 1 mm of thumb offset from the line between the fingers costs as much as 18 degrees off axis
HOLD_WEIGHT = 20.0       # relative to the pinch terms: 1 mm short of the hold depth costs as much as 11 degrees off axis
CONTACT_WEIGHT = 400.0   # the glove's contact plan outweighs fingertip position: 5 mm of plan error costs as much as 7 cm of tip error
SLOW = 2.0               # the reference plays at half speed; a floating wrist cannot follow the human at full speed
SMOOTH_FRAMES = 3.0
DT = 0.02


def cyberdex_spec(side: str):
    if str(CYBERMIMIC_SRC) not in sys.path:
        sys.path.insert(0, str(CYBERMIMIC_SRC))
    from dex_supermimic.assets.cyberdex import get_floating_cyberdex_spec
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return get_floating_cyberdex_spec(side, hinge_range={"wrist_rx": 3.2, "wrist_ry": 3.2, "wrist_rz": 3.2})


class Hull:
    """Signed distance to the convex hull of a point set (negative inside)."""

    def __init__(self, vertices) -> None:
        self.vertices = np.asarray(vertices, float)
        hull = ConvexHull(self.vertices)
        self.normals, self.offsets = hull.equations[:, :3], hull.equations[:, 3]
        self.centre = self.vertices[hull.vertices].mean(0)
        self.lo, self.hi = self.vertices.min(0), self.vertices.max(0)

    def distance(self, p: np.ndarray) -> np.ndarray:
        return (np.atleast_2d(p) @ self.normals.T + self.offsets).max(1)

    def normal(self, p: np.ndarray, blend_m: float = 0.002) -> np.ndarray:
        """Outward normal of the surface nearest to p, blended across faces within `blend_m` so it varies smoothly."""
        d = self.normals @ p + self.offsets
        w = np.exp((d - d.max()) / blend_m)
        n = w @ self.normals
        return n / np.linalg.norm(n)

    def toward_surface(self, p: np.ndarray, depth: float) -> np.ndarray:
        """Move each point along the line to the centre until it is `depth` inside the surface."""
        p = np.atleast_2d(p).astype(float).copy()
        for i in range(len(p)):
            d = self.centre - p[i]
            lo, hi = 0.0, 1.0
            for _ in range(30):
                mid = (lo + hi) / 2
                if self.distance(p[i] + mid * d)[0] > -depth:
                    lo = mid
                else:
                    hi = mid
            p[i] += hi * d
        return p


def hand_frame(wrist: np.ndarray, knuckles: np.ndarray):
    """Rotation of the hand: x along the palm to the middle finger, y from index to little, z their cross product."""
    f = knuckles[2] - wrist; f /= np.linalg.norm(f)
    s = knuckles[4] - knuckles[1]; s -= f * (f @ s); s /= np.linalg.norm(s)
    return np.stack([f, s, np.cross(f, s)], 1)


def register(track: f501.HandTrack, other: f501.HandTrack, side: str, scene: dict):
    """Yaw and shift that carry body-frame points onto the scene, from the palm paths of the published replay."""
    reg = scene["registration"]
    frames = [f501.frame_of(t) for t in reg["t_f501_s"]]
    mine, theirs = (track, other)
    src = np.concatenate([mine.wrist[frames], theirs.wrist[frames]]) @ BODY_TO_UP.T
    dst = np.concatenate([np.array(reg[f"{side}_palm"]), np.array(reg[f"{'right' if side == 'left' else 'left'}_palm"])])
    a, b = src[:, :2] - src[:, :2].mean(0), dst[:, :2] - dst[:, :2].mean(0)
    yaw = np.arctan2((a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]).sum(), (a * b).sum())
    R = Rot.from_euler("z", yaw).as_matrix() @ BODY_TO_UP
    t = dst.mean(0) - R @ np.concatenate([mine.wrist[frames], theirs.wrist[frames]]).mean(0)
    res = np.linalg.norm(np.concatenate([mine.wrist[frames], theirs.wrist[frames]]) @ R.T + t - dst, axis=1)
    return R, t, {"yaw_deg": round(float(np.degrees(yaw)), 2), "residual_median_mm": round(float(np.median(res)) * 1000, 1),
                  "residual_max_mm": round(float(res.max()) * 1000, 1), "frames": len(frames)}


@dataclass
class Retarget:
    side: str
    frames: List[int]
    grasp_frames: List[int]      # first and last frame with a finger pad in contact
    t: np.ndarray                # (K,) seconds of the reference clock (slowed)
    q: np.ndarray                # (K, 27) joint targets
    wrist: np.ndarray            # (K, 7) palm link pose [pos, quat wxyz]
    tips: np.ndarray             # (K, 5, 3)
    contact: np.ndarray          # (K, 5) fingers the glove says are in contact
    obj_pose: np.ndarray         # (K, 7) object [pos, quat wxyz]
    hand_base: np.ndarray        # wrist_base position of the floating hand
    human_tips: np.ndarray       # (frames, 5, 3) human fingertips in the scene
    human_wrist: np.ndarray
    obj_frames: np.ndarray       # (frames, 7) object pose at the recording frames
    report: dict = field(default_factory=dict)
    joint_names: List[str] = field(default_factory=list)


def run(surface: f501.Surface, annotation: dict, scene: dict, contact_frames: np.ndarray, slow: float = SLOW) -> Retarget:
    """`contact_frames` is (frames in window, 5) from the annotation: which finger pads are in contact.
    `slow` stretches the reference clock; 1.0 keeps the speed of the recording."""
    side = annotation["grasp"]["hand"]
    f0, f1 = annotation["episode"]["frames"]
    fr = np.arange(f0, f1 + 1); n = len(fr)
    g0, g1 = (x - f0 for x in annotation["grasp"]["grasp_frames"])
    mine = f501.hand_track(surface, side); other = f501.hand_track(surface, "right" if side == "left" else "left")
    R, t, reg = register(mine, other, side, scene)
    to_scene = lambda p: p @ R.T + t
    wrist, tips, knuckles = to_scene(mine.wrist[fr]), to_scene(mine.tips[fr]), to_scene(mine.knuckles[fr])
    C = contact_frames.astype(bool)
    want = np.c_[C, np.zeros(n, bool)]                               # (n, 6): the glove's plan; the palm never touches here
    F = np.stack([hand_frame(wrist[i], knuckles[i]) for i in range(n)])

    obj = scene["object"]; hull = Hull(obj["vertices"])
    inradius = -float(hull.distance(hull.centre)[0])
    p0 = np.array(obj["start_pos"]); q0 = np.array(obj["start_quat_wxyz"])
    R0 = Rot.from_quat(q0, scalar_first=True).as_matrix()

    # the hand model, with the object as a mocap body so that contact terms use the hand's real collision shapes
    spec = cyberdex_spec(side)
    base = wrist.mean(0); spec.body("wrist_base").pos = base
    spec.add_mesh(name="object_mesh", uservert=np.asarray(obj["vertices"], float).ravel().tolist())
    spec.worldbody.add_body(name="object", mocap=True).add_geom(name="object", type=mj.mjtGeom.mjGEOM_MESH, meshname="object_mesh")
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        model = spec.compile()
    data = mj.MjData(model)
    names = [model.joint(j).name for j in range(model.njnt)]
    lim = model.jnt_range.copy()
    obj_geom = model.geom("object").id
    sid = [model.site(f"{side}_finger{k}_tip").id for k in range(1, 6)]
    palm = model.body(f"{side}_palm_link").id
    link1 = [model.body(f"{side}_finger{k}_link1").id for k in range(1, 6)]
    roots = {b: k for k, b in enumerate(link1)}
    parts = [[] for _ in range(6)]                                   # collision geoms of each finger, then the rest of the hand
    for g in range(model.ngeom):
        b = model.geom_bodyid[g]
        if g == obj_geom or model.geom_contype[g] == 0 or b == 0:
            continue
        while b > 0 and b not in roots:
            b = model.body_parentid[b]
        parts[roots.get(b, 5)].append(g)

    def gaps(q, pos, quat, points=False, reach=0.05):
        """Signed distance from the object to each finger and to the rest of the hand,
        and on request the point of the object nearest to each."""
        data.qpos[:] = q; data.mocap_pos[0] = pos; data.mocap_quat[0] = quat
        mj.mj_kinematics(model, data)
        d = np.full(6, np.inf); at = np.zeros((6, 3)); ft = np.zeros(6)
        for s, part in enumerate(parts):
            for g in part:
                x = mj.mj_geomDistance(model, data, g, obj_geom, reach, ft)
                if x < d[s]:
                    d[s] = x; at[s] = ft[3:]
        return (d, at) if points else d

    def pinch_error(at, pos, Rm, plan):
        """Zero when the thumb and the other touching fingers press on opposite faces of the object, along the line
        that joins them. Two numbers: thumb side, finger side. A piece held by these fingers alone needs this."""
        fingers = [s for s in range(1, 5) if plan[s]]
        if not plan[0] or not fingers:
            return np.zeros(4)
        loc = (at - pos) @ Rm
        u = loc[fingers].mean(0) - loc[0]
        u /= max(np.linalg.norm(u), 1e-9)
        nf = np.mean([hull.normal(loc[s]) for s in fingers], 0)
        # the middle of the pinch should sit well inside the piece: a pinch on an edge squeezes the piece out
        depth = -hull.distance((loc[fingers].mean(0) + loc[0]) / 2)[0]
        # seen along the pinch, the thumb must sit on the line between the outer fingers: off that line its push
        # tips the piece over, and rigid fingertips have no soft pad to stop it
        a, b = loc[fingers[0]], loc[fingers[-1]]
        ab = b - a; ab -= u * (u @ ab)
        at_ = loc[0] - a; at_ -= u * (u @ at_)
        s = np.clip(at_ @ ab / max(ab @ ab, 1e-12), 0.15, 0.85) if len(fingers) > 1 else 0.0
        off = np.linalg.norm(at_ - s * ab)
        return np.array([1.0 + hull.normal(loc[0]) @ u, 1.0 - nf @ u, max(HOLD_DEPTH * inradius - depth, 0.0) * HOLD_WEIGHT,
                         off * BALANCE_WEIGHT])

    def plan_error(d, plan, clear=CLEAR_M):
        """Zero when touching sites press PRESS_M into the surface and free sites are at least `clear` away."""
        return np.where(plan, d + PRESS_M, np.minimum(d - clear, 0.0))

    data.qpos[:] = 0; data.mocap_pos[0] = p0; mj.mj_kinematics(model, data)
    palm0 = data.xmat[palm].reshape(3, 3).copy()
    robot0 = hand_frame(data.xpos[model.body(f"{side}_wrist_link").id], data.xpos[link1])
    # same palm side on both hands: the fingers must curl to the same side of the hand frame
    data.qpos[:] = np.where(np.abs(lim[:, 0]) > np.abs(lim[:, 1]), lim[:, 0], lim[:, 1]) * 0.5; data.qpos[:6] = 0
    mj.mj_kinematics(model, data)
    robot_curl = np.sign(((data.site_xpos[sid[1:]] - data.xpos[link1[1:]]) @ robot0[:, 2]).mean())
    human_curl = np.sign(np.mean([(tips[i, 1:] - knuckles[i, 1:]).mean(0) @ F[i][:, 2] for i in range(g0, g1 + 1)]))
    flip = np.eye(3) if robot_curl == human_curl else np.diag([1.0, -1.0, -1.0])
    palm_target = lambda i: F[i] @ flip @ robot0.T @ palm0

    # 1) plain retarget: five fingertips and the palm direction, no knowledge of the object
    def solve_plain():
        x = np.zeros(model.nq); Q, err = [], []
        for i in range(n):
            Rt = palm_target(i); prev = x.copy()
            def res(q):
                data.qpos[:] = q; mj.mj_kinematics(model, data)
                return np.concatenate([((data.site_xpos[sid] - tips[i]) * TIP_WEIGHT[:, None]).ravel() * 10,
                                       (data.xmat[palm].reshape(3, 3) - Rt).ravel() * 0.3, (q - prev) * 0.05])
            if i == 0:
                x[3:6] = Rot.from_matrix(Rt @ palm0.T).as_euler("xyz")
            x = least_squares(res, np.clip(x, lim[:, 0] + 1e-6, lim[:, 1] - 1e-6), bounds=(lim[:, 0], lim[:, 1]),
                              max_nfev=2000 if i == 0 else 200).x
            data.qpos[:] = x; mj.mj_kinematics(model, data)
            Q.append(x.copy()); err.append(np.linalg.norm(data.site_xpos[sid] - tips[i], axis=1))
        return np.array(Q), np.array(err)
    Q_plain, err_plain = solve_plain()

    # 2) contact registration: where the object rests, solved from touch. The hand keeps its recorded path. The object's
    #    resting pose is the one for which the hand touches it when the glove says so and not before, and for which the
    #    touching fingers pinch it from opposite sides. The published pose is the starting point for the position only:
    #    scene placement is good to a centimetre or two, which is the size of the piece itself.
    used = C[g0:g1 + 1].mean(0) > 0.5
    grip = tips[:, used].mean(1)                                   # centre of the touching fingertips
    z = grip[:, 2]; j0 = g0 + int(np.argmin(z[g0:g0 + 10]))
    rise = np.flatnonzero(z[j0:g1 + 1] > z[j0] + 0.005)
    i_lift = j0 + (int(rise[0]) if len(rise) else 0)
    rest = list(range(0, i_lift + 1))
    table = scene["table_top_z"]
    touching = lambda d: d < 0.0005
    match = lambda D, W: round(float((touching(D) == W).mean()), 3)
    pinch_frames = [i for i in rest if want[i, 0] and want[i, 1:5].any()]
    ROT_UNIT = 20.0

    def pose_of(x, ps, Rs):
        return ps + x[:3], Rot.from_rotvec(x[3:] * ROT_UNIT).as_matrix() @ Rs
    def pose_cost(x, ps, Rs, frames):
        p, Rm = pose_of(x, ps, Rs); quat = Rot.from_matrix(Rm).as_quat(scalar_first=True)
        out = []
        for i in frames:
            d, at = gaps(Q_plain[i], p, quat, points=True, reach=0.2)
            out.append(plan_error(d, want[i]))
            if i in pinch_frames:
                out.append(pinch_error(at, p, Rm, want[i]) * PINCH_WEIGHT)
        low = (hull.vertices @ Rm.T + p)[:, 2].min()
        out += [(p - p0) * 0.05, [min(low - table - 0.002, 0.0) * 10.0]]
        return np.concatenate([np.ravel(o) for o in out])

    D_before = np.array([gaps(Q_plain[i], p0, q0) for i in rest])
    # starting poses: the disc axis along the line from the thumb to the other touching fingers, either way round,
    # with the pinch at eight places around the rim
    fingers_used = [s for s in range(1, 5) if used[s]]
    line = tips[pinch_frames][:, fingers_used].mean(1) - tips[pinch_frames][:, 0]
    axis = line.mean(0) / np.linalg.norm(line.mean(0))
    mid = (tips[pinch_frames][:, fingers_used].mean(1) + tips[pinch_frames][:, 0]).mean(0) / 2
    rim = max(float(np.abs(hull.vertices[:, :2]).max()) - 0.012, 0.0)
    starts = [(p0, R0)]
    for sign in (1.0, -1.0):
        zax = sign * axis
        xax = np.cross([0.0, 0.0, 1.0], zax); xax /= np.linalg.norm(xax)
        Rs = np.stack([xax, np.cross(zax, xax), zax], 1)
        for phi in np.arange(8) * np.pi / 4:
            starts.append((mid + Rs @ np.array([rim * np.cos(phi), rim * np.sin(phi), 0.0]), Rs))
    sub = sorted(set(rest[::3]) | set(pinch_frames))
    rough = sorted(range(len(starts)), key=lambda s: float(np.square(pose_cost(np.zeros(6), *starts[s], sub)).sum()))
    best = None
    for s in rough[:4]:
        sol = least_squares(pose_cost, np.zeros(6), args=(*starts[s], sub), bounds=(-0.04, 0.04), diff_step=2e-3, max_nfev=60)
        if best is None or sol.cost < best[0].cost:
            best = (sol, s)
    sol = least_squares(pose_cost, best[0].x, args=(*starts[best[1]], rest), bounds=(-0.04, 0.04), diff_step=1e-3, max_nfev=40)
    p_new, R_new = pose_of(sol.x, *starts[best[1]])
    q_new = Rot.from_matrix(R_new).as_quat(scalar_first=True)
    D_after, pinch_deg, hold = [], [], []
    for i in rest:
        d, at = gaps(Q_plain[i], p_new, q_new, points=True, reach=0.2); D_after.append(d)
        if i in pinch_frames:
            e = pinch_error(at, p_new, R_new, want[i])
            pinch_deg.append(np.degrees(np.arccos(np.clip(1.0 - e[:2], -1.0, 1.0))))
            hold.append(HOLD_DEPTH * inradius - e[2] / HOLD_WEIGHT if e[2] > 0 else HOLD_DEPTH * inradius)
    reg["contact_registration"] = {
        "what": "resting pose of the object, solved from touch; the hand keeps its recorded path",
        "object_moved_mm": round(float(np.linalg.norm(p_new - p0)) * 1000, 1),
        "object_turned_deg": round(float(np.degrees((Rot.from_matrix(R_new) * Rot.from_matrix(R0).inv()).magnitude())), 1),
        "tilt_from_flat_deg": {"published": round(float(np.degrees(np.arccos(abs(R0[2, 2])))), 1),
                               "from_touch": round(float(np.degrees(np.arccos(abs(R_new[2, 2])))), 1)},
        "pinch_off_axis_deg": {"thumb": round(float(np.median([a[0] for a in pinch_deg])), 1),
                               "fingers": round(float(np.median([a[1] for a in pinch_deg])), 1),
                               "note": "angle between each side's surface normal and the line joining thumb and fingers; "
                                       "0 is a perfect opposing pinch, the fingertip friction of the hand model (0.3) tolerates about 17"},
        "pinch_depth_mm": {"at_least": round(float(np.min(hold)) * 1000, 1), "wanted": round(HOLD_DEPTH * inradius * 1000, 1),
                           "note": "how far inside the piece the middle of the pinch sits"},
        "plan_match_before": match(D_before, want[:i_lift + 1]), "plan_match_after": match(np.array(D_after), want[:i_lift + 1]),
        "frames": i_lift + 1, "starts_tried": len(starts),
        "note": "share of (frame, site) pairs, up to the lift, where the hand touches the resting object exactly when the glove does"}
    p0, q0, R0 = p_new, q_new, R_new

    # 3) tactile retarget, with the object's motion gated by touch
    #    Before the lift the piece rests. The fit is the plain one plus the glove's contact plan on the hand's real
    #    geometry, and the touching fingers must oppose each other, or the piece could not be carried by them alone.
    #    From the lift to the release the glove reports held contact: the fingers that hold keep their joint angles,
    #    the piece is rigid with the palm, and the wrist and the free fingers follow the recording. (The recorded
    #    fingertips drift by several millimetres over the piece there: tracking noise next to a piece this small.)
    #    After the release the piece stays where it was let go; close to the table it is set down flat on it.
    finger_dofs = [[j for j, nm in enumerate(names) if f"finger{k}_" in nm] for k in range(1, 6)]
    half = -hull.lo[2]
    quat_of = lambda Rm: Rot.from_matrix(Rm).as_quat(scalar_first=True)

    def carried(q, rel):
        """Pose of the piece when it is rigid with the palm."""
        data.qpos[:] = q; mj.mj_kinematics(model, data)
        pR = data.xmat[palm].reshape(3, 3)
        return data.xpos[palm] + pR @ rel[0], pR @ rel[1]

    def grasp_of(q, pos, Rm):
        """Pose of the piece in the palm frame."""
        data.qpos[:] = q; mj.mj_kinematics(model, data)
        pR = data.xmat[palm].reshape(3, 3)
        return pR.T @ (pos - data.xpos[palm]), pR.T @ Rm

    def set_down(pos, Rm, a):
        """Pose a share `a` of the way from where the piece was let go to lying flat on the table below it."""
        if (hull.vertices @ Rm.T + pos)[:, 2].min() > table + 0.03:
            return pos, Rm
        zax = Rm[:, 2]; up = np.array([0.0, 0.0, 1.0 if zax[2] >= 0 else -1.0])
        axis = np.cross(zax, up); s = np.linalg.norm(axis)
        turn = Rot.from_rotvec(axis / s * np.arcsin(min(s, 1.0)) * a).as_matrix() if s > 1e-9 else np.eye(3)
        return np.array([pos[0], pos[1], (1 - a) * pos[2] + a * (table + half)]), turn @ Rm

    def freeze(lo, hi, grasp, now, then):
        """Narrow the joint bounds of every finger that holds now and held at the lift to its grasp angles."""
        for s in range(5):
            if now[s] and then[s]:
                lo[finger_dofs[s]] = grasp[finger_dofs[s]] - 1e-4; hi[finger_dofs[s]] = grasp[finger_dofs[s]] + 1e-4

    def solve_tactile():
        x = Q_plain[0].copy(); Q = []
        OP, OR = np.repeat(p0[None], n, 0), np.repeat(R0[None], n, 0)
        rel = grasp = None
        for i in range(n):
            Rt = palm_target(i); prev = x.copy(); held = i_lift < i <= g1
            lo, hi = lim[:, 0].copy(), lim[:, 1].copy()
            if held:
                freeze(lo, hi, grasp, want[i], want[i_lift])
            elif i > g1:
                OP[i], OR[i] = set_down(OP[g1], OR[g1], min(1.0, (i - g1) / 6))
            def res(q):
                pos, Rm = carried(q, rel) if held else (OP[i], OR[i])
                d, at = gaps(q, pos, quat_of(Rm), points=True)
                return np.concatenate([((data.site_xpos[sid] - tips[i]) * TIP_WEIGHT[:, None]).ravel() * 10,
                                       (data.xmat[palm].reshape(3, 3) - Rt).ravel() * 0.3, (q - prev) * 0.3,
                                       plan_error(d, want[i]) * CONTACT_WEIGHT,
                                       pinch_error(at, pos, Rm, want[i]) * (0.0 if held else PINCH_IK_WEIGHT)])
            x = least_squares(res, np.clip(x, lo + 1e-6, hi - 1e-6), bounds=(lo, hi), max_nfev=200).x
            Q.append(x.copy())
            if i == i_lift:
                grasp, rel = x.copy(), grasp_of(x, p0, R0)
            if held:
                OP[i], OR[i] = carried(x, rel)
        return np.array(Q), OP, OR
    Q, OP, OR = solve_tactile()
    OQ = quat_of(OR)

    def measure(Qx):
        D, E, A, P = np.zeros((n, 6)), np.zeros((n, 5)), np.zeros(n), np.zeros((n, 5, 3))
        for i in range(n):
            d, at = gaps(Qx[i], OP[i], OQ[i], points=True)
            D[i] = d; P[i] = data.site_xpos[sid]; E[i] = np.linalg.norm(P[i] - tips[i], axis=1)
            A[i] = np.degrees(np.arccos(np.clip(1.0 - pinch_error(at, OP[i], OR[i], want[i])[:2], -1.0, 1.0))).max()
        return D, E, A, P
    d_plain, err_plain, off_plain, _ = measure(Q_plain)
    d_tac, err, off_tac, tip_path = measure(Q)
    pinched = want[:, 0] & want[:, 1:5].any(1)
    def travel(path):
        """Largest distance each touching fingertip moves over the piece between lift and release, in mm."""
        out = {}
        for s in np.flatnonzero(used):
            loc = np.array([OR[i].T @ (path[i, s] - OP[i]) for i in range(i_lift, g1 + 1) if want[i, s]])
            out[f501.FINGERS[s]] = round(float(np.linalg.norm(loc - loc[0], axis=1).max()) * 1000, 1) if len(loc) else 0.0
        return out
    med = lambda d, m: None if not m.any() else round(float(np.median(d[m])) * 1000, 1)
    per_site = {}
    for k, name in enumerate(f501.FINGERS + ("palm",)):
        on, off = want[:, k], ~want[:, k]
        per_site[name] = {"glove_contact_frames": int(on.sum()),
                          "plain_mm": {"when_glove_touches": med(d_plain[:, k], on), "when_it_does_not": med(d_plain[:, k], off)},
                          "tactile_mm": {"when_glove_touches": med(d_tac[:, k], on), "when_it_does_not": med(d_tac[:, k], off)}}
    plan_match = {"plain": match(d_plain, want), "tactile": match(d_tac, want),
                  "note": "share of (frame, site) pairs where the hand geometry touches the object exactly when the glove does"}

    # 4) the reference at the control rate: slowed and smoothed, with the same three phases rebuilt on the smoothed
    #    motion, and the contact plan restored where the smoothing blurred it
    T = (fr - fr[0]) * f501.STEP * slow
    tt = np.arange(0, T[-1], DT); K = len(tt)
    Qs = gaussian_filter1d(Q, SMOOTH_FRAMES, axis=0, mode="nearest")
    qs = np.stack([np.interp(tt, T, Qs[:, j]) for j in range(Qs.shape[1])], 1)
    contact = np.stack([np.interp(tt, T, C[:, k].astype(float)) > 0.5 for k in range(5)], 1)
    plan = np.c_[contact, np.zeros(K, bool)]
    kl = int(np.searchsorted(tt, T[i_lift], side="right")) - 1       # last step at rest
    kr = int(np.searchsorted(tt, T[g1], side="right")) - 1           # last step held
    edge = np.zeros((K, 6), bool)                                    # near a touch or a release a free finger may come close
    for s in range(5):
        for k in np.flatnonzero(np.diff(plan[:, s].astype(int))):
            edge[max(0, k - 4):k + 6, s] = True
    settle = int(round(0.4 / DT))
    q = qs.copy(); op, oR = np.repeat(p0[None], K, 0), np.repeat(R0[None], K, 0)
    rel = grasp = None
    for k in range(K):
        held = kl < k <= kr
        lo, hi = lim[:, 0].copy(), lim[:, 1].copy()
        if held:
            freeze(lo, hi, grasp, plan[k], plan[kl])
            q[k] = np.clip(qs[k], lo, hi)
        elif k > kr:
            op[k], oR[k] = set_down(op[kr], oR[kr], min(1.0, (k - kr) / settle))
        clear = np.where(edge[k], 0.001, CLEAR_M)
        def miss(x):
            pos, Rm = carried(x, rel) if held else (op[k], oR[k])
            return plan_error(gaps(x, pos, quat_of(Rm)), plan[k], clear)
        if np.any(np.abs(miss(q[k])) > 2e-4):
            step = qs[k] - qs[k - 1] if k else 0.0; prev = q[k - 1] if k else qs[k]
            def res(x):
                return np.concatenate([(x - qs[k]) * 1.0, (x - prev - step) * 2.0, miss(x) * CONTACT_WEIGHT])
            q[k] = least_squares(res, np.clip(prev + step, lo + 1e-6, hi - 1e-6), bounds=(lo, hi), max_nfev=100).x
        if k == kl:
            grasp, rel = q[k].copy(), grasp_of(q[k], p0, R0)
        if held:
            op[k], oR[k] = carried(q[k], rel)
    oq = quat_of(oR)
    tips_k, wrist_k, gap_k = np.zeros((K, 5, 3)), np.zeros((K, 7)), np.zeros((K, 6))
    for k in range(K):
        gap_k[k] = gaps(q[k], op[k], oq[k])
        tips_k[k] = data.site_xpos[sid]; wrist_k[k, :3] = data.xpos[palm]; wrist_k[k, 3:] = data.xquat[palm]
    # the same check on the final reference, per site
    check = {name: {"touches_while_glove_free_steps": int(((gap_k[:, s] < 0) & ~plan[:, s]).sum()),
                    "clear_while_glove_touches_steps": int(((gap_k[:, s] > 0) & plan[:, s]).sum()),
                    "deepest_mm": round(float(max(-gap_k[:, s].min(), 0.0)) * 1000, 1)}
             for s, name in enumerate(f501.FINGERS + ("palm",))}
    check["plan_match"] = match(gap_k, plan)
    check["largest_joint_step_rad"] = round(float(np.abs(np.diff(q, axis=0)).max()), 4)
    check["lift_step"], check["release_step"] = kl + 1, kr
    report = {
        "registration": reg,
        "object_motion": {"lift_s": round(float(fr[i_lift] * f501.STEP), 3), "release_s": round(float(fr[g1] * f501.STEP), 3),
                          "lift_height_mm": round(float(OP[:, 2].max() - p0[2]) * 1000, 1),
                          "moved_mm": round(float(np.linalg.norm(OP[-1, :2] - p0[:2])) * 1000, 1),
                          "model": "still until lifted, rigid with the palm while the glove reports held contact, then set down"},
        "fingertip_error_mm": {"plain_median": [round(float(x) * 1000, 1) for x in np.median(err_plain, 0)],
                               "tactile_median": [round(float(x) * 1000, 1) for x in np.median(err, 0)],
                               "tactile_max": [round(float(x) * 1000, 1) for x in err.max(0)],
                               "order": list(f501.FINGERS),
                               "note": "distance between CyberDex and human fingertips; the tactile solve trades it for the contact plan"},
        "gap_to_object": per_site,
        "contact_plan_match": plan_match,
        "pinch_off_axis_deg": {"plain_median": round(float(np.median(off_plain[pinched])), 1),
                               "tactile_median": round(float(np.median(off_tac[pinched])), 1),
                               "tactile_max": round(float(off_tac[pinched].max()), 1),
                               "note": "while thumb and fingers touch: angle between the surface normals and the line joining "
                                       "them. 0 is a perfect opposing pinch; the fingertip friction of the hand model (0.3) tolerates about 17"},
        "held_contact_travel_mm": {"recorded_fingertips": travel(tips), "reference": travel(tip_path),
                                   "note": "how far each touching fingertip moves over the piece between lift and release"},
        "reference_check": check,
        "palm_side_flipped": bool(flip[1, 1] < 0),
        "reference": {"steps": K, "dt": DT, "duration_s": round(K * DT, 2), "slow": slow, "smooth_sigma_frames": SMOOTH_FRAMES,
                      "press_mm": PRESS_M * 1000, "clear_mm": CLEAR_M * 1000},
    }
    return Retarget(side=side, frames=[int(f0), int(f1)], grasp_frames=[int(g0 + f0), int(g1 + f0)], t=tt, q=q, wrist=wrist_k, tips=tips_k, contact=contact,
                    obj_pose=np.c_[op, oq], hand_base=base, human_tips=tips, human_wrist=wrist,
                    obj_frames=np.c_[OP, OQ], report=report, joint_names=names)

def write_reference(rt: Retarget, scene: dict, path: Path, q_reached: np.ndarray | None = None, source: str = "") -> dict:
    """Save in the reference format shared by CyberMimic's tracker and Studio skill packages."""
    obj = scene["object"]; c = rt.side[0]
    meta = dict(object="rigid_mesh", clock="object_in_contact", obj_state=["none"], tool=None, tool_hand=None, tool_pts=[],
                contact_hands=[rt.side], hand_base=[round(float(x), 5) for x in rt.hand_base],
                frame="F501 digital twin: metres, +Z up; wrist = palm_link pose [pos, quat wxyz]",
                contact="glove tactile per finger pad, per frame (thumb to little)",
                object_name=obj["name"], object_vertices=obj["vertices"], table_top_z=scene["table_top_z"],
                slow=rt.report.get("reference", {}).get("slow", SLOW), smooth_sigma_frames=SMOOTH_FRAMES, episode="%s%05d" % (rt.side[0].upper(), rt.grasp_frames[0]),
                window_s=[round(rt.frames[0] * f501.STEP, 3), round(rt.frames[1] * f501.STEP, 3)], source=source or "F501 %s, frames %d-%d" % (scene["segment"], *rt.frames))
    K = len(rt.t)
    arrays = {"t": rt.t, f"q_{rt.side}": rt.q.astype(np.float32),
              f"qs_{rt.side}": (rt.q if q_reached is None else q_reached).astype(np.float32),
              f"wrist_{c}": rt.wrist, f"tips_{c}": rt.tips, f"contact_{c}": rt.contact,
              "obj_pose": rt.obj_pose, "obj_state": np.zeros((K, 1)), "obj_internal": np.zeros((K, 1), np.float32),
              "tool_pts": np.zeros((K, 0, 3))}
    np.savez(path, meta=json.dumps(meta), **arrays)
    return meta
