"""phaseK2 K3 (2026-12-09, user approved after the DexMimic discussion): residual policy around the D3 scripted
reference (DexMimic arXiv 2610.19089: base action from the reference + small residual, tracking-dominated reward
with the object term largest, early termination on deviation, reference state initialisation).

Reference: data/k3_ref.npz, recorded from the passing D3 scripted run (replay_d2.py, K2c task, F = 2 N, carton at the
origin, yaw 0, 723 steps of 0.02 s, whole tape cut at 14.48 s). Per step: joint targets lt / rt and states lq / rq of
both hands (entity joint order, wrist_tx/ty first), knife tip and left fingertips in the tape-surface carton frame,
tape bitmap, carton position.

Phase clock (as in D3, not time-indexed): the reference index k advances by one step only while the knife tip is
within 1 cm of the reference tip, so a slower cut (more resistance) is not terminated for lagging.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import torch
from mjlab.envs.mdp.actions.actions import JointPositionAction, JointPositionActionCfg
from dataclasses import dataclass

from . import cut_mdp as cm
from . import demo_mdp as dm

_R = np.load(Path(__file__).resolve().parent / "data" / "k3_ref.npz")
K = len(_R["t"])
K_HOLD = int(np.searchsorted(_R["t"], 9.2))  # left hand gripping from here (D3 snapshot 'hold')
GATE = 0.01
# K3b: before the blade nears the tape (first reference step with the tip < 1 cm above it) the clock runs on time.
# K3 (gated everywhere): the mean policy sat ~1 cm behind the reference in free air (ref step ~206, 4 s), the clock
# stopped and every episode ended in k3_stall; with action noise 86 % succeeded (2026-12-09, k3-s42 model_1000)
K_FREE = int(np.argmax(_R["tip"][:, 2] < 0.01))


def _ref(env):
    if not hasattr(env, "_k3"):
        dev = env.device
        env._k3 = {k: torch.tensor(_R[k], dtype=torch.float32, device=dev) for k in ("lt", "rt", "lq", "rq", "tip", "ltips", "carton")}
        env._k3["tape"] = torch.tensor(_R["tape"], dtype=torch.bool, device=dev)
        env._k3_k = torch.zeros(env.num_envs, dtype=torch.long, device=dev)
        env._k3_dxy = torch.zeros(env.num_envs, 2, device=dev)
        env._k3_stall = torch.zeros(env.num_envs, dtype=torch.long, device=dev)
    return env._k3


# ----------------------------------------------------------------------------- action: reference + smoothed residual
class ResidualJointPositionAction(JointPositionAction):
    """target = EMA(offset + scale * a), offset = reference target written by k3_step / reset_k3 (DexMimic: alpha 0.4)."""

    def __init__(self, cfg, env):
        super().__init__(cfg, env)
        self._offset = torch.zeros_like(self._raw_actions)  # per-env reference targets (a float offset by default)
        self._prev = torch.zeros_like(self._raw_actions)
        self._fresh = torch.ones(self.num_envs, dtype=torch.bool, device=self.device)

    def process_actions(self, actions: torch.Tensor):
        super().process_actions(actions)
        a = self.cfg.alpha
        sm = a * self._processed_actions + (1 - a) * self._prev
        self._processed_actions = torch.where(self._fresh.unsqueeze(1), self._processed_actions, sm)
        self._prev = self._processed_actions.clone(); self._fresh[:] = False

    def reset(self, env_ids=None):
        super().reset(env_ids)
        self._fresh[env_ids if env_ids is not None else slice(None)] = True


@dataclass(kw_only=True)
class ResidualJointPositionActionCfg(JointPositionActionCfg):
    alpha: float = 0.4

    def build(self, env):
        return ResidualJointPositionAction(self, env)


def _set_offsets(env, ids=None):
    R = _ref(env); k = (env._k3_k + 1).clamp(max=K - 1)
    am = env.action_manager
    lt, rt = R["lt"][k].clone(), R["rt"][k].clone()
    lt[:, :2] += env._k3_dxy; rt[:, :2] += env._k3_dxy
    for name, src, sl in (("left_wrist", lt, slice(0, 6)), ("left_fingers", lt, slice(6, 27)), ("right_wrist", rt, slice(0, 6))):
        term = am.get_term(name)
        if ids is None:
            term._offset[:] = src[:, sl]
        else:
            term._offset[ids] = src[ids, sl]


# ----------------------------------------------------------------------------- events
def k3_step(env, env_ids=None):
    """Advance the phase where the knife tip tracks the reference, then write the next reference targets."""
    R = _ref(env)
    err = torch.linalg.norm(cm.knife_tip_carton(env) - R["tip"][env._k3_k], dim=-1)
    adv = err < GATE
    if getattr(env, "_k3_free_clock", False):
        adv = adv | (env._k3_k < K_FREE)
    env._k3_dk = adv.float()
    env._k3_k = torch.where(adv, (env._k3_k + 1).clamp(max=K - 1), env._k3_k)
    env._k3_stall = torch.where(adv, torch.zeros_like(env._k3_stall), env._k3_stall + 1)
    _set_offsets(env)


def reset_k3(env, env_ids: torch.Tensor, p_start: float = 0.3, tail: int = 30):
    """Reference state initialisation: with p_start from the reference start, else a uniform reference step (not the
    last `tail`). Carton yaw must be 0 (reset_carton yaw_range = 0); the reference is shifted by the carton's xy."""
    R = _ref(env); dev = env.device; n = len(env_ids)
    k0 = torch.randint(0, K - tail, (n,), device=dev)
    k0 = torch.where(torch.rand(n, device=dev) < p_start, torch.zeros_like(k0), k0)
    start = env._carton_start
    off = R["carton"][k0] - R["carton"][0]  # carton creep in the reference (mm)
    C = env.scene["carton"]
    root = torch.zeros(n, 13, device=dev); root[:, :3] = start[env_ids] + off + env.scene.env_origins[env_ids]; root[:, 3] = 1.0
    C.write_root_state_to_sim(root, env_ids=env_ids)
    dxy = start[env_ids, :2] - R["carton"][0, :2]
    start[env_ids] = start[env_ids] + off  # displacement measured from where this episode's carton starts
    env._k3_dxy[env_ids] = dxy; env._k3_k[env_ids] = k0; env._k3_stall[env_ids] = 0
    for ent, q, tgt in ((env.scene["left"], R["lq"], R["lt"]), (env.scene["right"], R["rq"], R["rt"])):
        qq = q[k0].clone(); qq[:, :2] += dxy; tt = tgt[k0].clone(); tt[:, :2] += dxy
        ent.write_joint_state_to_sim(qq, torch.zeros_like(qq), env_ids=env_ids)
        ent.set_joint_position_target(tt, env_ids=env_ids)
    cm._init(env)
    env._tape[env_ids] = R["tape"][k0]; env._tip_prev[env_ids] = R["tip"][k0]
    _set_offsets(env, env_ids)


# ----------------------------------------------------------------------------- observations
def ref_obs(env) -> torch.Tensor:
    """Phase k/K, reference knife tip now and 10 steps ahead, reference left tips now (carton frame), (N, 22)."""
    R = _ref(env); k = env._k3_k; k10 = (k + 10).clamp(max=K - 1)
    return torch.cat([(k.float() / K).unsqueeze(1), R["tip"][k], R["tip"][k10], R["ltips"][k].reshape(-1, 15)], dim=1)


# ----------------------------------------------------------------------------- rewards / terminations
def _ltips(env):
    dm.left_demo_hold(env)
    return dm._to_carton(env, env.scene["left"].data.site_pos_w[:, env._ltip_ids])


def ltip_err(env) -> torch.Tensor:
    return torch.linalg.norm(_ltips(env) - _ref(env)["ltips"][env._k3_k], dim=-1).mean(-1)


def knife_err(env) -> torch.Tensor:
    return torch.linalg.norm(cm.knife_tip_carton(env) - _ref(env)["tip"][env._k3_k], dim=-1)


def carton_track(env, k: float = 80.0) -> torch.Tensor:
    from dex_supermimic.tasks.unbox.mdp import carton_disp_penalty
    return torch.exp(-k * carton_disp_penalty(env))


def ltip_track(env, k: float = 50.0) -> torch.Tensor:
    return torch.exp(-k * ltip_err(env))


def knife_track(env, k: float = 50.0) -> torch.Tensor:
    return torch.exp(-k * knife_err(env))


def phase_progress(env) -> torch.Tensor:
    """1 on steps where the reference clock advanced (K3b: lagging is no longer free)."""
    return getattr(env, "_k3_dk", torch.zeros(env.num_envs, device=env.device))


def grip_after_hold(env) -> torch.Tensor:
    return dm.sides_grip(env) * (env._k3_k >= K_HOLD)


def term_carton(env, d: float = 0.02) -> torch.Tensor:
    from dex_supermimic.tasks.unbox.mdp import carton_disp_penalty
    return carton_disp_penalty(env) > d


def term_stall(env, steps: int = 75) -> torch.Tensor:
    """Phase clock stopped for 1.5 s (knife not following the reference). Without it the K3 audit's 'knife held
    1.5 cm high, never cuts' kept collecting the carton / tracking rewards for the whole 20 s: 160 vs 254 for the
    reference (2026-12-09); DexMimic ends at the reference end, our progress clock can stop, so this replaces that."""
    return env._k3_stall >= steps


def term_left(env, d: float = 0.02) -> torch.Tensor:
    return (ltip_err(env) > d) & (env._k3_k >= K_HOLD)


def term_knife(env, d: float = 0.03) -> torch.Tensor:
    return knife_err(env) > d


# ----------------------------------------------------------------------------- reference grip (2026-12-09 diagnosis)
# The geometric sides_grip window did not hold for the reference grip on the rebuilt hand, so following the
# reference earned no cut reward and moving the left wrist 7.5 mm off it scored higher (249 vs 233, diag_k3.py).
# DexMimic-style: the grip counts when the left fingertips are where the reference has them and the hand touches.
REF_GRIP_TOL = 0.015


def ref_grip(env, sensor_name: str = "left_carton") -> torch.Tensor:
    touch = (env.scene[sensor_name].data.found > 0).any(dim=-1)
    return ((ltip_err(env) < REF_GRIP_TOL) & touch & (env._k3_k >= K_HOLD)).float()


def cut_delta_ref(env) -> torch.Tensor:
    """dm.cut_delta, gated by ref_grip instead of sides_grip."""
    dm._k2c_init(env)
    f = cm.cut_fraction(env); d = (f - env._k2c_fprev).clamp(min=0); env._k2c_fprev = f.clone()
    return d * ref_grip(env)
