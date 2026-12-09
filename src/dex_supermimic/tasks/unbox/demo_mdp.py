"""phaseK2 D4: demo-guided terms for the cyberdex cut task (Dex-Cut-Cyberdex2-K2a/b).

Data: data/d3_snaps.npz, captured from the passing D3 scripted reproduction (scripts/cyberdex/replay_d2.py,
F = 2 N, 2026-12-09): 'hold' (left hand squeezing the +x end in the demo way, knife above the entry), 'slot' (knife
tip just entered the slot at the entry), 'mid' (half of the tape cut). Joint states are in entity joint order with the
carton at the origin, yaw 0 (offsets: carton start xy is added to the wrist slides at reset).

Terms (plan phaseK2_demo_plan.md D4):
- left_demo_hold: exp(-mean fingertip distance to the demo hold fingertips / 3 cm) (carton frame)
- route_ref: exp(-distance of the knife tip to the demo route / 2 cm), annealed 1 -> 0 over ANNEAL_ITERS iterations
- knife_near_left_k2: 0 above 5 cm, ((5 cm - d) / 2 cm)^2 up to 1 at 3 cm and below (user: penalty from 5 cm)
- reset_demo_start: staged starts from the snapshots
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import torch
from mjlab.utils.lab_api.math import quat_apply_inverse

from . import cut_mdp as cm

_S = np.load(Path(__file__).resolve().parent / "data" / "d3_snaps.npz")
_CARTON0 = np.array([0.0, 0.0, 0.001])  # reset_carton puts the carton bottom at z = 1 mm


def _snap(stage):
    return {k.split("__", 1)[1]: _S[k] for k in _S.files if k.startswith(stage + "__")}


HOLD = _snap("hold")
HOLD_TIPS = HOLD["left_tips_carton"] - (HOLD["carton"] - _CARTON0)  # (5, 3): thumb..little, tape-surface frame
# demo route (D3): approach point 3 cm toward -x and 3 cm up from the entry, the entry in the slot, then along the
# seam past the -x end (tape surface frame, metres)
ROUTE = np.array([[0.0285, 0.0, 0.030], [0.0585, 0.0, -0.0025], [-cm.CARTON_L / 2 - 0.01, 0.0, -0.0025]])
ANNEAL_ITERS, STEPS_PER_ITER = 2000, 24


def _to_carton(env, p_w):  # (N, K, 3) world -> tape-surface carton frame
    c = env.scene["carton"]; n, k = p_w.shape[:2]
    rel = p_w - c.data.root_link_pos_w.unsqueeze(1)
    rel = quat_apply_inverse(c.data.root_link_quat_w.unsqueeze(1).expand(-1, k, -1).reshape(-1, 4), rel.reshape(-1, 3)).reshape(n, k, 3)
    rel[..., 2] -= cm.TAPE_Z
    return rel


def left_demo_hold(env, std: float = 0.03) -> torch.Tensor:
    L = env.scene["left"]
    if not hasattr(env, "_ltip_ids"):
        env._ltip_ids = L.find_sites([f"left_finger{k}_tip" for k in range(1, 6)], preserve_order=True)[0]
        env._hold_tips = torch.tensor(HOLD_TIPS, dtype=torch.float32, device=env.device)
    tips = _to_carton(env, L.data.site_pos_w[:, env._ltip_ids])
    return torch.exp(-torch.linalg.norm(tips - env._hold_tips, dim=-1).mean(-1) / std)


def _seg_dist(p, a, b):
    ab = b - a; u = ((p - a) @ ab / (ab @ ab)).clamp(0, 1)
    return torch.linalg.norm(p - (a + u.unsqueeze(-1) * ab), dim=-1)


def route_ref(env, std: float = 0.02) -> torch.Tensor:
    if not hasattr(env, "_route"):
        env._route = torch.tensor(ROUTE, dtype=torch.float32, device=env.device)
    p = cm.knife_tip_carton(env); r = env._route
    d = torch.minimum(_seg_dist(p, r[0], r[1]), _seg_dist(p, r[1], r[2]))
    w = max(0.0, 1.0 - env.common_step_counter / (ANNEAL_ITERS * STEPS_PER_ITER))
    return w * torch.exp(-d / std) * (cm.cut_fraction(env) < 1.0)


def knife_near_left_k2(env, start: float = 0.05, full: float = 0.03) -> torch.Tensor:
    return ((start - cm.left_knife_dist(env)) / (start - full)).clamp(0.0, 1.0) ** 2


def reset_demo_start(env, env_ids: torch.Tensor, probs=(0.4, 0.2, 0.2, 0.2)):
    """After reset_carton / reset_tape: per env choose scratch / hold / slot / mid with probs. Non-scratch: carton
    yaw forced to 0 at its start xy (+ the snapshot's own carton offset), hands and tape from the snapshot."""
    dev = env.device; cm._init(env)
    u = torch.rand(len(env_ids), device=dev); edges = np.cumsum(probs)
    L, R, C = env.scene["left"], env.scene["right"], env.scene["carton"]
    start = env._carton_start
    for si, stage in enumerate(("hold", "slot", "mid"), start=1):
        ids = env_ids[(u >= edges[si - 1]) & (u < edges[si])]
        if len(ids) == 0:
            continue
        S = _snap(stage); off = torch.tensor(S["carton"] - _CARTON0, dtype=torch.float32, device=dev)
        root = torch.zeros(len(ids), 13, device=dev); root[:, :3] = start[ids] + off + env.scene.env_origins[ids]; root[:, 3] = 1.0
        C.write_root_state_to_sim(root, env_ids=ids)
        # the carton now starts at start + the snapshot's offset (~4 mm): move the displacement reference too, else
        # carton_disp charged the offset every step (static check 2026-12-09: 4.9 mm in every env)
        start[ids] = start[ids] + off
        sxy = start[ids, :2] - off[:2]
        for ent, q, tgt in ((L, S["left_q"], None), (R, S["right_q"], None)):
            qq = torch.tensor(q, dtype=torch.float32, device=dev).repeat(len(ids), 1); qq[:, :2] += sxy  # wrist_tx/ty first
            ent.write_joint_state_to_sim(qq, torch.zeros_like(qq), env_ids=ids)
            ent.set_joint_position_target(qq, env_ids=ids)
        lt = torch.tensor(S["left_q"], dtype=torch.float32, device=dev).repeat(len(ids), 1); lt[:, :2] += sxy
        lt[:, 6:] = torch.tensor(S["left_target"][6:], dtype=torch.float32, device=dev)   # finger squeeze targets
        L.set_joint_position_target(lt, env_ids=ids)
        env._tape[ids] = torch.tensor(S["tape"], dtype=torch.bool, device=dev)
        env._tip_prev[ids] = torch.tensor(S["tip"], dtype=torch.float32, device=dev)


# ----------------------------------------------------------------------------- K2c (2026-12-09, D5 diagnosis)
# k2b-s7 (diag_after_cut.py): after the cut the reward was a flat +12/s whatever the hands did (cut_progress =
# fraction x any left contact, all_cut), the carton displacement cost was ~2 % of it, action rate 0.04 %, and any
# left contact (palm pressed on the top) paid like the demo side grip -> hands jittered with saturated actions after
# the cut and the carton was pushed 16 mm. K2c: success ends the episode with a one-off bonus discounted by the
# episode's carton push and knife-left distance; cut reward per newly cut length only while the left hand grips the
# sides like the demo; heavier carton push, action rate, saturation and wrist speed costs.
SIDE_IN, SIDE_OUT, SIDE_TOP, THUMB_IN = 0.005, 0.02, 0.005, 0.03  # tip pad within 5 mm inside .. 2 cm outside the side wall, below top + 5 mm


def sides_grip(env, sensor_name: str = "left_carton") -> torch.Tensor:
    """Demo grip: left touches the carton, thumb tip at the +y wall and >= 2 of index..little tips at the -y wall."""
    left_demo_hold(env)  # caches the tip site ids
    tips = _to_carton(env, env.scene["left"].data.site_pos_w[:, env._ltip_ids])
    hw = cm.CARTON_W / 2; y, z = tips[..., 1], tips[..., 2]
    # thumb: on the +y wall or hooked over the +y edge (within 3 cm of it on the top): the demo thumb is at the edge
    # (0.3 cm below the top) and the scripted D3 grip's thumb slid 3 cm onto the top once the tape was cut (K2c
    # audit 2026-12-09); moving the thumb target 2.5 cm lower put the four fingers on the top instead (reverted)
    thumb = (y[:, 0] > hw - THUMB_IN) & (y[:, 0] < hw + SIDE_OUT) & (z[:, 0] < 0.02)
    fing = ((y[:, 1:] < -hw + SIDE_IN) & (y[:, 1:] > -hw - SIDE_OUT) & (z[:, 1:] < SIDE_TOP)).sum(-1) >= 2
    touch = (env.scene[sensor_name].data.found > 0).any(dim=-1)
    return (thumb & fing & touch).float()


def _k2c_init(env):
    if not hasattr(env, "_k2c_fprev"):
        n, dev = env.num_envs, env.device
        env._k2c_fprev = torch.zeros(n, device=dev); env._k2c_maxdisp = torch.zeros(n, device=dev)
        env._k2c_minkl = torch.full((n,), 9.0, device=dev)


def reset_k2c(env, env_ids: torch.Tensor):
    """After reset_tape / reset_demo_start: per-episode trackers (mid starts begin at cut fraction 0.5)."""
    _k2c_init(env)
    env._k2c_fprev[env_ids] = cm.cut_fraction(env)[env_ids]
    env._k2c_maxdisp[env_ids] = 0.0; env._k2c_minkl[env_ids] = 9.0


def cut_delta(env) -> torch.Tensor:
    """Newly cut fraction this step, paid only while sides_grip (a cut without the demo grip is never paid)."""
    _k2c_init(env)
    f = cm.cut_fraction(env); d = (f - env._k2c_fprev).clamp(min=0); env._k2c_fprev = f.clone()
    return d * sides_grip(env)


def success_bonus(env, disp_full: float = 0.02, safe: float = 0.03) -> torch.Tensor:
    """1 on the step the whole tape is cut (that step terminates), x (1 - 0.5 min(max push / 2 cm, 1)), x 0.5 if the
    knife came within 3 cm of the left hand in the episode. Also updates the per-episode trackers every step."""
    _k2c_init(env)
    from dex_supermimic.tasks.unbox.mdp import carton_disp_penalty
    env._k2c_maxdisp = torch.maximum(env._k2c_maxdisp, carton_disp_penalty(env))
    env._k2c_minkl = torch.minimum(env._k2c_minkl, cm.left_knife_dist(env))
    done = (cm.cut_fraction(env) >= 1.0).float()
    q = (1 - 0.5 * (env._k2c_maxdisp / disp_full).clamp(max=1.0)) * torch.where(env._k2c_minkl >= safe, 1.0, 0.5)
    return done * q


def carton_disp_k2c(env, free: float = 0.005, steep: float = 0.01) -> torch.Tensor:
    """Push beyond 5 mm (m), x5 beyond 1 cm. The squeeze itself pushes 5-6 mm (D3), so a cost from 0 made 'hold
    only' score below 'idle' in the K2c audit (2026-12-09)."""
    from dex_supermimic.tasks.unbox.mdp import carton_disp_penalty
    d = carton_disp_penalty(env)
    return (d - free).clamp(min=0) + 4.0 * (d - steep).clamp(min=0)


def all_cut_done(env) -> torch.Tensor:
    return cm.cut_fraction(env) >= 1.0


def action_excess(env) -> torch.Tensor:
    """Raw policy output beyond the +-1 clip (k2b-s7: 28-65 % of the components saturated)."""
    return ((env.action_manager.action.abs() - 1.0).clamp(min=0) ** 2).sum(-1)


def wrist_speed(env) -> torch.Tensor:
    """Squared linear speed of both wrists (m^2/s^2)."""
    out = 0
    for s in ("left", "right"):
        e = env.scene[s]
        if not hasattr(env, f"_{s}_wslide"):
            setattr(env, f"_{s}_wslide", e.find_joints(["wrist_tx", "wrist_ty", "wrist_tz"], preserve_order=True)[0])
        out = out + (e.data.joint_vel[:, getattr(env, f"_{s}_wslide")] ** 2).sum(-1)
    return out
