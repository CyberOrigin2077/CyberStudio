"""Tape-cut task terms (phaseK_cut_plan.md). The tape is 40 cells of 5 mm along the top seam (carton x from
-L/2 to +L/2). A cell is cut when the knife tip is inside it (|y| <= 3 mm from the seam, z in [rim-8 mm, rim+2 mm])
while moving along the seam. While the tip is in an uncut cell and moving, a resisting force F acts on the
carton along the motion (and -F on the right palm), so an unheld carton is dragged by the knife.
Cut direction: from +x (left hand's end) to -x, i.e. away from the left hand (user approved)."""
from __future__ import annotations

from typing import TYPE_CHECKING

import torch
from mjlab.utils.lab_api.math import matrix_from_quat, quat_apply, quat_apply_inverse

from dex_supermimic.assets.unbox_scene import BOARD, CARTON_H, CARTON_L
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
Y_TOL, Z_LO, Z_HI = 0.003, -0.003, 0.001
MIN_SPEED = 0.01  # m/s along the seam
LEFT_SAFE = 0.03


def _init(env):
    if not hasattr(env, "_tape"):
        n, dev = env.num_envs, env.device
        env._tape = torch.zeros(n, N_CELLS, dtype=torch.bool, device=dev)
        env._tip_prev = torch.zeros(n, 3, device=dev)
        # reset events write joint states but site positions only refresh at the next forward, so the tip read in
        # reset_tape is the PREVIOUS episode's: skip the sweep on the first step after a reset (2026-12-08: an idle
        # knife 'cut' a cell at reset)
        env._tape_fresh = torch.ones(n, dtype=torch.bool, device=dev)
        env._cut_force = torch.full((n,), 5.0, device=dev)
        r = env.scene["right"]
        env._knife_sites = r.find_sites(["knife_tip", "knife_mid"], preserve_order=True)[0]
        env._rpalm = r.find_bodies(["right_palm_link"])[0]
        env._carton_body = env.scene["carton"].find_bodies(["carton"])[0]


def knife_tip_w(env) -> torch.Tensor:
    _init(env)
    return env.scene["right"].data.site_pos_w[:, env._knife_sites[0]]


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
    moving = (v[:, 0] < -MIN_SPEED)  # cutting direction -x
    in_slot = _in_slot(p) & _in_slot(prev) & ~env._tape_fresh
    lo = _cell_of(torch.minimum(p[:, 0], prev[:, 0])).clamp(0, N_CELLS - 1)
    hi = _cell_of(torch.maximum(p[:, 0], prev[:, 0])).clamp(0, N_CELLS - 1)
    idx = torch.arange(N_CELLS, device=env.device).unsqueeze(0)
    swept = (idx >= lo.unsqueeze(1)) & (idx <= hi.unsqueeze(1)) & (in_slot & moving).unsqueeze(1)
    cur = _cell_of(p[:, 0]).clamp(0, N_CELLS - 1)
    resisting = _in_slot(p) & ~env._tape.gather(1, cur.unsqueeze(1)).squeeze(1) & (v[:, 0].abs() > MIN_SPEED / 2)
    env._tape |= swept
    env._tip_prev = p.clone()
    env._tape_fresh[:] = False
    # resistance along the knife motion (carton x axis), on the carton; reaction on the right palm
    c = env.scene["carton"]
    xax = matrix_from_quat(c.data.root_link_quat_w)[..., :, 0]
    f = (env._cut_force * torch.sign(v[:, 0]) * resisting.float()).unsqueeze(1) * xax
    zero = torch.zeros(env.num_envs, 1, 3, device=env.device)
    c.write_external_wrench_to_sim(f.unsqueeze(1), zero, body_ids=env._carton_body)
    env.scene["right"].write_external_wrench_to_sim(-f.unsqueeze(1), zero, body_ids=env._rpalm)
    env._resisting = resisting


def reset_tape(env: ManagerBasedRlEnv, env_ids: torch.Tensor, force_range: tuple[float, float] = (5.0, 5.0)):
    _init(env)
    env._tape[env_ids] = False
    env._cut_force[env_ids] = torch.empty(len(env_ids), device=env.device).uniform_(*force_range)
    env._tape_fresh[env_ids] = True


def tape_obs(env: ManagerBasedRlEnv) -> torch.Tensor:
    _init(env)
    return env._tape.float()


def cut_fraction(env: ManagerBasedRlEnv) -> torch.Tensor:
    _init(env)
    return env._tape.float().mean(dim=1)


def next_cell_pos(env: ManagerBasedRlEnv) -> torch.Tensor:
    """Carton-frame position of the first uncut cell from the +x end (cut direction -x), at the slot centre."""
    _init(env)
    uncut = ~env._tape
    # highest-index uncut cell (we cut from +x toward -x)
    idx = torch.where(uncut.any(1), N_CELLS - 1 - uncut.flip(1).float().argmax(1), torch.zeros_like(uncut[:, 0], dtype=torch.long))
    x = TAPE_X_MIN + (idx.float() + 0.5) * CELL
    return torch.stack([x, torch.zeros_like(x), torch.full_like(x, -0.0015)], dim=-1)


def left_knife_dist(env: ManagerBasedRlEnv) -> torch.Tensor:
    """Min distance from the knife (tip, blade centre) to any left-hand body origin or fingertip (m)."""
    _init(env)
    r, l = env.scene["right"], env.scene["left"]
    k = r.data.site_pos_w[:, env._knife_sites]  # (N, 2, 3)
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
    inside = (p[:, 0].abs() < CARTON_L / 2) & (p[:, 1].abs() < 0.055)
    return ((-p[:, 2] - max_depth).clamp(min=0) / 0.01) * inside


def knife_below_table(env: ManagerBasedRlEnv) -> torch.Tensor:
    z = knife_tip_w(env)[:, 2] - env.scene.env_origins[:, 2]
    return (z < 0.002).float()


def knife_hit_left(env: ManagerBasedRlEnv, dist: float = 0.01) -> torch.Tensor:
    return left_knife_dist(env) < dist
