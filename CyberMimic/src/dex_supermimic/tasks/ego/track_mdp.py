"""ego 线自己的副本（2026-12-11 从 tasks/track/track_mdp.py @fdb3d57 复制；那边归另一个 agent，不改）。
本副本的改动：可选时钟 meta "clock": "object_in_contact"。

Route A: generic reference tracking (~/dexhand/phaseR_routeA_plan.md, approved 2026-12-09).

Task-agnostic by construction: everything specific to a task comes from the reference file (ref_*.npz + its meta)
and from the object adapter (objects.py). This module must not name a task, an object or a tool.

Reference (make_ref.py): per step k joint targets q_* and states qs_* of each hand, palm pose, fingertips, per-finger
contact flags, object pose, object state (tracked), object internal state (restored at reference starts), tool points.
All positions are compared in the object frame (DexMimic: hand motion is relative to the object).

Clock: k advances one step per env step while the tool points (or, without a tool, the fingertips) are within GATE
of the reference; before the first reference interaction (any contact or any change of object state) it runs on time.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from mjlab.envs.mdp.actions.actions import JointPositionAction, JointPositionActionCfg
from mjlab.utils.lab_api.math import matrix_from_quat, quat_apply_inverse, quat_error_magnitude, quat_inv, quat_mul

from . import objects

DATA = Path(__file__).resolve().parent / "data"
HANDS = ("left", "right")


@dataclass
class TrackParams:
    # sigma of exp(-e / sigma), per quantity (plan section 2)
    s_wrist_pos: float = 0.01  # was 0.02 (2026-12-09: 1.5 cm off still scored 47 %)
    s_wrist_rot: float = 0.2
    s_tip: float = 0.015
    s_obj_pos: float = 0.01
    s_obj_rot: float = 0.1
    s_tool: float = 0.003
    s_state: float = 0.05
    s_wrist_vel: float = 0.02    # m/s
    s_joint_vel: float = 0.2     # rad/s (mean over joints)
    # clock
    gate: float = 0.01
    gate_free: float = 0.025  # (2026-12-10 C4) a hand with no reference contact within +-gate_win steps: free in the air,
    gate_win: int = 15        # its fingertips do not move the object, so the clock waits only for this looser error
    obj_rot_gate: float = np.deg2rad(10.0)  # clock "object_in_contact" only
    stall: int = 75
    stall_frac: float = 0.5  # also stalled if the clock advanced < this fraction of the last `stall` steps (gate hovering)
    # terminations (plan section 3)
    obj_pos_max: float = 0.02
    obj_rot_max: float = np.deg2rad(15.0)
    hand_max: float = 0.03
    hand_max_contact: float = 0.02
    tool_max: float = 0.03
    state_max: float = 0.1  # object state may not fall this far from the reference (2026-12-09: skipping part of it)
    # completion
    done_state: float = 0.05
    done_obj_pos: float = 0.01
    # tool vs the other hands
    safe_start: float = 0.05
    safe_full: float = 0.03
    hit: float = 0.01


P = TrackParams()


# ----------------------------------------------------------------------------- reference
def load_ref(env, env_ids=None, file: str = ""):
    """Startup event: load the reference onto the device, in the object frame."""
    R = np.load(DATA / file); meta = json.loads(str(R["meta"])); dev = env.device
    T = lambda a: torch.tensor(np.asarray(a, dtype=np.float32), device=dev)
    op, oq = T(R["obj_pose"][:, :3]), T(R["obj_pose"][:, 3:])
    K = len(R["t"])

    def of(p):  # (K, M, 3) env frame -> object frame
        M = p.shape[1]
        return quat_apply_inverse(oq.repeat_interleave(M, 0), (p - op[:, None]).reshape(-1, 3)).reshape(K, M, 3)

    tr = dict(K=K, meta=meta, op=op, oq=oq, state=T(R["obj_state"]), internal=T(R["obj_internal"]),
              tool_hand=meta.get("tool_hand"), tool_sites=meta.get("tool_pts", []))
    tr["tool_ent"] = meta.get("tool_entity", tr["tool_hand"])  # the tool may be its own entity (held by tool_hand)
    tr["hands"] = [h for h in HANDS if f"q_{h}" in R]
    tr["contact_hands"] = meta.get("contact_hands") or [h for h in tr["hands"] if h != tr["tool_hand"]]
    for h in tr["hands"]:
        c = h[0]
        tr[f"q_{h}"], tr[f"qs_{h}"] = T(R[f"q_{h}"]), T(R[f"qs_{h}"])
        tr[f"tips_{h}"] = of(T(R[f"tips_{c}"]))
        w = T(R[f"wrist_{c}"]); tr[f"wpos_{h}"] = of(w[:, None, :3])[:, 0]; tr[f"wquat_{h}"] = quat_mul(quat_inv(oq), w[:, 3:])
        tr[f"contact_{h}"] = torch.tensor(R[f"contact_{c}"], dtype=torch.bool, device=dev)
        cc = torch.from_numpy(np.asarray(R[f"contact_{c}"]).any(1)).float()[None, None]
        near = torch.nn.functional.max_pool1d(cc, 2 * P.gate_win + 1, stride=1, padding=P.gate_win)[0, 0] > 0
        tr[f"gate_{h}"] = torch.where(near, P.gate, P.gate_free).to(dev)  # per-step fingertip gate of this hand
    tr["tool"] = of(T(R["tool_pts"])) if len(tr["tool_sites"]) else None
    # steps where the reference holds the tool (optional; e.g. the tool is put down part-way): elsewhere the tool is not
    # tracked (clock gate on the fingertips, no tool reward / termination)
    tr["anchors"] = torch.tensor(meta["anchors"], device=dev) if meta.get("anchors") else None
    tr["tool_active"] = torch.tensor(R["tool_active"], dtype=torch.bool, device=dev) if "tool_active" in R else None
    # reference velocities (object frame palm, joint states) for velocity tracking: where the reference hand is still,
    # the hand must be still (2026-12-09: the trained left hand wandered 2 cm during the interaction while the reference stood)
    dt_ = float(env.step_dt)
    for h in tr["hands"]:
        wp = tr[f"wpos_{h}"]; tr[f"wvel_{h}"] = torch.cat([(wp[1:] - wp[:-1]) / dt_, torch.zeros_like(wp[:1])])
        qs = tr[f"qs_{h}"]; tr[f"qvel_{h}"] = torch.cat([(qs[1:] - qs[:-1]) / dt_, torch.zeros_like(qs[:1])])
    # first reference interaction: any contact flag or any change of the object state
    inter = np.zeros(K, bool)
    for h in tr["hands"]:
        inter |= R[f"contact_{h[0]}"].any(1)
    inter |= np.abs(R["obj_state"] - R["obj_state"][:1]).max(1) > 1e-6
    tr["k_free"] = int(np.argmax(inter)) if inter.any() else K
    n = env.num_envs
    env._tr = tr
    env._tr_k = torch.zeros(n, dtype=torch.long, device=dev)
    env._tr_stall = torch.zeros(n, dtype=torch.long, device=dev)
    env._tr_hist = torch.zeros(n, P.stall, dtype=torch.long, device=dev)  # clock k over the last `stall` steps (ring)
    env._tr_t = torch.zeros(n, dtype=torch.long, device=dev)  # steps since reset
    env._tr_prog = torch.zeros(n, dtype=torch.long, device=dev)
    env._tr_dk = torch.zeros(n, device=dev)
    env._tr_dxy = torch.zeros(n, 2, device=dev)
    env._tr_dyaw = torch.zeros(n, device=dev); env._tr_c = torch.zeros(n, 2, device=dev)  # phase anchor yaw + centre
    obj = objects.get(meta["object"]); env._tr_obj = obj
    # ids
    env._tr_ids = {}
    for h in tr["hands"]:
        E = env.scene[h]
        env._tr_ids[h] = dict(
            palm=E.find_bodies([f"{h}_palm_link"])[0][0],
            tips=E.find_sites([f"{h}_finger{i}_tip" for i in range(1, 6)], preserve_order=True)[0])
    if tr["tool"] is not None:
        env._tr_ids["tool"] = env.scene[tr["tool_ent"]].find_sites(tr["tool_sites"], preserve_order=True)[0]


def _ensure(env):
    """Observation terms are evaluated at manager construction, before startup events: load lazily."""
    if not hasattr(env, "_tr"):
        load_ref(env, file=env.cfg.events["track_load"].params["file"])


def _tr(env):
    _ensure(env)
    return env._tr


# ----------------------------------------------------------------------------- object frame, current quantities
def obj_pose(env):
    _ensure(env)
    E = env.scene[env._tr_obj.entity]
    return E.data.root_link_pos_w - env.scene.env_origins, E.data.root_link_quat_w


def _of(env, p_w):
    _ensure(env)
    """(N, M, 3) world -> object frame."""
    pw, q = env.scene[env._tr_obj.entity].data.root_link_pos_w, env.scene[env._tr_obj.entity].data.root_link_quat_w
    N, M = p_w.shape[:2]
    return quat_apply_inverse(q.repeat_interleave(M, 0), (p_w - pw[:, None]).reshape(-1, 3)).reshape(N, M, 3)


def tips(env, h):
    _ensure(env)
    return _of(env, env.scene[h].data.site_pos_w[:, env._tr_ids[h]["tips"]])


def tool_pts(env):
    _ensure(env)
    return _of(env, env.scene[env._tr["tool_ent"]].data.site_pos_w[:, env._tr_ids["tool"]])


def tip_err(env, h):
    _ensure(env)
    return torch.linalg.norm(tips(env, h) - env._tr[f"tips_{h}"][env._tr_k], dim=-1).mean(-1)


def tool_on(env):
    """(N,) bool: the reference holds the tool at the current step."""
    ta = env._tr["tool_active"]
    return torch.ones(env.num_envs, dtype=torch.bool, device=env.device) if ta is None else ta[env._tr_k]


def tool_err(env):
    _ensure(env)
    return torch.linalg.norm(tool_pts(env) - env._tr["tool"][env._tr_k], dim=-1).mean(-1)


def wrist_err(env, h):
    _ensure(env)
    E = env.scene[h]; i = env._tr_ids[h]["palm"]; k = env._tr_k
    p = _of(env, E.data.body_link_pos_w[:, i:i + 1])[:, 0]
    q = quat_mul(quat_inv(env.scene[env._tr_obj.entity].data.root_link_quat_w), E.data.body_link_quat_w[:, i])
    return torch.linalg.norm(p - env._tr[f"wpos_{h}"][k], dim=-1), quat_error_magnitude(q, env._tr[f"wquat_{h}"][k])


def obj_err(env):
    _ensure(env)
    p, q = obj_pose(env); k = env._tr_k; R = env._tr
    ref_p = R["op"][k].clone(); ref_p[:, :2] += env._tr_dxy
    return torch.linalg.norm(p - ref_p, dim=-1), quat_error_magnitude(q, R["oq"][k])


def state_err(env):
    _ensure(env)
    return torch.linalg.norm(env._tr_obj.state(env) - env._tr["state"][env._tr_k], dim=-1)


def contact(env, h):
    _ensure(env)
    """(N, 5) bool: finger i of hand h touches the object (per-finger contact sensors, see track_cfg)."""
    return torch.stack([(env.scene[f"{h}_f{i}_obj"].data.found > 0).any(-1) for i in range(1, 6)], dim=1)


def tool_other_dist(env):
    _ensure(env)
    """Min distance from the tool points to any body origin or site of the other hands (m); 1 m without a tool."""
    R = env._tr
    if R["tool"] is None or not [h for h in R["hands"] if h != R["tool_hand"]]:
        return torch.ones(env.num_envs, device=env.device)
    k = env.scene[R["tool_ent"]].data.site_pos_w[:, env._tr_ids["tool"]]
    others = [h for h in R["hands"] if h != R["tool_hand"]]
    pts = torch.cat([torch.cat([env.scene[h].data.body_link_pos_w, env.scene[h].data.site_pos_w], 1) for h in others], 1)
    return torch.cdist(k, pts).amin(dim=(1, 2))


# ----------------------------------------------------------------------------- action: reference + smoothed residual
class ResidualJointPositionAction(JointPositionAction):
    """target = EMA(offset + scale * a), offset = reference joint target written by track_step / reset_track."""

    def __init__(self, cfg, env):
        super().__init__(cfg, env)
        self._offset = torch.zeros_like(self._raw_actions)
        self._prev = torch.zeros_like(self._raw_actions)
        self._fresh = torch.ones(self.num_envs, dtype=torch.bool, device=self.device)

    def process_actions(self, actions):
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


def _yaw(q):  # (N, 4) wxyz -> yaw about z
    return torch.atan2(2 * (q[:, 0] * q[:, 3] + q[:, 1] * q[:, 2]), 1 - 2 * (q[:, 2] ** 2 + q[:, 3] ** 2))


def _shifted(env, key, k, ids=None):
    _ensure(env)
    q = env._tr[key][k].clone()
    sel = (lambda t: t) if ids is None else (lambda t: t[ids])
    q[:, :2] += sel(env._tr_dxy)  # wrist_tx / wrist_ty first (entity joint order)
    # phase anchor yaw (see track_step): wrist positions turned by the object's yaw offset about its anchor position
    # (small angles: the hand orientation is not turned)
    yaw = sel(env._tr_dyaw)
    if bool((yaw != 0).any()):
        h = key.split("_", 1)[1]; E = env.scene[h]
        base = sel(E.data.root_link_pos_w[:, :2] - env.scene.env_origins[:, :2])
        c = sel(env._tr_c); p = base + q[:, :2] - c; co, si = torch.cos(yaw), torch.sin(yaw)
        q[:, 0] = co * p[:, 0] - si * p[:, 1] + c[:, 0] - base[:, 0]; q[:, 1] = si * p[:, 0] + co * p[:, 1] + c[:, 1] - base[:, 1]
    return q


def _set_offsets(env, ids=None):
    _ensure(env)
    k = (env._tr_k + 1).clamp(max=env._tr["K"] - 1)
    for name in env.action_manager.active_terms:
        term = env.action_manager.get_term(name)
        if not isinstance(term, ResidualJointPositionAction):
            continue
        h = term.cfg.entity_name
        src = _shifted(env, f"q_{h}", k)[:, term._target_ids]
        if ids is None:
            term._offset[:] = src
        else:
            term._offset[ids] = src[ids]


# ----------------------------------------------------------------------------- events
def track_step(env, env_ids=None):
    _ensure(env)
    R = env._tr
    # fingertip error in units of each hand's gate at this step (strict near contact, gate_free in the air), times P.gate
    tip_h = {h: tip_err(env, h) * (P.gate / R[f"gate_{h}"][env._tr_k]) for h in R["hands"]}
    tip_e = torch.stack(list(tip_h.values())).amax(0)
    if R["tool"] is not None:
        # while the tool is held: the tool error, and the other hands' fingertips too (trkc1-3, 2026-12-11: gating on the
        # tool alone let the free hand drift 12 mm through the whole cut, then the clock stopped when the tool was put down)
        others = [tip_h[h] for h in R["hands"] if h != R["tool_hand"]]
        held = torch.stack([tool_err(env)] + others).amax(0)
        err = torch.where(tool_on(env), held, tip_e)
    else:
        err = tip_e
    ok = err < P.gate
    # optional (reference meta "clock": "object_in_contact", 2026-12-11 spray1): while the reference has any finger in
    # contact, the clock waits for the object (position < gate, rotation < obj_rot_gate) and only a loose fingertip
    # bound (max over hands of mean tip error < hand_max_contact) instead of every fingertip within gate: the ego
    # reference's fingertips are only cm-accurate relative to the object; spray1 stalled at the grasp, fingers blocked
    if R["meta"].get("clock") == "object_in_contact":
        inc = torch.stack([R[f"contact_{h}"][env._tr_k].any(1) for h in R["contact_hands"]]).any(0)
        ep, er = obj_err(env)
        loose = torch.stack([tip_err(env, h) for h in R["hands"]]).amax(0) < P.hand_max_contact
        ok = torch.where(inc, (ep < P.gate) & (er < P.obj_rot_gate) & loose, ok)
    adv = (ok | (env._tr_k < R["k_free"])) & (env._tr_k < R["K"] - 1)  # no progress past the end (U3 audit N)
    env._tr_dk = adv.float()
    env._tr_k = torch.where(adv, (env._tr_k + 1).clamp(max=R["K"] - 1), env._tr_k)
    env._tr_stall = torch.where(adv, torch.zeros_like(env._tr_stall), env._tr_stall + 1)
    # phase anchors (optional meta "anchors": reference steps): when the clock reaches one, the rest of the reference is
    # re-shifted to where the object actually is (as the reset does at the start), so an object offset left by one phase
    # does not carry into the next (2026-12-10)
    if R["anchors"] is not None:
        hit = adv & torch.isin(env._tr_k, R["anchors"])
        if hit.any():
            O = env.scene[env._tr_obj.entity].data
            obj_xy = O.root_link_pos_w[:, :2] - env.scene.env_origins[:, :2]
            env._tr_dxy = torch.where(hit.unsqueeze(1), obj_xy - R["op"][env._tr_k, :2], env._tr_dxy)
            env._tr_c = torch.where(hit.unsqueeze(1), obj_xy, env._tr_c)
            yaw = _yaw(O.root_link_quat_w) - _yaw(R["oq"][env._tr_k])
            env._tr_dyaw = torch.where(hit, torch.atan2(torch.sin(yaw), torch.cos(yaw)), env._tr_dyaw)
    if hasattr(env._tr_obj, "step"):  # object mechanics that follow the reference clock (adapter hook)
        env._tr_obj.step(env)
    slot = env._tr_t % P.stall; ar = torch.arange(env.num_envs, device=env.device)
    env._tr_prog = env._tr_k - env._tr_hist[ar, slot]  # progress over the last `stall` steps
    env._tr_hist[ar, slot] = env._tr_k; env._tr_t = env._tr_t + 1
    _set_offsets(env)


def reset_track(env, env_ids, p_start: float = 0.3, tail: int = 30):
    _ensure(env)
    """Reference state initialisation (after the object's own reset event): with p_start the reference start, else a
    uniform reference step (not the last `tail`). The reference is shifted by the object's xy at reset; object yaw
    must be 0 at reset."""
    R = env._tr; dev = env.device; n = len(env_ids); obj = env._tr_obj
    k0 = torch.randint(0, R["K"] - tail, (n,), device=dev)
    k0 = torch.where(torch.rand(n, device=dev) < p_start, torch.zeros_like(k0), k0)
    start = obj.start_pos(env)[env_ids]
    dxy = start[:, :2] - R["op"][0, :2]
    env._tr_dyaw[env_ids] = 0.0
    env._tr_dxy[env_ids] = dxy; env._tr_k[env_ids] = k0; env._tr_stall[env_ids] = 0; env._tr_dk[env_ids] = 0
    env._tr_hist[env_ids] = k0.unsqueeze(1); env._tr_t[env_ids] = 0
    pos = R["op"][k0].clone(); pos[:, :2] += dxy
    root = torch.zeros(n, 13, device=dev); root[:, :3] = pos + env.scene.env_origins[env_ids]; root[:, 3:7] = R["oq"][k0]
    obj.set_pose(env, env_ids, root, pos)
    for h in R["hands"]:
        qs = _shifted(env, f"qs_{h}", k0, env_ids); qt = _shifted(env, f"q_{h}", k0, env_ids)
        env.scene[h].write_joint_state_to_sim(qs, torch.zeros_like(qs), env_ids=env_ids)
        env.scene[h].set_joint_position_target(qt, env_ids=env_ids)
    obj.restore(env, env_ids, R["internal"][k0])
    _set_offsets(env, env_ids)


# ----------------------------------------------------------------------------- observations
def ref_obs(env):
    _ensure(env)
    """Phase, reference tool points now / +10 steps, reference fingertips of every hand, reference object state now /
    +10 steps, reference contact flags of the contact hands (all object frame)."""
    R = env._tr; k = env._tr_k; k10 = (k + 10).clamp(max=R["K"] - 1); N = env.num_envs
    out = [(k.float() / R["K"]).unsqueeze(1)]
    if R["tool"] is not None:
        out += [R["tool"][k].reshape(N, -1), R["tool"][k10].reshape(N, -1)]
    out += [R[f"tips_{h}"][k].reshape(N, -1) for h in R["hands"]]
    out += [R["state"][k], R["state"][k10]]
    out += [R[f"contact_{h}"][k].float() for h in R["contact_hands"]]
    return torch.cat(out, 1)


def cur_obs(env):
    _ensure(env)
    """Fingertips of every hand and tool points in the object frame, object pose (env frame pos + rot6d), object
    internal state as the object exposes it."""
    R = env._tr; N = env.num_envs
    p, q = obj_pose(env)
    out = [tips(env, h).reshape(N, -1) for h in R["hands"]]
    if R["tool"] is not None:
        out.append(tool_pts(env).reshape(N, -1))
    out += [p, matrix_from_quat(q)[..., :2].reshape(N, 6), env._tr_obj.obs(env)]
    return torch.cat(out, 1)


def safety_obs(env):
    _ensure(env)
    return tool_other_dist(env).unsqueeze(-1)


# ----------------------------------------------------------------------------- rewards
def wrist_track(env):
    _ensure(env)
    out = 0
    for h in env._tr["hands"]:
        ep, er = wrist_err(env, h)
        out = out + torch.exp(-ep / P.s_wrist_pos) * torch.exp(-er / P.s_wrist_rot)
    return out  # summed per hand (2026-12-09 U4: the mean halved the gripping hand, the tool hand scores ~1 for free)


def hand_vel_track(env):
    """Per hand: palm linear velocity (object frame, finite difference of the palm position) and joint velocities vs
    the reference's, summed over hands; 1 per hand when matching."""
    R = env._tr; k = env._tr_k; out = 0
    for h in R["hands"]:
        E = env.scene[h]; i = env._tr_ids[h]["palm"]
        p = _of(env, E.data.body_link_pos_w[:, i:i + 1])[:, 0]
        prev = getattr(env, f"_tr_pprev_{h}", None)
        v = torch.zeros_like(p) if prev is None else (p - prev) / env.step_dt
        fresh = env.episode_length_buf <= 1
        v = torch.where(fresh.unsqueeze(1), R[f"wvel_{h}"][k], v)
        setattr(env, f"_tr_pprev_{h}", p.clone())
        ev = torch.linalg.norm(v - R[f"wvel_{h}"][k], dim=-1)
        ej = (E.data.joint_vel - R[f"qvel_{h}"][k]).abs().mean(-1)
        out = out + torch.exp(-ev / P.s_wrist_vel) * torch.exp(-ej / P.s_joint_vel)
    return out


def finger_track(env):
    _ensure(env)
    R = env._tr
    return sum(torch.exp(-tip_err(env, h) / P.s_tip) for h in R["hands"])  # summed per hand (see wrist_track)


def contact_gate(env):
    """Fraction of the reference's in-contact fingers (contact hands) that touch the object now; 1 when the reference
    has none. Object progress counts only while the object is held as in the reference (DexMimic contact gating;
    2026-12-09 U4: without it releasing the grip cost ~1/step and the mean policy let the little finger go)."""
    _ensure(env)
    R = env._tr; k = env._tr_k
    if not R["contact_hands"]:
        return torch.ones(env.num_envs, device=env.device)
    ref = torch.cat([R[f"contact_{h}"][k] for h in R["contact_hands"]], 1)
    act = torch.cat([contact(env, h) for h in R["contact_hands"]], 1)
    n = ref.float().sum(1)
    return torch.where(n > 0, (ref & act).float().sum(1) / n.clamp(min=1), torch.ones_like(n))


def obj_pose_track(env):
    _ensure(env)
    ep, er = obj_err(env)
    return torch.exp(-ep / P.s_obj_pos) * torch.exp(-er / P.s_obj_rot) * contact_gate(env)


def tool_track(env):
    _ensure(env)
    if env._tr["tool"] is None:
        return torch.zeros(env.num_envs, device=env.device)
    return torch.where(tool_on(env), torch.exp(-tool_err(env) / P.s_tool), torch.ones(env.num_envs, device=env.device))


def obj_state_track(env):
    _ensure(env)
    return torch.exp(-state_err(env) / P.s_state) * contact_gate(env)


def contact_track(env):
    _ensure(env)
    """Per finger: +1/5 when the reference finger is in contact and the finger touches the object (no penalty for
    touching when the reference does not)."""
    R = env._tr; k = env._tr_k
    if not R["contact_hands"]:
        return torch.zeros(env.num_envs, device=env.device)
    return sum((R[f"contact_{h}"][k] & contact(env, h)).float().sum(1) / 5 for h in R["contact_hands"]) / len(R["contact_hands"])


def phase_progress(env):
    _ensure(env)
    return env._tr_dk


def ref_done(env):
    _ensure(env)
    R = env._tr
    ep, _ = obj_err(env)
    return (env._tr_k >= R["K"] - 1) & (state_err(env) < P.done_state) & (ep < P.done_obj_pos)


def ref_done_reward(env):
    _ensure(env)
    return ref_done(env).float()


def collision_safety(env):
    _ensure(env)
    if env._tr["tool"] is None or not env._tr["contact_hands"]:
        return torch.zeros(env.num_envs, device=env.device)
    return ((P.safe_start - tool_other_dist(env)) / (P.safe_start - P.safe_full)).clamp(0.0, 1.0) ** 2


def collision_hit(env):
    _ensure(env)
    if env._tr["tool"] is None or not env._tr["contact_hands"]:
        return torch.zeros(env.num_envs, dtype=torch.bool, device=env.device)
    return tool_other_dist(env) < P.hit


def action_l2(env):
    """Squared size of the residual action (clipped to the action range): 0 when the policy follows the reference."""
    return (env.action_manager.action.clamp(-1, 1) ** 2).sum(-1)


def wrist_speed(env):
    _ensure(env)
    """Squared linear speed of every hand's wrist (m^2/s^2)."""
    out = 0
    for h in env._tr["hands"]:
        E = env.scene[h]
        if not hasattr(env, f"_tr_ws_{h}"):
            setattr(env, f"_tr_ws_{h}", E.find_joints(["wrist_tx", "wrist_ty", "wrist_tz"], preserve_order=True)[0])
        out = out + (E.data.joint_vel[:, getattr(env, f"_tr_ws_{h}")] ** 2).sum(-1)
    return out


# ----------------------------------------------------------------------------- terminations
def term_obj(env):
    _ensure(env)
    ep, er = obj_err(env)
    return (ep > P.obj_pos_max) | (er > P.obj_rot_max)


def term_hand(env):
    _ensure(env)
    R = env._tr; k = env._tr_k; out = torch.zeros(env.num_envs, dtype=torch.bool, device=env.device)
    for h in R["hands"]:
        lim = torch.where(R[f"contact_{h}"][k].any(1), P.hand_max_contact, P.hand_max)
        out |= tip_err(env, h) > lim
    return out


def term_state(env):
    _ensure(env)
    return state_err(env) > P.state_max


def term_tool(env):
    _ensure(env)
    if env._tr["tool"] is None:
        return torch.zeros(env.num_envs, dtype=torch.bool, device=env.device)
    return (tool_err(env) > P.tool_max) & tool_on(env)


def term_stall(env):
    _ensure(env)
    # (2026-12-09) a clock that ticks now and then (tracking error hovering at the gate) never reached the in-a-row
    # count: also stalled when the last `stall` steps advanced it less than stall_frac of the way (not at the end)
    slow = (env._tr_t > P.stall) & (env._tr_prog < int(P.stall * P.stall_frac)) & (env._tr_k < env._tr['K'] - 1)
    return (env._tr_stall >= P.stall) | slow
