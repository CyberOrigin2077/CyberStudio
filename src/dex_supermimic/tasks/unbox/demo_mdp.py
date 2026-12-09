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
