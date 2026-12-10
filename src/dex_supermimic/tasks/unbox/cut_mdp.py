"""Tape-cut task terms (phaseK_cut_plan.md). The tape is 40 cells of 5 mm along the top seam (carton x from
-L/2 to +L/2). A cell is cut when the knife tip is inside it (|y| <= 3 mm from the seam, z in [rim-8 mm, rim+2 mm])
while moving along the seam. While the tip is in an uncut cell and moving, a resisting force F acts on the
carton along the motion (and -F on the right palm), so an unheld carton is dragged by the knife.
Cut direction: from +x (left hand's end) to -x, i.e. away from the left hand (user approved)."""
from __future__ import annotations

from typing import TYPE_CHECKING

import torch
from mjlab.utils.lab_api.math import matrix_from_quat, quat_apply, quat_apply_inverse

from dex_supermimic.assets.unbox_scene import BOARD, CARTON_H, CARTON_L, CARTON_W
from dex_supermimic.tasks.unbox.mdp import carton_disp_penalty, carton_pos, carton_rot6d, carton_tilt  # noqa: F401

if TYPE_CHECKING:
    from mjlab.envs import ManagerBasedRlEnv

# Tape cells cover x in [-L/2, TAPE_X_MAX]: the 4 cm next to the left hand's end are not required (user decision
# 2026-12-08: a hand holding the end cannot keep 3 cm from a knife entering at the very end). 32 cells x 5 mm.
TAPE_X_MIN, TAPE_X_MAX = -CARTON_L / 2, CARTON_L / 2 - 0.04
N_CELLS = 32
CELL = (TAPE_X_MAX - TAPE_X_MIN) / N_CELLS
# z is measured from the TAPE surface = top of the closed majors (rim + 2 boards). Under the seam, the minor flaps
# lie one board below the majors for |x| > 4.5 cm, so a real cut is shallow: blade 0-3 mm below the tape surface.
TAPE_Z = CARTON_H + 2 * BOARD
# Z_LO -6 mm (was -3 mm until cut3): policies cut at 4-5 mm depth, which cuts real tape too, but cells below -3 mm
# did not count, so they skipped cells and then stalled (2026-12-08). -6 mm = the knife_too_deep threshold.
Y_TOL, Z_LO, Z_HI = 0.003, -0.006, 0.001
# No speed threshold (2026-12-08, user-approved): a 2 cm/s threshold made a policy that pushes slowly against the
# resistance pay the resistance without cutting, and it learned to stop after ~10%. A cell is cut when the tip,
# in the slot, advances along -x across it; settling right after a reset is handled by the 3-step _tape_fresh.
LEFT_SAFE = 0.03


def _init(env):
    if not hasattr(env, "_tape"):
        n, dev = env.num_envs, env.device
        env._tape = torch.zeros(n, N_CELLS, dtype=torch.bool, device=dev)
        env._tip_prev = torch.zeros(n, 3, device=dev)
        # reset events write joint states but site positions only refresh at the next forward, so the tip read in
        # reset_tape is the PREVIOUS episode's: skip the sweep on the first step after a reset (2026-12-08: an idle
        # knife 'cut' a cell at reset)
        env._tape_fresh = torch.full((n,), 3, dtype=torch.long, device=dev)  # steps left with cutting disabled
        env._cut_force = torch.full((n,), 5.0, device=dev)
        r = env.scene["right"]
        # phaseC connect scene: the knife is its own entity (welded while held)
        env._knife_ent = "knife" if "knife" in env.scene.entities else "right"
        env._knife_sites = env.scene[env._knife_ent].find_sites(["knife_tip", "knife_mid"], preserve_order=True)[0]
        env._rpalm = r.find_bodies(["right_palm_link"])[0]
        env._carton_body = env.scene["carton"].find_bodies(["carton"])[0]


def knife_tip_w(env) -> torch.Tensor:
    _init(env)
    return env.scene[env._knife_ent].data.site_pos_w[:, env._knife_sites[0]]


def knife_tip_carton(env) -> torch.Tensor:
    """Knife tip in the carton frame, origin on the tape surface at the seam centre."""
    c = env.scene["carton"]
    rel = quat_apply_inverse(c.data.root_link_quat_w, knife_tip_w(env) - c.data.root_link_pos_w)
    rel[:, 2] -= TAPE_Z
    return rel


def knife_axes_carton(env) -> torch.Tensor:
    """Blade 'down' (palm +y) and blade-plane normal (palm +x) in the carton frame, flattened (N, 6)."""
    r = env.scene["right"]; c = env.scene["carton"]
    _init(env)
    q = r.data.body_link_quat_w[:, env._rpalm[0]]
    down = quat_apply(q, torch.tensor([0.0, 1.0, 0.0], device=env.device).expand(env.num_envs, 3))
    nrm = quat_apply(q, torch.tensor([1.0, 0.0, 0.0], device=env.device).expand(env.num_envs, 3))
    cq = c.data.root_link_quat_w
    return torch.cat([quat_apply_inverse(cq, down), quat_apply_inverse(cq, nrm)], dim=-1)


def _cell_of(x: torch.Tensor) -> torch.Tensor:
    return ((x - TAPE_X_MIN) / CELL).floor().long()


def _in_slot(p: torch.Tensor) -> torch.Tensor:
    return (p[:, 1].abs() <= Y_TOL) & (p[:, 2] >= Z_LO) & (p[:, 2] <= Z_HI) & (p[:, 0] >= TAPE_X_MIN) & (p[:, 0] <= TAPE_X_MAX)


def tape_step(env: ManagerBasedRlEnv, env_ids=None, force: float | None = None):
    """'step' event: update cut cells from the tip motion since the last step and set the cutting resistance."""
    _init(env)
    p = knife_tip_carton(env)
    prev = env._tip_prev
    v = (p - prev) / env.step_dt
    moving = (v[:, 0] < 0)  # advancing in the cutting direction -x
    # cutting is off for the first 3 steps after a reset: stale kinematics on step 0, and a staged start settles
    # ~2.5 mm along -x in the first steps (2026-12-08: every knife start 'cut' its first cell)
    in_slot = _in_slot(p) & _in_slot(prev) & (env._tape_fresh == 0)
    lo = _cell_of(torch.minimum(p[:, 0], prev[:, 0])).clamp(0, N_CELLS - 1)
    hi = _cell_of(torch.maximum(p[:, 0], prev[:, 0])).clamp(0, N_CELLS - 1)
    idx = torch.arange(N_CELLS, device=env.device).unsqueeze(0)
    swept = (idx >= lo.unsqueeze(1)) & (idx <= hi.unsqueeze(1)) & (in_slot & moving).unsqueeze(1)
    cur = _cell_of(p[:, 0]).clamp(0, N_CELLS - 1)
    resisting = _in_slot(p) & ~env._tape.gather(1, cur.unsqueeze(1)).squeeze(1) & moving
    env._tape |= swept
    env._tip_prev = p.clone()
    env._tape_fresh = (env._tape_fresh - 1).clamp(min=0)
    # resistance along the knife motion (carton x axis), on the carton; reaction on the right palm
    c = env.scene["carton"]
    xax = matrix_from_quat(c.data.root_link_quat_w)[..., :, 0]
    # force ramps 0 -> full over 0..1 cm/s: a constant force on every tiny -x jitter (no speed threshold any more)
    # pushed a held carton 5.5 mm, and 94 mm at 3 N, before any cutting (2026-12-08)
    ramp = (-v[:, 0] / 0.01).clamp(0.0, 1.0)
    f = (-env._cut_force * ramp * resisting.float()).unsqueeze(1) * xax  # along the knife motion (-x) on the carton
    zero = torch.zeros(env.num_envs, 1, 3, device=env.device)
    c.write_external_wrench_to_sim(f.unsqueeze(1), zero, body_ids=env._carton_body)
    env.scene["right"].write_external_wrench_to_sim(-f.unsqueeze(1), zero, body_ids=env._rpalm)
    env._resisting = resisting


def reset_tape(env: ManagerBasedRlEnv, env_ids: torch.Tensor, force_range: tuple[float, float] = (5.0, 5.0)):
    _init(env)
    env._tape[env_ids] = False
    env._cut_force[env_ids] = torch.empty(len(env_ids), device=env.device).uniform_(*force_range)
    env._tape_fresh[env_ids] = 3


def tape_obs(env: ManagerBasedRlEnv) -> torch.Tensor:
    _init(env)
    return env._tape.float()


def cut_fraction(env: ManagerBasedRlEnv) -> torch.Tensor:
    _init(env)
    return env._tape.float().mean(dim=1)


def next_cell_pos(env: ManagerBasedRlEnv) -> torch.Tensor:
    """Carton-frame position of the nearest uncut cell AHEAD of the tip (cut direction -x), at the slot centre; if
    none is ahead, the highest-index uncut cell. (Until cut3 it was always the highest-index uncut cell, so a skipped
    cell behind the knife pulled it backwards, where moving does not cut -> policies stalled, 2026-12-08.)"""
    _init(env)
    uncut = ~env._tape
    ar = torch.arange(N_CELLS, device=env.device).unsqueeze(0)
    cur = _cell_of(knife_tip_carton(env)[:, 0]).clamp(0, N_CELLS - 1).unsqueeze(1)
    # 'ahead' only once cutting has started: before that the target is the tape start (an idle knife at x=-7.6 cm
    # otherwise had 'ahead' cells right next to it and earned reach reward, 2026-12-08)
    ahead = uncut & (ar <= cur) & env._tape.any(1, keepdim=True)
    pick = torch.where(ahead.any(1, keepdim=True), ahead, uncut)
    # highest-index cell in pick (we cut from +x toward -x)
    idx = torch.where(pick.any(1), N_CELLS - 1 - pick.flip(1).float().argmax(1), torch.zeros_like(uncut[:, 0], dtype=torch.long))
    x = TAPE_X_MIN + (idx.float() + 0.5) * CELL
    return torch.stack([x, torch.zeros_like(x), torch.full_like(x, -0.0015)], dim=-1)


def left_knife_dist(env: ManagerBasedRlEnv) -> torch.Tensor:
    """Min distance from the knife (tip, blade centre) to any left-hand body origin or fingertip (m)."""
    _init(env)
    r, l = env.scene["right"], env.scene["left"]
    k = env.scene[env._knife_ent].data.site_pos_w[:, env._knife_sites]  # (N, 2, 3)
    pts = torch.cat([l.data.body_link_pos_w, l.data.site_pos_w], dim=1)  # (N, B+S, 3)
    return torch.cdist(k, pts).amin(dim=(1, 2))


# ----------------------------------------------------------------------------- rewards (audit before training)


def left_grip(env: ManagerBasedRlEnv, sensor_name: str = "left_carton") -> torch.Tensor:
    found = env.scene[sensor_name].data.found
    return (found > 0).any(dim=-1).float()


def knife_reach(env: ManagerBasedRlEnv, std: float = 0.10) -> torch.Tensor:
    d = torch.linalg.norm(knife_tip_carton(env) - next_cell_pos(env), dim=-1)
    return torch.exp(-d / std) * (cut_fraction(env) < 1.0)


def cut_progress(env: ManagerBasedRlEnv, sensor_name: str = "left_carton") -> torch.Tensor:
    return cut_fraction(env) * left_grip(env, sensor_name)


def all_cut(env: ManagerBasedRlEnv) -> torch.Tensor:
    return (cut_fraction(env) >= 1.0).float()


def knife_near_left(env: ManagerBasedRlEnv) -> torch.Tensor:
    return ((LEFT_SAFE - left_knife_dist(env)) / LEFT_SAFE).clamp(min=0)


def knife_too_deep(env: ManagerBasedRlEnv, max_depth: float = 0.006) -> torch.Tensor:
    p = knife_tip_carton(env)
    inside = (p[:, 0].abs() < CARTON_L / 2) & (p[:, 1].abs() < CARTON_W / 2)
    return ((-p[:, 2] - max_depth).clamp(min=0) / 0.01) * inside


def knife_below_table(env: ManagerBasedRlEnv) -> torch.Tensor:
    z = knife_tip_w(env)[:, 2] - env.scene.env_origins[:, 2]
    return (z < 0.002).float()


def knife_hit_left(env: ManagerBasedRlEnv, dist: float = 0.01) -> torch.Tensor:
    return left_knife_dist(env) < dist


# ----------------------------------------------------------------------------- staged starts (K3)
# Captured from the passing K0 scripted run (check_cut.py, carton at the origin, yaw 0, t = 8.4 s): left hand
# gripping the +x end (yaw 1.0, palm on the end of the top, fingers on the -y wall), knife tip in the slot at the
# start of the tape (x = +5.95 cm, 2.5 mm below the tape surface). Joint order = entity joint order.
GRIP_LEFT_Q = [-0.0921, -0.0072, -0.1015, 0.0081, 0.0076, 0.9999, 0.0919, -1.4262, -0.7428, 0.238, 1.0703, 0.0247, 0.8714, 0.5298, 1.1271, 0.0229, 0.9471, 0.5682, 1.1334, -0.0038, 0.9554, 0.5728, 1.1346, 0.0064, 0.9587, 0.5713]
GRIP_LEFT_TARGET = [0.9, -1.48, -0.61, 0.26, 1.2, 0.0, 1.0, 0.6, 1.2, 0.0, 1.0, 0.6, 1.2, 0.0, 1.0, 0.6, 1.2, 0.0, 1.0, 0.6]  # finger servo targets that keep squeezing
KNIFE_RIGHT_WRIST_Q = [0.1377, -0.0, -0.0705, -0.0, 0.0, -0.0]


def reset_cut_start(env: ManagerBasedRlEnv, env_ids: torch.Tensor, grip_prob: float = 0.0, knife_prob: float = 0.0):
    """After reset_carton: with grip_prob the left hand starts gripping (carton yaw forced to 0, wrist shifted by the
    carton's xy offset); with knife_prob (only within the gripped ones) the knife also starts in the slot."""
    if grip_prob <= 0:
        return
    dev = env.device
    u = torch.rand(len(env_ids), device=dev)
    g = env_ids[u < grip_prob]
    if len(g) == 0:
        return
    k = env_ids[u < grip_prob * knife_prob]
    # Positions come from env._carton_start (written by reset_carton), NOT from c.data: body poses are only
    # refreshed at the next forward, so c.data still held the previous episode's carton (2026-12-08: gripped starts
    # "moved" 16 mm in a static check and knife starts cut cells).
    c = env.scene["carton"]
    start = env._carton_start
    root = torch.zeros(len(g), 13, device=dev)
    root[:, :3] = start[g] + env.scene.env_origins[g]
    root[:, 3] = 1.0
    c.write_root_state_to_sim(root, env_ids=g)
    off = start[g, :2]
    L = env.scene["left"]
    q = torch.tensor(GRIP_LEFT_Q, device=dev).repeat(len(g), 1)
    q[:, :2] += off
    L.write_joint_state_to_sim(q, torch.zeros_like(q), env_ids=g)
    tgt = q.clone(); tgt[:, 6:] = torch.tensor(GRIP_LEFT_TARGET, device=dev)
    L.set_joint_position_target(tgt, env_ids=g)
    if len(k):
        R = env.scene["right"]
        wid = R.find_joints(["wrist_tx", "wrist_ty", "wrist_tz", "wrist_rx", "wrist_ry", "wrist_rz"], preserve_order=True)[0]
        qr = torch.tensor(KNIFE_RIGHT_WRIST_Q, device=dev).repeat(len(k), 1)
        qr[:, :2] += start[k, :2]
        R.write_joint_state_to_sim(qr, torch.zeros_like(qr), joint_ids=wid, env_ids=k)
